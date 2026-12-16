"""Konstanta bersama: topik MQTT, batas usia, katalog iklan, sumber video contoh."""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS_DIR = os.path.join(ROOT, "models")
SAMPLES_DIR = os.path.join(ROOT, "samples")
ADS_DIR = os.path.join(ROOT, "ads")   # video iklan lokal: {id}-wide.mp4 dan {id}-portrait.mp4
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

MQTT_HOST = "127.0.0.1"
MQTT_PORT = 1883

# Topik MQTT (satu kontrak untuk semua perangkat)
T_CAM_VECTOR = "smartsign/camera/{id}/vector"      # kamera -> agregator, QoS 1
T_CAM_STATUS = "smartsign/camera/{id}/status"      # retained, LWT: "offline" saat putus
T_SCREEN_CMD = "smartsign/screen/{id}/command"     # agregator -> layar, retained, QoS 1
T_SCREEN_STATUS = "smartsign/screen/{id}/status"   # retained, LWT
T_SCREEN_PLAYING = "smartsign/screen/{id}/playing"   # retained: iklan yang sedang tayang di layar
T_AGG_STATE = "smartsign/aggregator/state"         # retained, untuk halaman pemantau
T_AGG_STATUS = "smartsign/aggregator/status"       # retained, LWT

AGE = ["c", "t", "a", "s"]  # anak, remaja, dewasa, lansia
AGE_LABEL = {"c": "anak", "t": "remaja", "a": "dewasa", "s": "lansia"}


def age_bucket(age: float) -> str:
    """Kelompok usia kasar. Taksiran usia model berisik, jadi hanya dipakai sebagai kelompok."""
    if age < 10:
        return "c"
    if age < 20:
        return "t"
    if age < 60:
        return "a"
    return "s"


def load_catalog():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalog.json"), encoding="utf8") as f:
        return json.load(f)


# Klip uji pengganti rekaman CCTV: stok video Pexels (Pexels License: boleh dipakai gratis, termasuk komersial, tanpa atribusi).
# Diunduh sekali ke samples/. Tiap klip sudah dicek dengan benchmark.py; sumber dan lisensi dicatat di samples/LICENSES.md.
PX = "https://videos.pexels.com/video-files/{0}/{0}-hd_{1}fps.mp4"
SAMPLES = {
    "rombongan-perempuan": PX.format(9872555, "1280_720_24"),    # tiga perempuan dewasa -> Perhiasan
    "pasangan-stasiun": PX.format(13931633, "720_1280_24"),      # laki-laki dan perempuan menghadap kamera -> Pasangan
    "pasangan-muda": PX.format(5174176, "1280_720_50"),          # pasangan muda -> Pasangan
    "keluarga-dengan-anak": PX.format(6300822, "1280_720_25"),   # orang tua bersama anak -> Anak
    "dua-pria": PX.format(5545117, "720_1280_30"),               # dua laki-laki dewasa -> Olahraga
    "kerumunan-mal": PX.format(4750056, "1280_720_25"),          # kerumunan campuran di mal -> Umum
    "kerumunan-mal-2": PX.format(4750083, "1280_720_25"),        # kerumunan campuran di mal -> Umum
}

# Port bawaan (tiap instance punya port web lokalnya sendiri)
PORTS = {"aggregator": 8800, "cam-a": 8811, "cam-b": 8812, "standee": 8821, "wide": 8822}
