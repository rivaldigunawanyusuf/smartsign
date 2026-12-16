"""Agregator pengambil keputusan: satu proses.

Berlangganan vektor dari semua kamera, menggabungkannya, memilih JENIS iklan yang paling cocok dengan audiens, lalu
mengirim perintah ke tiap layar (brand berbeda dalam jenis yang sama). Juga menyajikan halaman pemantau.

Contoh: python -m smartsign.aggregator
"""
import argparse
import json
import math
import random
import os
import re
import statistics
import threading
import time
from collections import deque

from . import config
from .mqtt_util import Bus
from .webserver import App, Hub

GRP_KEYS = ("couple", "family", "women", "men", "group", "solo")
TTL = 9.0      # detik tanpa pesan -> kamera dianggap hilang
# Estimasi daya layar (watt). ASUMSI umum signage komersial, bukan hasil ukur; ganti dengan spesifikasi layar sebenarnya.
SCREEN_WATTS = {"standee": 150.0, "wide": 350.0}
# Jenis iklan hanya boleh DITARGETKAN bila ada bukti spesifik tentang audiens (keluarga, anak, pasangan, kelompok perempuan).
# Kecocokan usia saja bukan bukti: semua orang dewasa "cocok" dengan iklan dewasa. Tanpa bukti -> rotasi umum semua brand.
EVIDENCE_MIN = 0.3
UMUM_SCORE = 0.25
WINDOW = 6     # keputusan memakai rata-rata skor per jenis selama sekian detik terakhir (konteks DOMINAN, bukan sesaat)
HOLD_LOW = 10  # deteksi tidak stabil: tahan keputusan terakhir sekian detik sebelum jatuh ke konten umum
DWELL = 2      # jenis baru harus unggul berturut-turut sekian detik sebelum menggantikan jenis sekarang
TAU = 2.0      # tetapan waktu penghalusan (detik)


IMG_MAGIC = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"RIFF", b"BM")
B64_RUN = re.compile(rb"[A-Za-z0-9+/=]{400,}")   # base64 panjang = kemungkinan gambar yang disisipkan di JSON


