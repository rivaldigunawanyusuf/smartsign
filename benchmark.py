"""Benchmark skenario: tiap klip CCTV punya jenis iklan yang DIHARAPKAN. Klip diproses dengan kode kamera dan agregator
yang sama persis dengan demo (tanpa MQTT), lalu dihitung berapa persen waktu keputusan agregator sama dengan yang diharapkan.

  python benchmark.py                 # semua skenario yang klipnya ada di samples/
  python benchmark.py ayah-anak-berjalan-di-mal
  python benchmark.py --report        # + confusion matrix, precision/recall/F1, laporan ke reports/

Label tambahan (klip baru, atau label dari penilai independen) ditaruh di samples/labels.json tanpa mengubah kode:
  {"nama-klip": "Anak", "klip-lain": {"harapan": "Umum", "penilai": "nama penilai", "sumber": "Pexels 123"}}
"""
import argparse
import json
import os
import statistics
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
    "keluarga-balita-di-taman": "Anak",              # Mixkit 33176, luar ruang
    "keluarga-dari-belakang": "Anak",                # Mixkit 33729, luar ruang, wajah tidak terlihat
    "dua-pria-berjalan": "Olahraga",                 # Mixkit 34222, dua laki-laki dari belakang
}


def load_labels():
    """Label dari samples/labels.json (bila ada). Nilai berupa jenis iklan, atau objek dengan kunci "harapan"."""
    path = os.path.join(config.SAMPLES_DIR, "labels.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf8") as f:
        raw = json.load(f)
    return {k: (v["harapan"] if isinstance(v, dict) else v) for k, v in raw.items()}


def clip_exists(name):
    src = resolve_source(name)   # klip contoh yang terdaftar diunduh sekali; selain itu harus sudah ada di samples/
    return isinstance(src, str) and os.path.exists(src)


def metrics(pairs):
    """pairs: daftar (harapan, keputusan) per keputusan. Mengembalikan kelas, matriks, dan P/R/F1 per kelas."""
    classes = sorted({e for e, _ in pairs} | {p for _, p in pairs})
    mat = {e: {p: 0 for p in classes} for e in classes}
    for e, p in pairs:
        mat[e][p] += 1
    per = {}
    for c in classes:
        tp = mat[c][c]
        fp = sum(mat[e][c] for e in classes if e != c)
        fn = sum(mat[c][p] for p in classes if p != c)
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        per[c] = {"precision": prec, "recall": rec, "f1": 2 * prec * rec / (prec + rec) if prec + rec else 0.0, "support": tp + fn}
    present = [c for c in classes if per[c]["support"]]
    macro = sum(per[c]["f1"] for c in present) / len(present) if present else 0.0
    return classes, mat, per, macro


def cam_args(src):
    return SimpleNamespace(id="bench", source=src, port=0, interval=2.0, fps=10.0, det_size=960, det_thresh=0.4, max_width=1280,
                           min_face=20, person_conf=0.35, min_person=0.18, attr="off", face_age="on", gender="face", horizon=0.5, adult_k=1.3,
                           mqtt_host=config.MQTT_HOST, mqtt_port=config.MQTT_PORT)


def agg_args():
    return SimpleNamespace(screens="standee=portrait,wide=landscape", cams="bench=0", screen_ports="", mqtt_host=config.MQTT_HOST,
                           mqtt_port=config.MQTT_PORT, port=0, tick=1.0, empty_after=6.0, mixed="idle", watts="", bind="127.0.0.1")


