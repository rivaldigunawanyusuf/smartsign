"""Node kamera: satu proses = satu kamera CCTV.

Membaca video (webcam, berkas, URL, atau RTSP), mendeteksi wajah + usia + gender di perangkat ini juga, melacak orang,
lalu hanya mengirim VEKTOR AGREGAT lewat MQTT. Gambar tidak pernah dikirim lewat jaringan MQTT.
Pratinjau berkotak deteksi hanya disajikan di port lokal perangkat ini (untuk operator di tempat).

Contoh: python -m smartsign.camera_node --id cam-a --source lorong-mal-dewasa-muda --port 8811
"""
import argparse
import hashlib
import os
import statistics
import threading
import time
import urllib.request
from collections import deque

import cv2
import numpy as np

from . import config
from .mqtt_util import Bus
from .vision import AttrModel, BodyAge, FaceAgeModel, BodyTracker, FaceAnalyzer, PersonDetector, compose
from .webserver import App, Frames, Hub

# BGR, rona sama dengan legenda dashboard (oker, rose, biru, hijau) tetapi lebih terang agar terlihat di atas video
COLORS = {"c": (74, 148, 201), "t": (147, 122, 194), "a": (192, 156, 127), "s": (114, 173, 147)}
LABEL_INK = (10, 19, 23)   # #17130a: teks gelap di atas label berwarna terang
TEAM = "SmartSign | Tim Edge of Earth | BINUS University"
NAMES = {"c": "Anak", "t": "Remaja", "a": "Dewasa", "s": "Lansia"}


def resolve_source(src):
    """Nama klip contoh -> berkas di samples/ (diunduh sekali). Angka -> webcam. Lainnya dipakai apa adanya."""
    if src.isdigit():
        return int(src)
    for ext in (".mp4", ".webm", ".mov", ".mkv"):
        local = os.path.join(config.SAMPLES_DIR, src + ext)
        if os.path.exists(local):  # klip di samples/ dipakai langsung dengan nama tanpa ekstensi
            return local
    url = config.SAMPLES.get(src)
    if url is None and src.startswith("http"):
        url = src
    if url is None:
        return src
    os.makedirs(config.SAMPLES_DIR, exist_ok=True)
    name = src if src in config.SAMPLES else hashlib.md5(src.encode()).hexdigest()[:10]
    path = os.path.join(config.SAMPLES_DIR, name + ".mp4")
    if not os.path.exists(path):
        print(f"Mengunduh klip contoh '{src}' ...", flush=True)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (SmartSign sample fetch)"})   # CDN stok menolak klien tanpa User-Agent
        with urllib.request.urlopen(req, timeout=60) as r, open(path + ".part", "wb") as f:
            f.write(r.read())
        os.replace(path + ".part", path)
    return path


class BlankCap:
    """Sumber 'kosong': bingkai hitam tanpa orang. Dipakai untuk mengosongkan satu kamera saat mendemokan satu skenario."""

    def __init__(self):
        self.f = np.zeros((720, 1280, 3), np.uint8)
        cv2.putText(self.f, "kamera kosong", (470, 370), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (90, 90, 90), 2, cv2.LINE_AA)

    def isOpened(self):
        return True

    def read(self):
        return True, self.f.copy()

    def grab(self):
        return True

    def release(self):
        pass

    def get(self, *_):
        return 0

    def set(self, *_):
        return True


