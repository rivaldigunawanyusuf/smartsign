"""Konstanta bersama: topik MQTT, batas usia, katalog iklan, sumber video contoh."""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS_DIR = os.path.join(ROOT, "models")
SAMPLES_DIR = os.path.join(ROOT, "samples")
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

MQTT_HOST = "127.0.0.1"
MQTT_PORT = 1883

# Topik MQTT (satu kontrak untuk semua perangkat)
T_CAM_VECTOR = "smartsign/camera/{id}/vector"      # kamera -> agregator, QoS 1
T_CAM_STATUS = "smartsign/camera/{id}/status"      # retained, LWT: "offline" saat putus
T_SCREEN_CMD = "smartsign/screen/{id}/command"     # agregator -> layar, retained, QoS 1
T_SCREEN_STATUS = "smartsign/screen/{id}/status"   # retained, LWT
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


# Klip contoh pengganti rekaman CCTV (stok video Mixkit, lisensi gratis). Diunduh sekali ke folder samples/.
MK = "https://assets.mixkit.co/videos/{0}/{0}-720.mp4"
SAMPLES = {
    "keluarga": MK.format(46049),     # anak dengan orang tua
    "perempuan": MK.format(23412),    # rombongan perempuan
    "perempuan2": MK.format(9060),    # dua perempuan di mall
    "pria": MK.format(23249),         # pria berbelanja
    "muda": MK.format(8900),          # anak muda campuran
    "mall": MK.format(25516),         # pengunjung berjalan
}

# Port bawaan (tiap instance punya port web lokalnya sendiri)
PORTS = {"aggregator": 8800, "cam-a": 8811, "cam-b": 8812, "standee": 8821, "wide": 8822}
