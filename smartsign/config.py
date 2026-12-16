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


# Klip contoh pengganti rekaman CCTV (stok video Mixkit, lisensi gratis). Diunduh sekali ke folder samples/.
MK = "https://assets.mixkit.co/videos/{0}/{0}-720.mp4"
# Hanya klip yang isinya sudah dicek ulang. Mixkit 25516 (dulu "lorong-mal-dewasa-muda") ternyata mengunduh timelapse
# eskalator dari atas, sehingga 0 orang terdeteksi; klip itu kini harus ditaruh manual di samples/.
SAMPLES = {
    "rombongan-perempuan-belanja": MK.format(23412),   # tiga perempuan dewasa di toko pakaian -> Perhiasan
    "pasangan-belanja-natal": MK.format(46530),        # satu laki-laki dan satu perempuan -> Pasangan
    "keluarga-balita-di-taman": MK.format(33176),      # orang tua menuntun balita, menghadap kamera -> Anak
    "keluarga-dari-belakang": MK.format(33729),        # orang tua dan balita dari belakang -> Anak
    "dua-pria-berjalan": MK.format(34222),             # dua laki-laki dewasa berjalan bersama -> Olahraga
}

# Port bawaan (tiap instance punya port web lokalnya sendiri)
PORTS = {"aggregator": 8800, "cam-a": 8811, "cam-b": 8812, "standee": 8821, "wide": 8822}