def run_clip(name, expected, seconds=40, verbose=False):
    cam = CameraNode(cam_args(name))
    agg = Aggregator(agg_args())
    cap = cv2.VideoCapture(resolve_source(name), cv2.CAP_FFMPEG)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    step = max(1, round(fps / 10.0))            # 10 fps efektif, sama dengan kamera sungguhan
    t_clip, next_tick, hit, ticks, labels, ns, kids, walls, hist = 0.0, 2.0, 0, 0, {}, [], 0, [], []
    pairs = []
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
            pairs.append((expected, cat or "Umum"))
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
            "labels": labels, "infer_ms": sum(walls) / len(walls) if walls else 0, "pairs": pairs, "walls": walls}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("clips", nargs="*")
    p.add_argument("--seconds", type=float, default=30)
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--report", action="store_true", help="tulis confusion matrix dan P/R/F1 ke reports/")
    a = p.parse_args()
    labels = {**SKENARIO, **load_labels()}
    todo = {c: labels[c] for c in a.clips} if a.clips else labels
    missing = [c for c in todo if not clip_exists(c)]
    if missing:
        print("Dilewati (klip tidak ada di samples/): " + ", ".join(missing))
    todo = {c: e for c, e in todo.items() if c not in missing}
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
    if not res:
        return 1
    pairs = [x for r in res for x in r["pairs"]]
    walls = [x for r in res for x in r["walls"]]
    hit = sum(e == p for e, p in pairs)
    print(f"  RATA-RATA PER KLIP: {sum(r['akurasi'] for r in res) / len(res) * 100:.0f}% | GABUNGAN: {hit}/{len(pairs)} keputusan "
          f"({hit / len(pairs) * 100:.0f}%) | waktu proses median {statistics.median(walls):.0f} ms, p95 {sorted(walls)[int(0.95 * (len(walls) - 1))]:.0f} ms per bingkai")
    classes, mat, per, macro = metrics(pairs)
    print("\nCONFUSION MATRIX (baris = harapan, kolom = keputusan sistem)")
    w = max(len(c) for c in classes) + 2
    print(" " * w + "".join(f"{c:>{w}}" for c in classes))
    for e in classes:
        print(f"{e:<{w}}" + "".join(f"{mat[e][p]:>{w}}" for p in classes))
    print("\nPER KELAS")
    for c in classes:
        q = per[c]
        print(f"  {c:<12} precision {q['precision']:.2f}  recall {q['recall']:.2f}  F1 {q['f1']:.2f}  (n={q['support']})")
    print(f"  Macro F1: {macro:.2f}  (catatan: per keputusan, bukan per klip; klip sedikit, jadi ini gambaran awal)")
    if a.report:
        os.makedirs(os.path.join(config.ROOT, "reports"), exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        base = os.path.join(config.ROOT, "reports", f"benchmark-{stamp}")
        out = {"waktu": stamp, "klip": [{k: v for k, v in r.items() if k not in ("pairs", "walls")} for r in res],
               "gabungan": {"benar": hit, "keputusan": len(pairs)}, "confusion": mat, "per_kelas": per, "macro_f1": macro,
               "waktu_proses_ms": {"median": statistics.median(walls), "p95": sorted(walls)[int(0.95 * (len(walls) - 1))]}}
        with open(base + ".json", "w", encoding="utf8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        md = [f"# Benchmark SmartSign ({stamp})", "", "| Klip | Harapan | Keputusan | Sesuai | Stabil benar sejak |", "|---|---|---|---|---|"]
        md += [f"| {r['clip']} | {r['expected']} | {r['ticks']} | {r['akurasi'] * 100:.0f}% | "
               + (f"dtk {r['stable']:.0f} dari {r['dur']:.0f}" if r["stable"] is not None else "tidak stabil") + " |" for r in res]
        md += ["", f"Gabungan: {hit}/{len(pairs)} keputusan sesuai harapan. Macro F1 {macro:.2f}.", "",
               "| harapan \\ keputusan | " + " | ".join(classes) + " |", "|---" * (len(classes) + 1) + "|"]
        md += [f"| {e} | " + " | ".join(str(mat[e][p]) for p in classes) + " |" for e in classes]
        with open(base + ".md", "w", encoding="utf8") as f:
            f.write("\n".join(md) + "\n")
        print(f"\nLaporan: {base}.md dan .json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
