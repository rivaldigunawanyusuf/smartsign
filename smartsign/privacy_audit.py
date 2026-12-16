"""Audit privasi lalu lintas MQTT: membuktikan, bukan mengklaim, bahwa tidak ada gambar atau identitas yang keluar dari kamera.

Alat ini klien MQTT terpisah yang menyadap SEMUA topik smartsign/# selama beberapa detik, lalu memeriksa tiap muatan:
  - tidak ada gambar mentah (JPEG/PNG/GIF/WebP/BMP) atau gambar ter-base64,
  - vektor kamera hanya memuat kunci yang diizinkan (jumlah agregat), tanpa kotak, wajah, embedding, atau ID pelacak,
  - ukuran pesan (vektor agregat ratusan byte; satu bingkai JPEG 720p puluhan ribu byte).

Jalankan saat demo berjalan:  python -m smartsign.privacy_audit --seconds 20
Hasil ringkas dicetak dan disimpan ke reports/audit-privasi-<waktu>.json. Kode keluar 0 = lulus, 1 = gagal.
"""
import argparse
import json
import os
import statistics
import sys
import time

import paho.mqtt.client as mqtt

from . import config
from .aggregator import looks_like_image

# Kunci yang boleh ada di vektor kamera. Semuanya jumlah agregat atau metrik perangkat.
VEC_TOP = {"node", "seq", "ts", "vec", "fps", "infer_ms"}
VEC_BODY = {"n", "age", "gen", "conf", "grp", "cage", "pair", "fam"}
# Kunci yang menandakan data per orang atau biometrik. Tidak boleh muncul di topik mana pun.
FORBIDDEN = {"box", "bbox", "boxes", "face", "faces", "embedding", "landmarks", "kps", "img", "image", "jpeg", "frame",
             "track", "track_id", "tracks", "person_id", "crop"}


def walk_keys(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            walk_keys(v, out)
    elif isinstance(obj, list):
        for v in obj:
            walk_keys(v, out)
    return out


def main():
    p = argparse.ArgumentParser(description="Audit privasi lalu lintas MQTT SmartSign")
    p.add_argument("--seconds", type=float, default=20.0)
    p.add_argument("--mqtt-host", default=config.MQTT_HOST)
    p.add_argument("--mqtt-port", type=int, default=config.MQTT_PORT)
    a = p.parse_args()

    msgs = []

    def on_msg(_c, _u, m):
        msgs.append((m.topic, bytes(m.payload)))

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"privacy-audit-{os.getpid()}")
    c.on_message = on_msg
    c.on_connect = lambda cl, *_: cl.subscribe("smartsign/#", qos=1)
    try:
        c.connect(a.mqtt_host, a.mqtt_port, keepalive=10)
    except OSError as e:
        print(f"Broker MQTT di {a.mqtt_host}:{a.mqtt_port} tidak terjangkau ({e}). Jalankan demo dulu.")
        return 2
    c.loop_start()
    print(f"Menyadap smartsign/# selama {a.seconds:.0f} detik ...", flush=True)
    time.sleep(a.seconds)
    c.loop_stop()
    c.disconnect()

    images, not_json, bad_keys, forbidden_hits = 0, 0, set(), set()
    per_topic = {}
    vec_sizes = []
    for topic, payload in msgs:
        kind = topic.split("/")[1] + "/" + topic.split("/")[-1] if topic.count("/") >= 2 else topic   # mis. camera/vector
        t = per_topic.setdefault(kind, {"pesan": 0, "byte_maks": 0, "byte": []})
        t["pesan"] += 1
        t["byte_maks"] = max(t["byte_maks"], len(payload))
        t["byte"].append(len(payload))
        if looks_like_image(payload):
            images += 1
        try:
            d = json.loads(payload.decode("utf8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            not_json += 1
            continue
        forbidden_hits |= walk_keys(d, set()) & FORBIDDEN
        if topic.endswith("/vector") and topic.split("/")[1] == "camera":
            vec_sizes.append(len(payload))
            bad_keys |= set(d) - VEC_TOP
            bad_keys |= set(d.get("vec", {})) - VEC_BODY

    vec_n = len(vec_sizes)
    ok = bool(msgs) and vec_n > 0 and images == 0 and not_json == 0 and not bad_keys and not forbidden_hits
    report = {
        "waktu": time.strftime("%Y-%m-%d %H:%M:%S"), "durasi_detik": a.seconds, "total_pesan": len(msgs), "vektor_kamera": vec_n,
        "pesan_berisi_gambar": images, "pesan_bukan_json": not_json, "kunci_tak_diizinkan": sorted(bad_keys),
        "kunci_biometrik_atau_per_orang": sorted(forbidden_hits),
        "ukuran_vektor_byte": {"rata": round(statistics.mean(vec_sizes)) if vec_sizes else None, "maks": max(vec_sizes) if vec_sizes else None},
        "per_topik": {k: {"pesan": v["pesan"], "byte_rata": round(statistics.mean(v["byte"])), "byte_maks": v["byte_maks"]} for k, v in sorted(per_topic.items())},
        "lulus": ok,
    }

    print("\nAUDIT PRIVASI LALU LINTAS MQTT")
    print(f"  Pesan disadap            : {len(msgs)} ({vec_n} vektor kamera)")
    print(f"  Pesan berisi gambar      : {images}")
    print(f"  Pesan bukan JSON         : {not_json}")
    print(f"  Kunci biometrik/per orang: {', '.join(sorted(forbidden_hits)) or 'tidak ada'}")
    print(f"  Kunci vektor tak dikenal : {', '.join(sorted(bad_keys)) or 'tidak ada'}")
    if vec_sizes:
        print(f"  Ukuran vektor            : rata-rata {report['ukuran_vektor_byte']['rata']} B, maks {report['ukuran_vektor_byte']['maks']} B "
              f"(satu bingkai JPEG 720p sekitar 60.000 B)")
    for k, v in report["per_topik"].items():
        print(f"    {k:<24} {v['pesan']:>4} pesan, rata-rata {v['byte_rata']} B")
    if not vec_n:
        print("\n  Belum ada vektor kamera yang tersadap: pastikan node kamera berjalan.")
    print(f"\n  HASIL: {'LULUS, nol gambar dan nol identitas di jaringan' if ok else 'GAGAL'}")

    os.makedirs(os.path.join(config.ROOT, "reports"), exist_ok=True)
    out = os.path.join(config.ROOT, "reports", f"audit-privasi-{time.strftime('%Y%m%d-%H%M%S')}.json")
    with open(out, "w", encoding="utf8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"  Laporan: {out}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
