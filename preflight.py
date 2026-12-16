"""Cek kesiapan demo: jalankan di laptop presentasi sebelum sesi final.

  python preflight.py

Memeriksa versi Python, pustaka, model AI, klip uji, video iklan, port yang dipakai, dan kecepatan inferensi YOLO.
Semua pemeriksaan bekerja tanpa internet. Kode keluar 0 = siap demo, 1 = ada yang harus dibereskan.
"""
import importlib
import os
import socket
import sys
import time

from smartsign import config

OK, WARN, FAIL = "[ OK ]", "[ ?? ]", "[GAGAL]"
problems = 0


def line(tag, text):
    global problems
    if tag == FAIL:
        problems += 1
    print(f"  {tag} {text}")


def port_free(port):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def main():
    print("Cek kesiapan demo SmartSign\n")

    print("Lingkungan")
    v = sys.version_info
    line(OK if v >= (3, 10) else FAIL, f"Python {v.major}.{v.minor}.{v.micro}")
    for mod in ("numpy", "cv2", "onnxruntime", "paho.mqtt.client", "amqtt"):
        try:
            importlib.import_module(mod)
            line(OK, f"pustaka {mod}")
        except Exception as e:
            line(FAIL, f"pustaka {mod}: {e}. Jalankan: pip install -r requirements.txt")

    print("\nModel AI (folder models/)")
    for name, need in (("yolov8n_fp32.onnx", True), ("det_500m.onnx", True), ("genderage.onnx", True), ("fairface_vit.onnx", False)):
        p = os.path.join(config.MODELS_DIR, name)
        if os.path.exists(p):
            line(OK, f"{name} ({os.path.getsize(p) / 1e6:.0f} MB)")
        else:
            line(FAIL if need else WARN, f"{name} tidak ada. Jalankan: python -m smartsign.fetch_models")

    print("\nKlip uji (folder samples/)")
    clips = sorted(os.path.splitext(f)[0] for f in os.listdir(config.SAMPLES_DIR)) if os.path.isdir(config.SAMPLES_DIR) else []
    try:
        from benchmark import SKENARIO, load_labels
        want = {**SKENARIO, **load_labels()}
    except Exception:
        want = {}
    for c in sorted(want):
        line(OK if c in clips else WARN, f"{c} (harapan {want[c]})" + ("" if c in clips else ": tidak ada, skenario ini tidak bisa didemokan"))
    extra = [c for c in clips if c not in want]
    if extra:
        line(OK, "klip lain: " + ", ".join(extra))
    if not clips:
        line(FAIL, "folder samples/ kosong: demo hanya bisa memakai webcam (--cam-a 0) atau sumber 'kosong'")

    print("\nVideo iklan (folder ads/)")
    cat = config.load_catalog()
    missing = []
    for ad in cat["ads"]:
        need = [f"{ad['id']}-wide.mp4"] + ([f"{ad['id']}-portrait.mp4"] if ad["media"].get("p") else [])
        missing += [n for n in need if not os.path.exists(os.path.join(config.ADS_DIR, n))]
    total = sum(1 + bool(ad["media"].get("p")) for ad in cat["ads"])
    if not missing:
        line(OK, f"semua {total} berkas video iklan ada (diputar lokal, tidak butuh internet)")
    else:
        line(WARN if len(missing) < total else FAIL, f"{len(missing)} dari {total} berkas tidak ada, layar akan kosong untuk iklan itu: "
             + ", ".join(missing[:6]) + (" ..." if len(missing) > 6 else "") + ". Jalankan: python -m smartsign.fetch_ads")

    print("\nPort")
    for name, port in (("broker MQTT", config.MQTT_PORT), *[(k, v) for k, v in config.PORTS.items()]):
        line(OK if port_free(port) else FAIL, f"{port} ({name})" + ("" if port_free(port) else ": sedang dipakai. Tutup demo lama atau proses lain"))

    print("\nKecepatan inferensi (YOLOv8n, 20 bingkai)")
    try:
        import numpy as np
        from smartsign.vision import PersonDetector
        det = PersonDetector()
        img = np.random.randint(0, 255, (720, 1280, 3), np.uint8)
        det.detect(img)
        t0 = time.perf_counter()
        for _ in range(20):
            det.detect(img)
        ms = (time.perf_counter() - t0) / 20 * 1000
        line(OK if ms < 150 else WARN, f"{ms:.0f} ms per bingkai ({1000 / ms:.0f} fps maks untuk deteksi orang)"
             + ("" if ms < 150 else ": tanpa akselerasi; kamera akan berjalan beberapa fps, masih cukup untuk keputusan tiap 2 detik."
                " Di laptop: tutup aplikasi lain dan sambungkan charger"))
    except Exception as e:
        line(FAIL, f"inferensi gagal: {e}")

    print("\n" + ("SIAP DEMO." if not problems else f"{problems} masalah harus dibereskan sebelum demo."))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
