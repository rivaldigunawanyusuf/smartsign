"""Node kamera: satu proses = satu kamera CCTV.

Membaca video (webcam, berkas, URL, atau RTSP), mendeteksi wajah + usia + gender di perangkat ini juga, melacak orang,
lalu hanya mengirim VEKTOR AGREGAT lewat MQTT. Gambar tidak pernah dikirim lewat jaringan MQTT.
Pratinjau berkotak deteksi hanya disajikan di port lokal perangkat ini (untuk operator di tempat).

Contoh: python -m smartsign.camera_node --id cam-a --source keluarga --port 8811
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
from .vision import FaceAnalyzer, Tracker
from .webserver import App, Frames, Hub

COLORS = {"c": (12, 135, 232), "t": (159, 64, 214), "a": (237, 128, 47), "s": (111, 157, 42)}  # BGR
NAMES = {"c": "Anak", "t": "Remaja", "a": "Dewasa", "s": "Lansia"}


def resolve_source(src):
    """Nama klip contoh -> berkas di samples/ (diunduh sekali). Angka -> webcam. Lainnya dipakai apa adanya."""
    if src.isdigit():
        return int(src)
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
        urllib.request.urlretrieve(url, path)
    return path


class CameraNode:
    def __init__(self, a):
        self.a = a
        self.stop = threading.Event()
        self.frames, self.hub = Frames(), Hub()
        self.analyzer = FaceAnalyzer(det_size=a.det_size)
        self.tracker = Tracker(min_hits=3, max_miss=int(a.fps * 0.8) + 1)
        self.bus = Bus(a.id, config.T_CAM_STATUS.format(id=a.id), host=a.mqtt_host, port=a.mqtt_port, info={"source": a.source})
        self.fps_t = deque(maxlen=30)
        self.infer = deque(maxlen=30)
        self.counts = deque()  # (waktu, n) untuk keyakinan
        self.last_vec = None
        self.published = 0

    # ---- vektor agregat ----
    def vector(self):
        act = self.tracker.active()
        age = {k: 0 for k in config.AGE}
        f = m = 0
        for t in act:
            age[t.bucket()] += 1
            if t.pf >= 0.5:
                f += 1
            else:
                m += 1
        now = time.time()
        while self.counts and now - self.counts[0][0] > self.a.interval:
            self.counts.popleft()
        ns = [n for _, n in self.counts]
        n = len(act)
        conf = round(sum(1 for x in ns if x == n) / len(ns), 2) if ns else 0.0
        return {"n": n, "age": age, "gen": {"f": f, "m": m}, "conf": conf}

    def publish(self):
        vec = self.vector()
        fps = len(self.fps_t) / (self.fps_t[-1] - self.fps_t[0]) if len(self.fps_t) > 1 and self.fps_t[-1] > self.fps_t[0] else 0.0
        msg = {"node": self.a.id, "ts": int(time.time() * 1000), "vec": vec, "fps": round(fps, 1),
               "infer_ms": round(statistics.mean(self.infer), 1) if self.infer else 0}
        if self.bus.publish(config.T_CAM_VECTOR.format(id=self.a.id), msg, qos=1):
            self.published += 1
        self.last_vec = msg
        self.hub.publish({**msg, "published": self.published, "connected": self.bus.connected.is_set(), "source": self.a.source})

    # ---- gambar pratinjau (hanya lokal) ----
    def draw(self, img):
        for t in self.tracker.active():
            x1, y1, x2, y2 = [int(v) for v in t.box]
            b = t.bucket()
            label = f"{NAMES[b]} {'P' if t.pf >= 0.5 else 'L'}"
            cv2.rectangle(img, (x1, y1), (x2, y2), COLORS[b], 2)
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            cv2.rectangle(img, (x1, max(0, y1 - th - 8)), (x1 + tw + 8, y1), COLORS[b], -1)
            cv2.putText(img, label, (x1 + 4, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        return img

    def run(self):
        a = self.a
        app = App()
        app.streams["/stream.mjpg"] = self.frames
        app.hubs["/events"] = self.hub
        app.jsons["/state"] = lambda: {"id": a.id, "source": a.source, "vector": self.last_vec, "connected": self.bus.connected.is_set()}
        app.serve(a.port)
        self.bus.start()
        print(f"[{a.id}] pratinjau lokal http://127.0.0.1:{a.port}/stream.mjpg | sumber: {a.source}", flush=True)

        src = resolve_source(a.source)
        cap = cv2.VideoCapture(src) if isinstance(src, int) else cv2.VideoCapture(src, cv2.CAP_FFMPEG)
        if not cap.isOpened():
            raise SystemExit(f"[{a.id}] sumber video tidak bisa dibuka: {a.source}")
        min_dt = 1.0 / a.fps
        next_pub = time.time() + a.interval
        try:
            while not self.stop.is_set():
                t0 = time.time()
                ok, img = cap.read()
                if not ok:  # klip habis: ulang dari awal (rekaman diputar berulang seperti CCTV langsung)
                    if isinstance(src, int):
                        time.sleep(0.2)
                        continue
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    self.tracker.tracks.clear()
                    continue
                h, w = img.shape[:2]
                if w > a.max_width:
                    img = cv2.resize(img, (a.max_width, int(h * a.max_width / w)))
                t1 = time.time()
                faces = self.analyzer.analyze(img, thresh=a.det_thresh)
                self.infer.append((time.time() - t1) * 1000)
                self.tracker.update(faces)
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
    p.add_argument("--source", default="keluarga", help="nama klip contoh, berkas, URL/RTSP, atau nomor webcam")
    p.add_argument("--port", type=int, required=True, help="port pratinjau lokal")
    p.add_argument("--interval", type=float, default=2.0, help="detik antar pesan MQTT")
    p.add_argument("--fps", type=float, default=10.0, help="batas FPS pemrosesan")
    p.add_argument("--det-size", type=int, default=480, help="ukuran masukan detektor (kelipatan 32)")
    p.add_argument("--det-thresh", type=float, default=0.5)
    p.add_argument("--max-width", type=int, default=640)
    p.add_argument("--mqtt-host", default=config.MQTT_HOST)
    p.add_argument("--mqtt-port", type=int, default=config.MQTT_PORT)
    CameraNode(p.parse_args()).run()


if __name__ == "__main__":
    main()