class CameraNode:
    def __init__(self, a):
        self.a = a
        self.stop = threading.Event()
        self.frames, self.hub = Frames(), Hub()
        self.person = PersonDetector()
        self.fage_model = FaceAgeModel() if a.face_age == "on" and a.gender == "face" else None   # usia dari wajah (ViT FairFace)
        self.fage_busy = False
        self.attr = AttrModel() if a.attr == "on" else None   # usia dan gender dari tubuh
        self.face = FaceAnalyzer(det_size=a.det_size) if a.gender == "face" else None   # hanya untuk gender
        self.age = BodyAge(horizon=a.horizon, prior=a.adult_k)
        self.tracker = BodyTracker(min_hits=3, max_miss=int(a.fps * 0.8) + 1, edge_miss=int(a.fps * 2))
        self.bus = Bus(a.id, config.T_CAM_STATUS.format(id=a.id), host=a.mqtt_host, port=a.mqtt_port, info={"source": a.source})
        self.fps_t = deque(maxlen=30)
        self.infer = deque(maxlen=30)
        self.counts = deque()  # (waktu, n) untuk keyakinan
        self.prev_gray = None
        self.attr_busy = False
        self.kid_hist = deque()  # (waktu, jumlah anak) untuk ingatan singkat
        self.last_vec = None
        self.published = 0
        self.source = a.source
        self.pending = None   # nama klip yang diminta operator lewat dropdown di halaman pemantau

    # ---- vektor agregat ----
    def vector(self):
        act = self.tracker.active()
        age = {k: 0 for k in config.AGE}
        f = m = 0
        now0 = time.time()
        for t in act:
            age[self.age.bucket(t)] += 1
            gp = t.gp()
            if gp is not None:
                if gp >= 0.5:
                    f += 1
                else:
                    m += 1
        # Ingatan singkat anak: kotak anak sering terpotong atau lepas dari pelacak sesaat. Anak yang terlihat dalam
        # 5 detik terakhir tetap dihitung, selama masih ada dewasa di bingkai (tidak menambah jumlah orang).
        self.kid_hist.append((now0, age["c"]))
        while self.kid_hist and now0 - self.kid_hist[0][0] > 5.0:
            self.kid_hist.popleft()
        kids = max(c for _, c in self.kid_hist)
        extra = min(max(0, kids - age["c"]), age["a"] - 1 if age["a"] > 1 else 0)
        age["c"] += extra
        age["a"] -= extra
        now = time.time()
        while self.counts and now - self.counts[0][0] > self.a.interval:
            self.counts.popleft()
        ns = [n for _, n in self.counts]
        n = len(act)
        # keyakinan = seberapa stabil hitungan: porsi sampel yang selisihnya dari hitungan sekarang masih dalam batas wajar
        # (±1 orang, atau ±25% pada kerumunan besar). Selisih satu-dua orang di kerumunan tidak dianggap tidak stabil.
        tol = max(1.0, 0.25 * n)
        conf = round(sum(1 for x in ns if abs(x - n) <= tol) / len(ns), 2) if ns else 0.0
        return {"n": n, "age": age, "gen": {"f": f, "m": m}, "conf": conf, **compose(act, lambda t: self.age.bucket(t) == "c")}

    def publish(self):
        vec = self.vector()
        fps = len(self.fps_t) / (self.fps_t[-1] - self.fps_t[0]) if len(self.fps_t) > 1 and self.fps_t[-1] > self.fps_t[0] else 0.0
        self.seq = getattr(self, "seq", 0) + 1   # nomor urut: agregator menghitung tingkat pengiriman dari celahnya
        msg = {"node": self.a.id, "seq": self.seq, "ts": int(time.time() * 1000), "vec": vec, "fps": round(fps, 1),
               "infer_ms": round(statistics.mean(self.infer), 1) if self.infer else 0}
        if self.bus.publish(config.T_CAM_VECTOR.format(id=self.a.id), msg, qos=1):
            self.published += 1
        self.last_vec = msg
        self.hub.publish({**msg, "published": self.published, "connected": self.bus.connected.is_set(), "source": self.source})

    def step(self, img):
        """Satu frame: deteksi orang, gender dari wajah (bila terlihat), usia dari tinggi tubuh, pelacakan."""
        a = self.a
        t1 = time.time()
        H = img.shape[0]
        # Audiens = orang yang cukup dekat untuk bisa melihat layar. Orang kecil di kejauhan tidak dihitung.
        near = [b for b in self.person.detect(img, conf=a.person_conf) if (b[3] - b[1]) >= a.min_person * H]
        gray = cv2.cvtColor(cv2.resize(img, (img.shape[1] // 4, img.shape[0] // 4)), cv2.COLOR_BGR2GRAY)
        diff = cv2.absdiff(gray, self.prev_gray).astype(np.float32) if self.prev_gray is not None and self.prev_gray.shape == gray.shape else None
        self.prev_gray = gray
        self.tracker.update(near, img.shape[1], H)
        if diff is not None:
            def motion_of(b):
                x1, y1, x2, y2 = [max(0, int(v / 4)) for v in b]
                r = diff[y1:max(y2, y1 + 1), x1:max(x2, x1 + 1)]
                return float(r.mean()) if r.size else 0.0
            self.tracker.update_static(motion_of)
        self.nframe = getattr(self, "nframe", 0) + 1
        if self.face and self.nframe % 3 == 0:   # gender tidak perlu dihitung tiap frame
            matched = self.tracker.assign_genders(self.face.analyze(img, thresh=a.det_thresh, min_face=a.min_face))
            self.read_face_age(img, matched)
        self.age.frame += 1
        for t in self.tracker.active():
            self.age.sample(t, H)
        self.age.relative(self.tracker.active(), H)
        self.read_attrs(img, H)
        self.age.update_ref(self.tracker.active())
        self.infer.append((time.time() - t1) * 1000)

    def read_face_age(self, img, matched):
        """Satu wajah per giliran (yang paling jarang dinilai) dinilai model usia-wajah di thread terpisah (~180 ms)."""
        if self.fage_model is None or self.fage_model.sess is None or self.fage_busy or not matched:
            return
        t, f = min(matched, key=lambda m: m[0].n_age)
        self.fage_busy = True
        x1, y1, x2, y2 = f["box"]
        pad = int(max(x2 - x1, y2 - y1) * 0.8)
        X1, Y1 = max(0, int(x1) - pad), max(0, int(y1) - pad)
        crop = img[Y1:int(y2) + pad, X1:int(x2) + pad].copy()
        box = [x1 - X1, y1 - Y1, x2 - X1, y2 - Y1]
        threading.Thread(target=self._fage_job, args=(t, crop, box), daemon=True).start()

    def _fage_job(self, t, crop, box):
        try:
            r = self.fage_model.predict(crop, box)
            if r:
                pc, age = r
                t.cp = pc if t.n_age == 0 else t.cp + 0.35 * (pc - t.cp)
                t.fa = age if t.fa is None else t.fa + 0.35 * (age - t.fa)
                t.n_age += 1
        finally:
            self.fage_busy = False

    def read_attrs(self, img, H):
        """Serahkan SATU orang per giliran ke thread model atribut (yang paling jarang dinilai lebih dulu). Model ini ~120 ms per
        orang di CPU, jadi dijalankan di thread terpisah supaya deteksi dan pelacakan tetap 10 fps."""
        if self.attr is None or self.attr.sess is None or self.attr_busy:
            return
        cand = [t for t in self.tracker.active() if t.miss == 0 and (t.box[3] - t.box[1]) >= max(64, 0.15 * H)]
        if not cand:
            return
        t = min(cand, key=lambda t: t.n_seen)
        x1, y1, x2, y2 = [int(v) for v in t.box]
        crop = img[max(0, y1):max(y2, y1 + 1), max(0, x1):max(x2, x1 + 1)].copy()
        self.attr_busy = True
        threading.Thread(target=self._attr_job, args=(t, crop), daemon=True).start()

    def _attr_job(self, t, crop):
        try:
            h, w = crop.shape[:2]
            res = self.attr.predict(crop, [[0, 0, w, h]])
            if res:
                pf, ap = res[0]
                t.n_seen += 1
                if ap[AttrModel.UNKNOWN] < 0.5:   # kepala/badan terpotong: tidak bisa dinilai, bukan bukti
                    t.apf = pf if t.apf is None else t.apf + 0.3 * (pf - t.apf)
                    t.pc = float(ap[AttrModel.CHILD]) if t.n_attr == 0 else t.pc + 0.35 * (float(ap[AttrModel.CHILD]) - t.pc)
                    t.n_attr += 1
        finally:
            self.attr_busy = False

    # ---- gambar pratinjau (hanya lokal) ----
    def draw(self, img):
        for t in self.tracker.active():
            x1, y1, x2, y2 = [int(v) for v in t.box]
            b = self.age.bucket(t)
            gq = t.gp()
            label = NAMES[b] + ("" if gq is None else " P" if gq >= 0.5 else " L")
            cv2.rectangle(img, (x1, y1), (x2, y2), COLORS[b], 2)
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            cv2.rectangle(img, (x1, max(0, y1 - th - 8)), (x1 + tw + 8, y1), COLORS[b], -1)
            cv2.putText(img, label, (x1 + 4, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, LABEL_INK, 1, cv2.LINE_AA)
        h = img.shape[0]
        (tw, th), _ = cv2.getTextSize(TEAM, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        cv2.rectangle(img, (0, h - th - 14), (tw + 16, h), (20, 20, 20), -1)
        cv2.putText(img, TEAM, (8, h - 7), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (240, 245, 247), 1, cv2.LINE_AA)
        return img

    def run(self):
        a = self.a
        app = App()
        app.streams["/stream.mjpg"] = self.frames
        app.statics["/"] = os.path.join(config.WEB_DIR, "camera.html")
        app.hubs["/events"] = self.hub
        app.jsons["/state"] = lambda: {"id": a.id, "source": self.source, "vector": self.last_vec, "connected": self.bus.connected.is_set()}

        def clips():
            d = config.SAMPLES_DIR
            names = sorted(os.path.splitext(f)[0] for f in os.listdir(d) if f.lower().endswith((".mp4", ".webm", ".mov", ".mkv"))) if os.path.isdir(d) else []
            return sorted(names, key=lambda n: (n != "mall-kosong", n))  # "mall-kosong" selalu paling atas

        def set_source(q):
            name = q.get("name", "")
            if name not in clips() and name != "kosong":
                return {"ok": False, "error": "klip tidak ada"}
            self.pending = name
            return {"ok": True, "source": name}

        app.jsons["/sources"] = lambda: {"current": self.source, "clips": clips()}
        app.calls["/source"] = set_source
        app.serve(a.port)
        self.bus.start()
        print(f"[{a.id}] pratinjau lokal http://127.0.0.1:{a.port}/stream.mjpg | sumber: {a.source}", flush=True)

        def open_source(name):
            if name == "kosong":
                return BlankCap(), "kosong", 0
            sr = resolve_source(name)
            c = cv2.VideoCapture(sr) if isinstance(sr, int) else cv2.VideoCapture(sr, cv2.CAP_FFMPEG)
            if not c.isOpened():
                return None, sr, 0
            # Klip diputar REAL-TIME: yang dibaca mengikuti jam dinding, frame di antaranya dilewati.
            f = c.get(cv2.CAP_PROP_FPS) if not isinstance(sr, int) else 0
            return c, sr, (f if 1 < f < 240 else 0)

        cap, src, src_fps = open_source(a.source)
        if cap is None:
            raise SystemExit(f"[{a.id}] sumber video tidak bisa dibuka: {a.source}")
        min_dt = 1.0 / a.fps
        t_prev = time.time()
        next_pub = time.time() + a.interval
        try:
            while not self.stop.is_set():
                t0 = time.time()
                if self.pending:
                    nc, nsr, nf = open_source(self.pending)
                    if nc is not None:
                        cap.release()
                        cap, src, src_fps, self.source = nc, nsr, nf, self.pending
                        self.tracker.tracks.clear()
                        self.prev_gray = None
                        self.counts.clear()
                        print(f"[{a.id}] sumber diganti: {self.source}", flush=True)
                    self.pending = None
                if src_fps:
                    skip = int((t0 - t_prev) * src_fps) - 1
                    for _ in range(max(0, min(skip, int(src_fps)))):
                        cap.grab()
                t_prev = t0
                ok, img = cap.read()
                if not ok:  # klip habis: ulang dari awal (rekaman diputar berulang seperti CCTV langsung)
                    if isinstance(src, int):
                        time.sleep(0.2)
                        continue
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    self.tracker.tracks.clear()
                    self.prev_gray = None
                    continue
                h, w = img.shape[:2]
                if w > a.max_width:
                    img = cv2.resize(img, (a.max_width, int(h * a.max_width / w)))
                self.step(img)
                self.counts.append((time.time(), len(self.tracker.active())))
                self.fps_t.append(time.time())
                ok2, jpg = cv2.imencode(".jpg", self.draw(img), [cv2.IMWRITE_JPEG_QUALITY, 70])
                if ok2:
                    self.frames.set(jpg.tobytes())
                if time.time() >= next_pub:
                    self.publish()
                    next_pub = time.time() + a.interval
                dt = time.time() - t0
                if dt < min_dt:
                    time.sleep(min_dt - dt)
        except KeyboardInterrupt:
            pass
        finally:
            cap.release()
            self.bus.stop()


def main():
    p = argparse.ArgumentParser(description="Node kamera SmartSign")
    p.add_argument("--id", required=True, help="ID kamera, mis. cam-a")
    p.add_argument("--source", default="mall-kosong", help="nama klip contoh, berkas, URL/RTSP, atau nomor webcam")
    p.add_argument("--port", type=int, required=True, help="port pratinjau lokal")
    p.add_argument("--interval", type=float, default=2.0, help="detik antar pesan MQTT")
    p.add_argument("--fps", type=float, default=10.0, help="batas FPS pemrosesan")
    p.add_argument("--det-size", type=int, default=960, help="ukuran masukan detektor (kelipatan 32)")
    p.add_argument("--det-thresh", type=float, default=0.4)
    p.add_argument("--max-width", type=int, default=1280)
    p.add_argument("--min-face", type=int, default=20, help="lebar wajah minimum (piksel) agar dihitung")
    p.add_argument("--min-person", type=float, default=0.18, help="tinggi kotak minimal (porsi tinggi bingkai) agar dihitung sebagai audiens")
    p.add_argument("--face-age", choices=["on", "off"], default="on", help="usia dari wajah (ViT FairFace) untuk menentukan anak dan usia dewasa")
    p.add_argument("--attr", choices=["on", "off"], default="off", help="EKSPERIMEN: model atribut pejalan kaki. Kelas usianya mencampur remaja/dewasa muda dengan anak, jadi tidak dipakai secara bawaan")
    p.add_argument("--person-conf", type=float, default=0.35, help="ambang keyakinan detektor orang")
    p.add_argument("--gender", choices=["face", "off"], default="face", help="face: gender dari wajah bila terlihat; off: tanpa gender")
    p.add_argument("--horizon", type=float, default=0.5, help="posisi garis horison di bingkai (0 atas, 1 bawah); 0.5 untuk kamera setinggi badan")
    p.add_argument("--adult-k", type=float, default=1.3, help="nilai awal rasio tinggi orang dewasa terhadap jarak ke horison")
    p.add_argument("--mqtt-host", default=config.MQTT_HOST)
    p.add_argument("--mqtt-port", type=int, default=config.MQTT_PORT)
    CameraNode(p.parse_args()).run()


if __name__ == "__main__":
    main()
