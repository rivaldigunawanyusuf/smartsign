"""Benchmark skenario: tiap klip CCTV punya jenis iklan yang DIHARAPKAN. Klip diproses dengan kode kamera dan agregator
yang sama persis dengan demo (tanpa MQTT), lalu dihitung berapa persen waktu keputusan agregator sama dengan yang diharapkan.

  python benchmark.py                 # semua skenario
  python benchmark.py ayah-anak-berjalan-di-mal
"""
import argparse
import sys
import time
from types import SimpleNamespace

import cv2

from smartsign import aggregator as agg_mod, camera_node as cam_mod, config
from smartsign.aggregator import Aggregator
from smartsign.camera_node import CameraNode, resolve_source

class Jam:
    """Jam virtual: waktu kamera dan agregator mengikuti waktu KLIP, bukan jam dinding, supaya benchmark bisa lebih cepat dari real-time."""
    t = 1000.0

    def time(self):
        return self.t

    def __getattr__(self, k):
        return getattr(time, k)


JAM = Jam()
cam_mod.time = agg_mod.time = JAM

# klip -> jenis iklan yang diharapkan. Ground truth dibuat manual dari isi klip.
SKENARIO = {
    "keluarga-dua-anak-di-mal": "Anak",              # dua anak bergandengan dengan orang tua
    "ayah-anak-berjalan-di-mal": "Anak",             # ayah menuntun anak kecil
    "rombongan-perempuan-belanja": "Perhiasan",      # tiga perempuan dewasa
    "pasangan-belanja-natal": "Pasangan",            # satu laki-laki dan satu perempuan
    "jalur-pertokoan-ramai-keluarga": "Umum",        # kerumunan padat: tanpa sinyal yang jelas, iklan umum
    "kelompok-laki-laki-di-mal": "Olahraga",         # tiga laki-laki berjalan bersama
    "lorong-mal-dewasa-muda": "Umum",                # kerumunan dewasa campuran tanpa sinyal khusus: jangan menargetkan
    "mall-kosong": "MATI",                           # mal kosong: layar harus dimatikan (hemat energi)
}


def cam_args(src):
    return SimpleNamespace(id="bench", source=src, port=0, interval=2.0, fps=10.0, det_size=960, det_thresh=0.4, max_width=1280,
                           min_face=20, person_conf=0.35, min_person=0.18, attr="off", face_age="on", gender="face", horizon=0.5, adult_k=1.3,
                           mqtt_host=config.MQTT_HOST, mqtt_port=config.MQTT_PORT)


def agg_args():
    return SimpleNamespace(screens="standee=portrait,wide=landscape", cams="bench=0", screen_ports="", mqtt_host=config.MQTT_HOST,
                           mqtt_port=config.MQTT_PORT, port=0, tick=1.0, empty_after=6.0, mixed="idle")


def run_clip(name, expected, seconds=40, verbose=False):
    cam = CameraNode(cam_args(name))
    agg = Aggregator(agg_args())
    cap = cv2.VideoCapture(resolve_source(name), cv2.CAP_FFMPEG)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    step = max(1, round(fps / 10.0))            # 10 fps efektif, sama dengan kamera sungguhan
    t_clip, next_tick, hit, ticks, labels, ns, kids, walls, hist = 0.0, 2.0, 0, 0, {}, [], 0, [], []
    f = 0
    while t_clip < seconds:
        ok, img = cap.read()
        if not ok:
            break               # klip habis: berhenti, tidak diulang (pengulangan mereset pelacak dan merusak ukuran)
        f += 1
        if f % step:
            continue
        t_clip += step / fps
        JAM.t = 1000.0 + t_clip
        if img.shape[1] > 1280:
            img = cv2.resize(img, (1280, int(img.shape[0] * 1280 / img.shape[1])))
        w0 = time.perf_counter()
        cam.step(img)
        while cam.attr_busy or cam.fage_busy:   # kamera sungguhan punya ~100 ms antar frame; tunggu model atribut agar jumlah sampelnya setara
            time.sleep(0.003)
        walls.append((time.perf_counter() - w0) * 1000)
        cam.counts.append((JAM.time(), len(cam.tracker.active())))
        if t_clip >= next_tick:
            next_tick += 1.0
            now = JAM.time()
            vec = cam.vector()
            agg.nodes["bench"] = {"vec": vec, "at": now, "ts": 0, "fps": 10, "infer_ms": 0}
            m = agg.merged()
            dec, _ = agg.decide(m)
            cat = "MATI" if dec["standee"]["mode"] == "off" else dec["standee"]["cat"]
            hist.append((t_clip, cat))
            if t_clip < 5:      # 5 detik awal: pelacak dan rata-rata masih menghangat
                continue
            ticks += 1
            hit += cat == expected
            label = agg.describe(agg.ema["n"], agg.ema["c"], agg.ema["g"], agg.ema["grp"], agg.ema["pair"], agg.ema["fam"])["label"] if agg.ema else "-"
            labels[label] = labels.get(label, 0) + 1
            ns.append(vec["n"])
            kids += vec["age"]["c"] > 0
            if verbose:
                print(f"  t={t_clip:5.1f}s n={vec['n']} umur={vec['age']} gen={vec['gen']} conf={vec['conf']} -> {label} / {cat}")
    # waktu sampai keputusan benar DAN tetap benar sampai klip habis (None = tidak pernah stabil benar)
    stable = None
    for t, c in reversed(hist):
        if c != expected:
            break
        stable = t
    return {"stable": stable, "dur": t_clip, "clip": name, "expected": expected, "akurasi": hit / ticks if ticks else 0.0, "ticks": ticks, "n_rata": sum(ns) / len(ns) if ns else 0,
            "labels": labels, "infer_ms": sum(walls) / len(walls) if walls else 0}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("clips", nargs="*")
    p.add_argument("--seconds", type=float, default=30)
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args()
    todo = {c: SKENARIO[c] for c in a.clips} if a.clips else SKENARIO
    res = []
    for clip, exp in todo.items():
        print(f"\n== {clip} (harapan: {exp})", flush=True)
        r = run_clip(clip, exp, a.seconds, a.verbose)
        res.append(r)
        print(f"   akurasi keputusan: {r['akurasi'] * 100:.0f}% dari {r['ticks']} keputusan | rata-rata {r['n_rata']:.1f} orang | label: {r['labels']}")
        print(f"   benar dan tetap benar sejak detik {r['stable']:.0f} dari {r['dur']:.0f}" if r["stable"] is not None else "   tidak pernah stabil benar")
    print("\n" + "=" * 72 + "\nRINGKASAN")
    for r in res:
        st = f"stabil benar sejak {r['stable']:.0f}/{r['dur']:.0f} dtk" if r["stable"] is not None else "tidak stabil benar"
        print(f"  {r['clip']:<30} harapan {r['expected']:<10} akurasi {r['akurasi'] * 100:4.0f}%  {st:<28} ({r['infer_ms']:.0f} ms/frame)")
    if res:
        print(f"  RATA-RATA: {sum(r['akurasi'] for r in res) / len(res) * 100:.0f}%")


if __name__ == "__main__":
    sys.exit(main())
