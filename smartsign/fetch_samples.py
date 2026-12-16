"""Unduh klip uji Pexels ke samples/ lalu susun demo-reel.mp4 (enam adegan, sekitar 128 detik).

Dipakai di server yang tidak bisa menerima salinan samples/ dari laptop:
    python -m smartsign.fetch_samples            # unduh klip yang belum ada, buat demo-reel bila belum ada
    python -m smartsign.fetch_samples --rebuild  # susun ulang demo-reel walaupun sudah ada

Urutan adegan sudah diuji dengan benchmark.py: klip vertikal (dua-pria) ditaruh setelah adegan keluarga, karena klip
vertikal sebelum adegan keluarga menggeser patokan tinggi badan sehingga anak tidak terbaca.
"""
import argparse
import os

import cv2
import numpy as np

from . import config
from .camera_node import resolve_source

REEL = [("rombongan-perempuan", 20), ("pasangan-muda", 20), ("keluarga-dengan-anak", 20),
        ("kerumunan-mal", 18), ("dua-pria", 20), ("mall-kosong", 30)]
W, H, FPS = 1280, 720, 25


def empty_frame():
    """Pengganti klip mal kosong bila tidak ada: bingkai gelap tanpa orang (Eco mode tetap teruji)."""
    f = np.full((H, W, 3), 32, np.uint8)
    cv2.putText(f, "lorong kosong", (500, 370), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (90, 90, 90), 2, cv2.LINE_AA)
    return f


def read_frames(path):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or FPS
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f)
    cap.release()
    return frames, fps


def fit(f):
    h, w = f.shape[:2]
    s = min(W / w, H / h)
    r = cv2.resize(f, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    canvas = np.full((H, W, 3), 20, np.uint8)
    y, x = (H - r.shape[0]) // 2, (W - r.shape[1]) // 2
    canvas[y:y + r.shape[0], x:x + r.shape[1]] = r
    return canvas


def build_reel(out_path):
    tmp = out_path + ".part.mp4"
    out = cv2.VideoWriter(tmp, cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    if not out.isOpened():
        raise SystemExit("VideoWriter gagal dibuka (codec mp4v tidak tersedia)")
    t = 0
    for name, secs in REEL:
        path = os.path.join(config.SAMPLES_DIR, name + ".mp4")
        frames, fps = read_frames(path) if os.path.exists(path) else ([], FPS)
        if not frames:
            frames, fps = [empty_frame()], FPS
            print(f"  {name}: tidak ada, diganti bingkai kosong")
        step = fps / FPS
        k = 0.0
        for _ in range(int(secs * FPS)):
            out.write(fit(frames[int(k) % len(frames)]))
            k += step
        print(f"  {name}: detik {t} sampai {t + secs}", flush=True)
        t += secs
    out.release()
    os.replace(tmp, out_path)


def main():
    p = argparse.ArgumentParser(description="Unduh klip uji Pexels dan susun demo-reel")
    p.add_argument("--rebuild", action="store_true", help="susun ulang demo-reel walaupun sudah ada")
    a = p.parse_args()
    os.makedirs(config.SAMPLES_DIR, exist_ok=True)
    for name in config.SAMPLES:
        path = resolve_source(name)
        print(f"OK {name}: {os.path.getsize(path) // 1024} KB", flush=True)
    reel = os.path.join(config.SAMPLES_DIR, "demo-reel.mp4")
    if a.rebuild or not os.path.exists(reel):
        print("Menyusun demo-reel.mp4 ...", flush=True)
        build_reel(reel)
    print(f"Selesai: {reel} ({os.path.getsize(reel) // (1024 * 1024)} MB)")


if __name__ == "__main__":
    main()
