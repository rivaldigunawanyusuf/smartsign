"""Agregator pengambil keputusan: satu proses.

Berlangganan vektor dari semua kamera, menggabungkannya, memilih JENIS iklan yang paling cocok dengan audiens, lalu
mengirim perintah ke tiap layar (brand berbeda dalam jenis yang sama). Juga menyajikan halaman pemantau.

Contoh: python -m smartsign.aggregator
"""
import argparse
import math
import os
import statistics
import threading
import time
from collections import deque

from . import config
from .mqtt_util import Bus
from .webserver import App, Hub

TTL = 9.0      # detik tanpa pesan -> kamera dianggap hilang
TAU = 2.0      # tetapan waktu penghalusan (detik)


def f2(v):
    return f"{v:.2f}".replace(".", ",")


class Aggregator:
    def __init__(self, a):
        self.a = a
        cat = config.load_catalog()
        self.cats, self.ads = cat["cats"], cat["ads"]
        self.ad = {x["id"]: x for x in self.ads}
        # layar: "standee=portrait,wide=landscape"
        self.screens = {}
        for part in a.screens.split(","):
            sid, fmt = part.split("=")
            self.screens[sid.strip()] = fmt.strip()
        self.cam_ports = dict(p.split("=") for p in a.cams.split(",")) if a.cams else {}
        self.screen_ports = dict(p.split("=") for p in a.screen_ports.split(",")) if a.screen_ports else {}
        self.lock = threading.Lock()
        self.nodes = {}          # id -> {vec, at, ts, fps, infer_ms, state}
        self.status = {}         # id -> "online"/"offline" dari Last Will
        self.ema = None
        self.cur_cat = None
        self.cmd = {}            # screen id -> perintah terakhir
        self.lat = deque(maxlen=40)
        self.hub = Hub()
        self.bus = Bus("aggregator", config.T_AGG_STATUS, host=a.mqtt_host, port=a.mqtt_port)

    # ---- masukan MQTT ----
    def on_vector(self, topic, msg):
        now = time.time()
        with self.lock:
            self.nodes[msg["node"]] = {"vec": msg["vec"], "at": now, "ts": msg["ts"], "fps": msg.get("fps", 0), "infer_ms": msg.get("infer_ms", 0)}
            self.lat.append(max(0.0, now * 1000 - msg["ts"]))

    def on_status(self, topic, msg):
        with self.lock:
            self.status[msg["id"]] = msg["state"]

    # ---- penggabungan dan penghalusan ----
    def merged(self):
        now = time.time()
        fresh = [k for k, v in self.nodes.items() if now - v["at"] <= TTL and self.status.get(k) != "offline"]
        counts = {k: 0 for k in config.AGE}
        gen = {"f": 0, "m": 0}
        n = 0
        conf = 0.0
        for k in fresh:
            v = self.nodes[k]["vec"]
            for g in config.AGE:
                counts[g] += v["age"][g]
            gen["f"] += v["gen"]["f"]
            gen["m"] += v["gen"]["m"]
            n += v["n"]
            conf += v["conf"]
        return {"total": len(self.nodes), "fresh": len(fresh), "n": n, "counts": counts, "gen": gen, "conf": conf / len(fresh) if fresh else 0.0}

    def smooth(self, m):
        now = time.time()
        if self.ema is None:
            self.ema = {"t": now, "n": m["n"], "c": dict(m["counts"]), "g": dict(m["gen"])}
            return self.ema
        e = self.ema
        a = 1 - math.exp(-(now - e["t"]) / TAU)
        e["n"] += a * (m["n"] - e["n"])
        for k in config.AGE:
            e["c"][k] += a * (m["counts"][k] - e["c"][k])
        e["g"]["f"] += a * (m["gen"]["f"] - e["g"]["f"])
        e["g"]["m"] += a * (m["gen"]["m"] - e["g"]["m"])
        e["t"] = now
        return e

    @staticmethod
    def describe(n, counts, gen):
        gt = gen["f"] + gen["m"]
        fshare = gen["f"] / gt if gt else 0.0
        family = counts["c"] >= 0.5 and (counts["a"] + counts["s"]) >= 0.5
        label = "Campuran"
        if n < 0.5:
            label = "Tidak ada audiens"
        elif family:
            label = "Keluarga (dewasa bersama anak)"
        elif counts["c"] >= 0.5 and (counts["a"] + counts["s"]) < 0.5:
            label = "Anak-anak tanpa dewasa"
        elif n >= 1.5 and gt >= 1.5 and fshare >= 0.75:
            label = "Rombongan perempuan"
        elif gt >= 0.75 and fshare <= 0.25:
            label = "Kelompok laki-laki" if n >= 1.5 else "Laki-laki sendiri"
        elif n < 1.5:
            label = "Perempuan sendiri" if fshare >= 0.5 else "Satu orang"
        return {"label": label, "family": family, "fshare": round(fshare, 2), "gt": gt}

    @staticmethod
    def score(ad, share, n, aud):
        """Skor kecocokan satu iklan dengan audiens. Setiap komponen punya nama agar keputusan bisa dijelaskan."""
        parts = []
        fit = sum(share[g] for g in ad["ages"])
        parts.append(("kelompok usia sesuai target", 0.9 * fit * (0.6 if len(ad["ages"]) >= 3 else 1.0)))
        parts.append(("prioritas kampanye", {"s": 0.05, "r": 0.0}[ad["prio"]]))
        parts.append(("rombongan 3 orang atau lebih", 0.2 if ad.get("group") and n >= 2.5 else 0.0))
        parts.append(("ada anak bersama dewasa (keluarga)", 0.45 if ad.get("family") and aud["family"] else 0.0))
        kid = 0.3 * min(1.0, share["c"] / 0.3) if "c" in ad["ages"] and share["c"] >= 0.15 else 0.0
        parts.append(("ada anak di audiens", kid))
        fem = 0.0
        if ad.get("gender") == "f" and aud["gt"] >= 0.75:
            fem = 0.45 * aud["fshare"] if aud["fshare"] >= 0.6 else (-0.3 if aud["fshare"] <= 0.25 else 0.0)
        parts.append(("audiens didominasi perempuan", fem))
        return sum(v for _, v in parts), max(parts, key=lambda x: x[1])[0]

    # ---- keputusan ----
    def general(self, why):
        self.ema = None
        self.cur_cat = None
        return {sid: {"mode": "general", "ad": None, "cat": None, "why": why, "top": ""} for sid in self.screens}, {}

    def decide(self, m):
        a = self.a
        if not m["total"]:
            return self.general("Belum ada kamera aktif.")
        if not m["fresh"]:
            return self.general(f"Semua kamera tidak merespons lebih dari {int(TTL)} detik, layar menayangkan konten umum.")
        if m["n"] == 0:
            return self.general("Tidak ada audiens terdeteksi, layar menayangkan konten umum.")
        if m["conf"] < 0.5:
            return self.general(f"Deteksi tidak stabil (keyakinan {f2(m['conf'])}), layar menayangkan konten umum.")
        e = self.smooth(m)
        aud = self.describe(e["n"], e["c"], e["g"])
        tot = sum(e["c"].values()) or 1.0
        share = {g: e["c"][g] / tot for g in config.AGE}
        sc = {x["id"]: self.score(x, share, e["n"], aud) for x in self.ads}
        catalog = {k: round(v[0], 2) for k, v in sc.items()}
        by_cat = []
        for cname in self.cats:
            ads = sorted([x for x in self.ads if x["cat"] == cname], key=lambda x: -sc[x["id"]][0])
            by_cat.append((cname, ads, sc[ads[0]["id"]][0]))
        best = max(by_cat, key=lambda x: x[2])  # seri: jenis yang lebih dulu di daftar
        if self.cur_cat:
            cur = next((x for x in by_cat if x[0] == self.cur_cat), None)
            if cur and cur[2] >= best[2] - 0.08:
                best = cur
        self.cur_cat = best[0]
        first, second = best[1][0], best[1][1]
        sids = list(self.screens)
        prev = [self.cmd.get(s) for s in sids]
        if len(sids) == 2 and all(p and p["mode"] == "audience" and p["cat"] == best[0] for p in prev) and abs(sc[first["id"]][0] - sc[second["id"]][0]) < 0.08:
            first, second = self.ad[prev[0]["ad"]["id"]], self.ad[prev[1]["ad"]["id"]]
        shares = ", ".join(f"{round(share[g] * 100)}% {config.AGE_LABEL[g]}" for g in sorted(config.AGE, key=lambda g: -share[g]) if share[g] >= 0.05)
        ctx = f" (audiens: {aud['label'].lower()}; {shares})"
        out = {}
        for sid, ad in zip(sids, [first, second]):
            other = second if ad is first else first
            fmt = self.screens[sid]
            out[sid] = {"mode": "audience", "ad": ad["id"], "cat": best[0], "top": sc[ad["id"]][1],
                        "why": f"Jenis {best[0]} paling cocok{ctx}. Layar ini menayangkan {ad['name']} (video {'tegak' if fmt == 'portrait' else 'lebar'}), layar lain menayangkan brand berbeda: {other['name']}."}
        return out, catalog

    def command_for(self, sid, d):
        fmt = self.screens[sid]
        cmd = {"screen": sid, "format": fmt, "ts": int(time.time() * 1000), "mode": d["mode"], "cat": d["cat"], "why": d["why"], "ad": None, "video": None}
        if d["ad"]:
            ad = self.ad[d["ad"]]
            v = ad["media"]["p"] if fmt == "portrait" and ad["media"].get("p") else {"yt": ad["media"]["yt"], "ar": ad["media"]["ar"]}
            cmd["ad"] = {"id": ad["id"], "name": ad["name"], "brand": ad["brand"], "cat": ad["cat"], "color": ad["color"]}
            cmd["video"] = {"yt": v["yt"], "ar": v["ar"]}
        return cmd

    # ---- putaran utama ----
    def tick(self):
        with self.lock:
            m = self.merged()
            decisions, catalog = self.decide(m)
            aud = self.describe(self.ema["n"], self.ema["c"], self.ema["g"]) if self.ema and m["fresh"] else self.describe(m["n"], m["counts"], m["gen"])
            now = time.time()
            nodes = []
            for k, v in sorted(self.nodes.items()):
                age = now - v["at"]
                ok = age <= TTL and self.status.get(k) != "offline"
                nodes.append({"id": k, "state": "online" if ok else "lost", "n": v["vec"]["n"], "age_ms": int(age * 1000), "fps": v["fps"], "infer_ms": v["infer_ms"], "lwt": self.status.get(k, "?")})
            cams_seen = set(self.nodes)
            for cid in self.cam_ports:
                if cid not in cams_seen:
                    nodes.append({"id": cid, "state": "waiting", "n": 0, "age_ms": 0, "fps": 0, "infer_ms": 0, "lwt": self.status.get(cid, "?")})
            lat = round(statistics.median(self.lat)) if self.lat else None
        for sid, d in decisions.items():
            key = (d["mode"], d["ad"])
            old = self.cmd.get(sid)
            if old is None or (old["mode"], old["ad"] and old["ad"]["id"]) != key or time.time() * 1000 - old["ts"] > 10000:
                cmd = self.command_for(sid, d)
                self.cmd[sid] = {**cmd, "ad": {"id": cmd["ad"]["id"]} if cmd["ad"] else None}
                self.cmd[sid]["mode"] = d["mode"]
                self.cmd[sid]["cat"] = d["cat"]
                self.bus.publish(config.T_SCREEN_CMD.format(id=sid), cmd, qos=1, retain=True)
        state = {"ts": int(time.time() * 1000), "state": "none" if not m["total"] else ("edge" if m["fresh"] else "lost"), "n": m["n"], "counts": m["counts"], "gen": m["gen"], "conf": round(m["conf"], 2),
                 "aud": aud, "cat": self.cur_cat, "nodes": nodes, "latency_ms": lat, "catalog": catalog,
                 "screens": {sid: {"mode": d["mode"], "ad": d["ad"], "cat": d["cat"], "why": d["why"], "top": d["top"]} for sid, d in decisions.items()}}
        self.bus.publish(config.T_AGG_STATE, state, qos=0, retain=True)
        self.hub.publish(state)

    def run(self):
        a = self.a
        app = App()
        app.statics["/"] = os.path.join(config.WEB_DIR, "monitor.html")
        app.hubs["/events"] = self.hub
        app.jsons["/config"] = lambda: {"cams": self.cam_ports, "screens": {s: {"port": self.screen_ports.get(s), "format": f} for s, f in self.screens.items()}, "catalog": {"cats": self.cats, "ads": self.ads}}
        app.serve(a.port)
        self.bus.subscribe("smartsign/camera/+/vector", self.on_vector, qos=1)
        self.bus.subscribe("smartsign/camera/+/status", self.on_status, qos=1)
        self.bus.start()
        print(f"[aggregator] halaman pemantau http://127.0.0.1:{a.port}/ | layar: {self.screens}", flush=True)
        try:
            while True:
                self.tick()
                time.sleep(a.tick)
        except KeyboardInterrupt:
            pass
        finally:
            self.bus.stop()


def main():
    p = argparse.ArgumentParser(description="Agregator SmartSign")
    p.add_argument("--port", type=int, default=config.PORTS["aggregator"])
    p.add_argument("--screens", default="standee=portrait,wide=landscape", help="id=format,id=format")
    p.add_argument("--cams", default="cam-a=8811,cam-b=8812", help="id=port pratinjau, untuk halaman pemantau")
    p.add_argument("--screen-ports", default="standee=8821,wide=8822", help="id=port layar, untuk halaman pemantau")
    p.add_argument("--tick", type=float, default=1.0)
    p.add_argument("--mqtt-host", default=config.MQTT_HOST)
    p.add_argument("--mqtt-port", type=int, default=config.MQTT_PORT)
    Aggregator(p.parse_args()).run()


if __name__ == "__main__":
    main()