def looks_like_image(payload: bytes) -> bool:
    """True bila muatan MQTT berisi gambar mentah atau gambar ter-base64. Dipakai untuk membuktikan 0 gambar di jaringan."""
    return payload.startswith(IMG_MAGIC) or b"data:image" in payload or bool(B64_RUN.search(payload))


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
        self.cand, self.cand_n = None, 0
        self.immediate = True     # pengaturan (bawaan hidup): True = ganti iklan langsung saat keputusan berubah, False = tunggu iklan yang tayang selesai
        self.feed = deque(maxlen=150)      # lalu lintas MQTT terakhir, untuk panel di halaman pemantau
        self.feed_hub = Hub()
        self.feed_last = {}
        self.hist = deque(maxlen=WINDOW)   # skor per jenis tiap detik terakhir
        self.low_since = None     # sejak kapan deteksi tidak stabil
        self.umum_off = None      # titik mulai rotasi umum (acak, supaya tidak menyiratkan jenis tertentu)
        self.empty_since = None   # sejak kapan mal terdeteksi kosong
        self.last_dec = None      # keputusan audiens terakhir, ditahan selama masa tunggu kosong
        self.empty_after = a.empty_after
        self.off_s = {}           # id layar -> total detik layar mati (hemat energi)
        self.last_tick = None
        self.cmd = {}            # screen id -> perintah terakhir
        self.pair = {}           # jenis -> urutan dua brand teratas (supaya tidak bolak-balik)
        self.playing = {}        # screen id -> iklan yang dilaporkan sedang tayang
        self.lat = deque(maxlen=40)
        self.rx = {}             # id kamera -> {"got", "exp", "last"}: tingkat pengiriman vektor dari nomor urut (seq)
        self.vec_bytes = deque(maxlen=40)   # ukuran muatan vektor di jaringan (byte)
        self.img_msgs = 0        # pesan MQTT yang tampak berisi gambar (diperiksa dari byte mentah, bukan diasumsikan)
        self.watts = dict(SCREEN_WATTS)
        for part in (getattr(a, "watts", "") or "").split(","):   # daya hasil ukur alat watt meter, mis. standee=95,wide=210
            if "=" in part:
                k, v = part.split("=")
                self.watts[k.strip()] = float(v)
        # Kontrak tayang: brand yang membayar jatah tayang tetap mendapat N tayangan per jam selama layar menyala,
        # walaupun audiens yang terbaca tidak cocok. Jatah dihitung dari laporan "sedang tayang" layar (bukti tayang).
        self.contract = {}
        for part in (getattr(a, "contracts", "") or "").split(","):
            if "=" in part:
                k, v = part.split("=")
                if k.strip() in self.ad:
                    self.contract[k.strip()] = float(v)
        self.on_s = 0.0          # detik layar menyala (bukan mode hemat energi): dasar perhitungan jatah
        self.plays = {}          # id iklan -> jumlah tayang terlapor
        self.slot = None         # (id layar, id iklan) slot kontrak yang sedang disisipkan
        self.last_rep = {}       # id layar -> (iklan, waktu) laporan terakhir, untuk membuang laporan ganda
        self.pop_path = os.path.join(config.ROOT, "reports", "proof-of-play.csv")
        self.hub = Hub()
        self.bus = Bus("aggregator", config.T_AGG_STATUS, host=a.mqtt_host, port=a.mqtt_port)

    # ---- masukan MQTT ----
    def on_vector(self, topic, msg):
        now = time.time()
        with self.lock:
            self.nodes[msg["node"]] = {"vec": msg["vec"], "at": now, "ts": msg["ts"], "fps": msg.get("fps", 0), "infer_ms": msg.get("infer_ms", 0)}
            self.lat.append(max(0.0, now * 1000 - msg["ts"]))
            seq = msg.get("seq")
            if isinstance(seq, int):
                r = self.rx.setdefault(msg["node"], {"got": 0, "exp": 0, "last": None})
                gap = seq - r["last"] if r["last"] is not None and seq > r["last"] else 1   # seq mundur = kamera restart
                r["got"] += 1
                r["exp"] += gap
                r["last"] = seq

    NAMES = {"standee": "Standee", "wide": "Layar besar", "cam-a": "CCTV 01", "cam-b": "CCTV 02"}

    def on_raw(self, msg):
        """Setiap pesan MQTT di broker dicatat (topik, arah, QoS, retained, ukuran, isi ringkas) untuk ditampilkan di panel."""
        parts = msg.topic.split("/")
        if looks_like_image(msg.payload):
            self.img_msgs += 1
        try:
            d = json.loads(msg.payload.decode("utf8"))
        except Exception:
            d = {}
        nm = lambda i: self.NAMES.get(i, i)
        kind, src, dst, brief = "lain", "?", "?", d
        if len(parts) == 4 and parts[1] == "camera" and parts[3] == "vector":
            self.vec_bytes.append(len(msg.payload))
            kind, src, dst, brief = "vector", nm(parts[2]), "Agregator", {"n": d["vec"]["n"], "age": d["vec"]["age"], "gen": d["vec"]["gen"], "conf": d["vec"]["conf"]} if d.get("vec") else d
        elif len(parts) == 4 and parts[3] == "status":
            kind, src, dst, brief = "status", nm(parts[2]), "Broker", {"state": d.get("state")}
        elif len(parts) == 4 and parts[1] == "screen" and parts[3] == "command":
            kind, src, dst = "command", "Agregator", nm(parts[2])
            brief = {"mode": d.get("mode"), "jenis": d.get("cat"), "iklan": [q["ad"]["id"] for q in d.get("queue", [])] or None}
        elif len(parts) == 4 and parts[1] == "screen" and parts[3] == "playing":
            kind, src, dst, brief = "playing", nm(parts[2]), "Agregator", {"tayang": d.get("ad")}
        elif parts[1:] == ["aggregator", "state"]:
            kind, src, dst, brief = "state", "Agregator", "Pemantau", {"n": d.get("n"), "label": (d.get("aud") or {}).get("label"), "jenis": d.get("cat")}
        elif parts[1:] == ["aggregator", "status"]:
            kind, src, dst, brief = "status", "Agregator", "Broker", {"state": d.get("state")}
        now = time.time()
        if kind == "state" and now - self.feed_last.get("state", 0) < 3:   # state terbit tiap detik: tampilkan tiap 3 detik saja
            return
        if kind == "state":
            self.feed_last["state"] = now
        ev = {"ts": int(now * 1000), "topic": msg.topic, "kind": kind, "src": src, "dst": dst, "qos": 0 if kind == "state" else msg.qos, "retain": bool(msg.retain), "size": len(msg.payload),
              "brief": json.dumps(brief, ensure_ascii=False, separators=(",", ":"))[:240]}
        self.feed.append(ev)
        self.feed_hub.publish(ev)

    def on_playing(self, topic, msg):
        sid, ad = topic.split("/")[2], msg.get("ad")
        now = time.time()
        with self.lock:
            self.playing[sid] = ad
            last = self.last_rep.get(sid)
            self.last_rep[sid] = (ad, now)
            if ad and last and last[0] == ad and now - last[1] < 3:
                return   # laporan ganda (mis. layar yang sama terbuka di dua tab): satu tayangan dihitung sekali
            if ad:
                self.plays[ad] = self.plays.get(ad, 0) + 1
                if self.slot and self.slot == (sid, ad):
                    self.slot = None    # slot kontrak terpenuhi: tayangan sudah terlapor oleh layar
        if ad:
            self.log_play(sid, ad)

    def log_play(self, sid, ad):
        """Bukti tayang untuk pengiklan: satu baris per tayangan (waktu, layar, iklan, kontrak atau bukan)."""
        try:
            os.makedirs(os.path.dirname(self.pop_path), exist_ok=True)
            new = not os.path.exists(self.pop_path)
            with open(self.pop_path, "a", encoding="utf8") as f:
                if new:
                    f.write("waktu,layar,iklan,brand,kontrak\n")
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')},{sid},{ad},{self.ad.get(ad, {}).get('brand', ad)},{'ya' if ad in self.contract else 'tidak'}\n")
        except OSError as e:
            print(f"[aggregator] bukti tayang gagal ditulis: {e}", flush=True)

    def pacing(self):
        """Status tiap kontrak: jatah yang seharusnya sudah tayang (dari lama layar menyala) dibanding tayangan terlapor."""
        out = []
        for ad, rate in self.contract.items():
            exp = rate * self.on_s / 3600.0
            out.append({"id": ad, "brand": self.ad[ad]["brand"], "cat": self.ad[ad]["cat"], "rate": rate,
                        "played": self.plays.get(ad, 0), "expected": round(exp, 2), "deficit": round(exp - self.plays.get(ad, 0), 2)})
        return out

    def guarantee(self, decisions):
        """Sisipkan satu iklan kontrak yang tertinggal ke salah satu layar. Saat konteks netral (iklan umum) cukup tertinggal
        satu tayangan; saat iklan bertarget sedang berjalan baru dipaksa bila tertinggal dua tayangan."""
        if not self.contract or not decisions:
            return decisions
        on = {sid: d for sid, d in decisions.items() if d["mode"] != "off"}
        if not on:
            return decisions
        if self.slot and self.slot[0] in on and self.playing.get(self.slot[0]) != self.slot[1]:
            sid, ad = self.slot
        else:
            self.slot = None
            now_playing = set(self.playing.values())   # iklan kontrak yang sedang tayang di layar mana pun tidak disisipkan lagi
            behind = sorted((p for p in self.pacing() if p["deficit"] >= 1 and p["id"] not in now_playing), key=lambda p: -p["deficit"])
            if not behind:
                return decisions
            p = behind[0]
            neutral = all(d["mode"] in ("umum", "general") for d in on.values())
            if not neutral and p["deficit"] < 2:
                return decisions
            sid = next((s for s, d in on.items() if self.playing.get(s) not in self.contract), next(iter(on)))
            ad = p["id"]
            self.slot = (sid, ad)
        d = dict(decisions[sid])
        rest = [x for x in d["queue"] if x != ad]
        rate = self.contract[ad]
        d.update({"mode": "audience" if d["mode"] == "general" else d["mode"], "ad": ad, "queue": [ad] + rest, "guaranteed": ad,
                  "why": f"Slot kontrak: {self.ad[ad]['brand']} dijamin {rate:g} tayang/jam, sudah {self.plays.get(ad, 0)} tayang"})
        out = dict(decisions)
        out[sid] = d
        return out

    def on_status(self, topic, msg):
        with self.lock:
            self.status[msg["id"]] = msg["state"]

    # ---- penggabungan dan penghalusan ----
    def merged(self):
        now = time.time()
        fresh = [k for k, v in self.nodes.items() if now - v["at"] <= TTL and self.status.get(k) != "offline"]
        counts = {k: 0 for k in config.AGE}
        gen = {"f": 0, "m": 0}
        grp, cage, pair = dict.fromkeys(GRP_KEYS, 0), dict.fromkeys("ymo", 0), dict.fromkeys("ymo", 0)
        fam = 0
        n = 0
        conf = 0.0
        for k in fresh:
            v = self.nodes[k]["vec"]
            for g in config.AGE:
                counts[g] += v["age"][g]
            gen["f"] += v["gen"]["f"]
            gen["m"] += v["gen"]["m"]
            for k in grp:
                grp[k] += v.get("grp", {}).get(k, 0)
            fam += v.get("fam", 0)
            for k in "ymo":
                cage[k] += v.get("cage", {}).get(k, 0)
                pair[k] += v.get("pair", {}).get(k, 0)
            n += v["n"]
            conf += v["conf"]
        return {"total": len(self.nodes), "fresh": len(fresh), "n": n, "counts": counts, "gen": gen, "grp": grp, "cage": cage, "pair": pair, "fam": fam, "conf": conf / len(fresh) if fresh else 0.0}

    def smooth(self, m):
        now = time.time()
        if self.ema is None:
            self.ema = {"t": now, "n": m["n"], "c": dict(m["counts"]), "g": dict(m["gen"]), "grp": dict(m["grp"]), "cage": dict(m["cage"]), "pair": dict(m["pair"]), "fam": m["fam"]}
            return self.ema
        e = self.ema
        a = 1 - math.exp(-(now - e["t"]) / TAU)
        e["n"] += a * (m["n"] - e["n"])
        for k in config.AGE:
            e["c"][k] += a * (m["counts"][k] - e["c"][k])
        e["g"]["f"] += a * (m["gen"]["f"] - e["g"]["f"])
        e["g"]["m"] += a * (m["gen"]["m"] - e["g"]["m"])
        e["fam"] += a * (m["fam"] - e["fam"])
        for name in ("grp", "cage", "pair"):
            for k in e[name]:
                e[name][k] += a * (m[name][k] - e[name][k])
        e["t"] = now
        return e

    @staticmethod
    def describe(n, counts, gen, grp=None, pair=None, fam=0.0):
        grp = grp or dict.fromkeys(GRP_KEYS, 0)
        pair = pair or dict.fromkeys("ymo", 0)
        gt = gen["f"] + gen["m"]
        fshare = gen["f"] / gt if gt else 0.0
        # keluarga: kelompok kecil berisi anak dan dewasa yang berjalan bersama, dan menjadi bagian besar audiens
        family = grp["family"] >= 0.5 and fam >= 0.4 * n and counts["c"] >= 0.5
        # pasangan: kelompok berdua (satu laki-laki, satu perempuan) menjadi mayoritas audiens
        couple = grp["couple"] >= 0.5 and grp["couple"] * 2 >= 0.6 * n and counts["c"] < 0.5
        pa = max("ymo", key=lambda k: pair[k]) if sum(pair.values()) >= 0.5 else None  # usia pasangan yang dominan
        label = "Campuran"
        if n < 0.5:
            label = "Tidak ada audiens"
        elif family:
            label = "Keluarga (dewasa bersama anak)"
        elif couple:
            label = "Pasangan" + {"y": " muda", "m": " dewasa", "o": " senior", None: ""}[pa]
        elif counts["c"] >= 0.5 and (counts["a"] + counts["s"]) < 0.5:
            label = "Anak-anak tanpa dewasa"
        elif n >= 1.5 and gt >= 1.5 and fshare >= 0.75:
            label = "Rombongan perempuan"
        elif gt >= 0.75 and fshare <= 0.25:
            label = "Kelompok laki-laki" if n >= 1.5 else "Laki-laki sendiri"
        elif n < 1.5:
            label = "Perempuan sendiri" if fshare >= 0.5 else "Satu orang"
        return {"label": label, "family": family, "couple": couple, "pair_age": pa if couple else None, "fshare": round(fshare, 2), "gt": gt}

    @staticmethod
    def score(ad, share, n, aud):
        """Skor kecocokan satu iklan dengan audiens. Setiap komponen punya nama agar keputusan bisa dijelaskan."""
        parts = []
        fit = sum(share[g] for g in ad["ages"])
        parts.append(("kelompok usia sesuai target", 0.9 * fit * (0.6 if len(ad["ages"]) >= 3 else 1.0)))
        parts.append(("prioritas kampanye", {"s": 0.05, "r": 0.0}[ad["prio"]]))
        parts.append(("rombongan 3 orang atau lebih", 0.2 if ad.get("group") and n >= 2.5 else 0.0))
        parts.append(("ada anak bersama dewasa (keluarga)", (1.0 if ad.get("family") else -0.4) if aud["family"] else 0.0))   # ada anak: iklan dewasa tidak boleh menang
        kid = 0.3 * min(1.0, share["c"] / 0.3) if "c" in ad["ages"] and share["c"] >= 0.15 else 0.0
        parts.append(("ada anak di audiens", kid))
        parts.append(("audiens berupa pasangan (satu laki-laki, satu perempuan)", 0.9 if ad.get("couple") and aud["couple"] else (-0.6 if ad.get("couple") else 0.0)))
        ca = ad.get("couple_age")
        pa = aud.get("pair_age")
        parts.append(("usia pasangan sesuai target iklan", (0.3 if pa in ca else -0.2) if ca and pa and aud["couple"] else 0.0))
        fem = 0.0
        if ad.get("gender") == "f" and aud["gt"] >= 0.75:
            thr = 0.6 if n < 6 else 0.85   # kerumunan besar: "didominasi perempuan" butuh persentase jauh lebih tinggi
            fem = 0.45 * aud["fshare"] if aud["fshare"] >= thr else (-0.3 if aud["fshare"] <= 0.25 else 0.0)
        parts.append(("audiens didominasi perempuan", fem))
        male = 0.0
        if ad.get("gender") == "m" and aud["gt"] >= 0.75:
            mshare = 1.0 - aud["fshare"]
            male = 0.45 * mshare if mshare >= (0.6 if n < 6 else 0.85) else (-0.3 if mshare <= 0.25 else 0.0)
        parts.append(("audiens didominasi laki-laki", male))
        specific = ("ada anak bersama dewasa (keluarga)", "ada anak di audiens", "audiens berupa pasangan (satu laki-laki, satu perempuan)", "usia pasangan sesuai target iklan", "audiens didominasi perempuan", "audiens didominasi laki-laki")
        evidence = sum(v for name, v in parts if name in specific and v > 0)
        return sum(v for _, v in parts), max(parts, key=lambda x: x[1])[0], evidence

    # ---- keputusan ----
    def umum_dec(self, why):
        """Konten umum: iklan jenis 'Umum' (promosi mal), bukan iklan yang menyasar audiens tertentu."""
        gen = [x["id"] for x in self.ads if x["cat"] == "Umum"]
        if not gen:
            return {sid: {"mode": "general", "ad": None, "cat": None, "why": why, "top": "", "queue": []} for sid in self.screens}
        return {sid: {"mode": "umum", "ad": gen[0], "cat": "Umum", "why": why, "top": "", "queue": gen} for sid in self.screens}

    def general(self, why):
        self.hist.clear()
        self.ema = None
        self.cur_cat = None
        self.cand, self.cand_n = None, 0
        return self.umum_dec(why), {}

    def off(self, why):
        self.hist.clear()
        self.ema = None
        self.cur_cat = None
        self.cand, self.cand_n = None, 0
        self.last_dec = None
        return {sid: {"mode": "off", "ad": None, "cat": None, "why": why, "top": "", "queue": []} for sid in self.screens}, {}

    def decide(self, m):
        a = self.a
        if not m["total"]:
            return self.general("Belum ada kamera aktif.")
        if not m["fresh"]:
            if all(self.status.get(k) == "offline" for k in self.nodes):
                return self.general("Kamera terputus (Last Will MQTT dari broker), layar menayangkan konten umum.")
            return self.general(f"Semua kamera tidak merespons lebih dari {int(TTL)} detik, layar menayangkan konten umum.")
        if m["n"] == 0:
            now = time.time()
            if self.empty_since is None:
                self.empty_since = now
            empty_for = now - self.empty_since
            if empty_for >= self.empty_after:
                return self.off(f"Mal kosong lebih dari {int(self.empty_after)} detik, layar dimatikan untuk menghemat energi.")
            if self.last_dec:  # masa tunggu: iklan yang sedang tayang dibiarkan selesai, belum dimatikan
                return {sid: {**d, "why": f"Tidak ada audiens, layar mati dalam {int(self.empty_after - empty_for) + 1} dtk"} for sid, d in self.last_dec[0].items()}, self.last_dec[1]
            return self.general("Tidak ada audiens terdeteksi, layar menayangkan konten umum.")
        self.empty_since = None
        if m["conf"] < 0.5:
            now = time.time()
            if self.low_since is None:
                self.low_since = now
            if self.last_dec and now - self.low_since < HOLD_LOW:   # gangguan sesaat (orang lewat): pertahankan konteks sebelumnya
                return self.last_dec
            return self.general(f"Deteksi tidak stabil (keyakinan {f2(m['conf'])}), layar menayangkan konten umum.")
        self.low_since = None
        e = self.smooth(m)
        aud = self.describe(e["n"], e["c"], e["g"], e["grp"], e["pair"], e["fam"])
        tot = sum(e["c"].values()) or 1.0
        share = {g: e["c"][g] / tot for g in config.AGE}
        sc = {x["id"]: self.score(x, share, e["n"], aud) for x in self.ads}
        catalog = {k: round(v[0], 2) for k, v in sc.items()}
        by_cat = []
        for cname in [c_ for c_ in self.cats if c_ != "Umum"]:
            ads = sorted([x for x in self.ads if x["cat"] == cname], key=lambda x: -sc[x["id"]][0])
            top = sc[ads[0]["id"]]
            by_cat.append((cname, ads, top[0] if top[2] >= EVIDENCE_MIN else -1.0))   # tanpa bukti spesifik: tidak boleh menang
        # rotasi umum: semua brand bergantian, satu per jenis secara bergiliran
        umum = [x for x in self.ads if x["cat"] == "Umum"] or list(self.ads)
        by_cat.append(("Umum", umum, UMUM_SCORE))
        # Konteks DOMINAN: skor tiap jenis dirata-ratakan selama WINDOW detik terakhir. Orang yang lewat sebentar (wajah tidak
        # terlihat) atau satu dua detik bacaan buruk hanya menggeser rata-rata sedikit, tidak membalik keputusan.
        self.hist.append({c_: max(sc_, 0.0) for c_, _, sc_ in by_cat})
        by_cat = [(c_, ads_, sum(h.get(c_, 0.0) for h in self.hist) / len(self.hist)) for c_, ads_, _ in by_cat]
        best = max(by_cat, key=lambda x: x[2])  # seri: jenis yang lebih dulu di daftar
        if self.cur_cat:
            cur = next((x for x in by_cat if x[0] == self.cur_cat), None)
            if cur and cur[2] >= best[2] - 0.08:
                best = cur
        if self.cur_cat and best[0] != self.cur_cat:
            # satu salah baca (mis. satu orang dewasa terbaca anak) tidak boleh langsung mengganti iklan
            self.cand_n = self.cand_n + 1 if self.cand == best[0] else 1
            self.cand = best[0]
            if self.cand_n < DWELL:
                best = next(x for x in by_cat if x[0] == self.cur_cat)
        else:
            self.cand, self.cand_n = None, 0
        self.cur_cat = best[0]
        # keputusan = jenis terbaik dengan dua brand teratasnya (layar kedua mendapat urutan terbalik, jadi brand selalu beda)
        if best[0] == "Umum" and self.a.mixed == "idle":
            # Audiens campuran: tidak jelas iklan ini untuk siapa, jadi tayangkan iklan umum (promosi mal), bukan iklan bertarget
            out = self.umum_dec(f"{aud['label']} · tidak ada sinyal audiens yang jelas, menayangkan iklan umum")
            self.last_dec = (out, catalog)
            return out, catalog
        if best[0] == "Umum":
            shares = ", ".join(f"{round(share[g] * 100)}% {config.AGE_LABEL[g]}" for g in sorted(config.AGE, key=lambda g: -share[g]) if share[g] >= 0.05)
            ids0 = [x["id"] for x in best[1]]
            if self.umum_off is None:
                self.umum_off = random.randrange(len(ids0))
            ids0 = ids0[self.umum_off:] + ids0[:self.umum_off]
            out = {}
            for k, sid in enumerate(self.screens):
                ids = ids0 if k % 2 == 0 else ids0[len(ids0) // 2:] + ids0[:len(ids0) // 2]   # layar kedua mulai dari tengah daftar: brand beda
                out[sid] = {"mode": "umum", "ad": ids[0], "cat": "Umum", "top": "", "queue": ids,
                            "why": f"{aud['label']} · tidak ada sinyal audiens yang spesifik, semua brand diputar bergantian"}
            self.last_dec = (out, catalog)
            return out, catalog
        self.umum_off = None
        picked = [best]
        pairs = []
        for cname, ads, top in picked:
            p1, p2 = ads[0], ads[1]
            old = self.pair.get(cname)
            if old and {old[0], old[1]} == {p1["id"], p2["id"]} and abs(sc[p1["id"]][0] - sc[p2["id"]][0]) < 0.08:
                p1, p2 = self.ad[old[0]], self.ad[old[1]]
            self.pair[cname] = (p1["id"], p2["id"])
            pairs.append((p1["id"], p2["id"]))
        shares = ", ".join(f"{round(share[g] * 100)}% {config.AGE_LABEL[g]}" for g in sorted(config.AGE, key=lambda g: -share[g]) if share[g] >= 0.05)
        out = {}
        for k, sid in enumerate(self.screens):
            ids = [x for pr in pairs for x in (pr if k % 2 == 0 else pr[::-1])]  # layar kedua memutar urutan tiap pasangan: jenis sama, brand beda
            out[sid] = {"mode": "audience", "ad": ids[0], "cat": best[0], "top": sc[ids[0]][1], "queue": ids,
                        "why": f"{aud['label']} · {shares}"}
        self.last_dec = (out, catalog)
        return out, catalog

    def item(self, ad_id, fmt):
        ad = self.ad[ad_id]
        v = ad["media"]["p"] if fmt == "portrait" and ad["media"].get("p") else {"yt": ad["media"]["yt"], "ar": ad["media"]["ar"]}
        kind = "portrait" if fmt == "portrait" and ad["media"].get("p") else "wide"
        return {"ad": {"id": ad["id"], "name": ad["name"], "brand": ad["brand"], "cat": ad["cat"], "color": ad["color"]}, "video": {"yt": v["yt"], "ar": v["ar"], "src": f"ads/{ad['id']}-{kind}.mp4"}}

    def command_for(self, sid, d, q):
        fmt = self.screens[sid]
        cmd = {"screen": sid, "format": fmt, "ts": int(time.time() * 1000), "mode": d["mode"], "cat": d["cat"], "why": d["why"],
               "ad": None, "video": None, "queue": [], "rotate": d["mode"] == "umum" and not d.get("guaranteed"), "immediate": self.immediate}
        if q:
            cmd["queue"] = [self.item(i, fmt) for i in q["ids"]]
            for it in cmd["queue"]:
                if it["ad"]["id"] in self.contract:
                    it["guaranteed"] = True   # layar tidak memotong iklan kontrak di tengah tayang
            cmd["ad"], cmd["video"] = cmd["queue"][0]["ad"], cmd["queue"][0]["video"]
        return cmd

    # ---- putaran utama ----
    def tick(self):
        with self.lock:
            m = self.merged()
            decisions, catalog = self.decide(m)
            decisions = self.guarantee(decisions)
            aud = self.describe(self.ema["n"], self.ema["c"], self.ema["g"], self.ema["grp"], self.ema["pair"], self.ema["fam"]) if self.ema and m["fresh"] else self.describe(m["n"], m["counts"], m["gen"], m["grp"], m["pair"], m["fam"])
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
            got, exp = sum(r["got"] for r in self.rx.values()), sum(r["exp"] for r in self.rx.values())
            mqtt = {"latency_ms": lat, "delivery_pct": round(100.0 * got / exp, 1) if exp else None, "vectors": got,
                    "vec_bytes": round(statistics.mean(self.vec_bytes)) if self.vec_bytes else None, "images_sent": self.img_msgs}
        now_ms = int(time.time() * 1000)
        t_now = time.time()
        dt = 0.0 if self.last_tick is None else min(t_now - self.last_tick, 5.0)
        self.last_tick = t_now
        for sid, d in decisions.items():
            if d["mode"] == "off":
                self.off_s[sid] = self.off_s.get(sid, 0.0) + dt   # layar mati: hitung detik hemat energi
        if any(d["mode"] != "off" for d in decisions.values()):
            self.on_s += dt
        for sid, d in decisions.items():
            q = {"ids": d["queue"]} if d["mode"] in ("audience", "umum") else None
            key = (d["mode"], tuple(q["ids"]) if q else (), self.immediate, d.get("guaranteed"))
            old = self.cmd.get(sid)
            if old is None or old["key"] != key or now_ms - old["ts"] > 10000:
                cmd = self.command_for(sid, d, q)
                self.cmd[sid] = {"key": key, "ts": cmd["ts"]}
                self.bus.publish(config.T_SCREEN_CMD.format(id=sid), cmd, qos=1, retain=True)
        state = {"ts": int(time.time() * 1000), "state": "none" if not m["total"] else ("edge" if m["fresh"] else "lost"), "n": m["n"], "counts": m["counts"], "gen": m["gen"], "grp": m["grp"], "cage": m["cage"], "pair": m["pair"], "conf": round(m["conf"], 2),
                 "aud": aud, "cat": self.cur_cat, "nodes": nodes, "latency_ms": lat, "mqtt": mqtt, "catalog": catalog,
                                  "settings": {"immediate": self.immediate},
                 "energy": {"off_s": {k: round(v, 1) for k, v in self.off_s.items()}, "watts": self.watts,
                            "saved_wh": round(sum(v / 3600.0 * self.watts.get(k, 200.0) for k, v in self.off_s.items()), 3)},
                 "contracts": self.pacing(),
                 "screens": {sid: {"mode": d["mode"], "ad": d["ad"], "cat": d["cat"], "why": d["why"], "top": d["top"], "queue": d["queue"], "playing": self.playing.get(sid), "guaranteed": d.get("guaranteed")} for sid, d in decisions.items()}}
        self.bus.publish(config.T_AGG_STATE, state, qos=0, retain=True)
        self.hub.publish(state)

    def run(self):
        a = self.a
        app = App()
        app.statics["/"] = os.path.join(config.WEB_DIR, "monitor.html")
        app.statics["/mqtt_panel.js"] = os.path.join(config.WEB_DIR, "mqtt_panel.js")
        app.hubs["/mqtt"] = self.feed_hub
        app.jsons["/mqtt/recent"] = lambda: list(self.feed)
        app.statics["/compact"] = os.path.join(config.WEB_DIR, "monitor_compact.html")   # tampilan satu layar tanpa scroll
        app.hubs["/events"] = self.hub
        def setting(q):
            if "immediate" in q:
                with self.lock:
                    self.immediate = q["immediate"] in ("1", "true", "on")
                print(f"[aggregator] pengaturan: ganti iklan {'langsung' if self.immediate else 'setelah iklan selesai'}", flush=True)
            return {"immediate": self.immediate}

        app.calls["/setting"] = setting
        app.jsons["/config"] = lambda: {"cams": self.cam_ports, "screens": {s: {"port": self.screen_ports.get(s), "format": f} for s, f in self.screens.items()}, "catalog": {"cats": self.cats, "ads": self.ads}}
        app.serve(a.port, host=getattr(a, "bind", "127.0.0.1"))
        self.bus.subscribe("smartsign/camera/+/vector", self.on_vector, qos=1)
        self.bus.subscribe("smartsign/camera/+/status", self.on_status, qos=1)
        self.bus.subscribe("smartsign/screen/+/playing", self.on_playing, qos=1)
        self.bus.raw_hook = self.on_raw
        self.bus.subscribe("smartsign/#", lambda t, m: None, qos=1)   # semua topik, hanya untuk visualisasi (QoS 1 supaya QoS yang tampil = QoS saat diterbitkan)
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
    p.add_argument("--mixed", choices=["idle", "rotate"], default="idle", help="audiens campuran: idle = konten umum tanpa iklan; rotate = semua brand bergantian")
    p.add_argument("--empty-after", type=float, default=6.0, help="detik mal kosong sebelum layar dimatikan")
    p.add_argument("--watts", default="", help="daya layar hasil ukur (watt), mis. standee=95,wide=210; bawaan: asumsi 150/350 W")
    p.add_argument("--contracts", default="", help="jatah tayang berbayar per jam, mis. kidzania=6,pandora=4 (tetap tayang walau audiens tidak cocok)")
    p.add_argument("--bind", default="127.0.0.1", help="alamat halaman pemantau; 0.0.0.0 agar bisa dibuka dari perangkat lain di jaringan")
    p.add_argument("--mqtt-host", default=config.MQTT_HOST)
    p.add_argument("--mqtt-port", type=int, default=config.MQTT_PORT)
    Aggregator(p.parse_args()).run()


if __name__ == "__main__":
    main()
