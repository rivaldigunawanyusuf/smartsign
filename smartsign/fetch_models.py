"""Unduh paket InsightFace buffalo_s dan ambil hanya dua model kecil yang dipakai (detektor wajah dan usia+gender)."""
import os
import sys
import urllib.request
import zipfile

from . import config

URL = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_s.zip"
NEED = ("det_500m.onnx", "genderage.onnx")


def main():
    os.makedirs(config.MODELS_DIR, exist_ok=True)
    if all(os.path.exists(os.path.join(config.MODELS_DIR, n)) for n in NEED):
        print("Model sudah ada.")
        return
    tmp = os.path.join(config.MODELS_DIR, "buffalo_s.zip")
    print("Mengunduh", URL)
    urllib.request.urlretrieve(URL, tmp)
    with zipfile.ZipFile(tmp) as z:
        for n in NEED:
            with z.open(n) as src, open(os.path.join(config.MODELS_DIR, n), "wb") as dst:
                dst.write(src.read())
            print("  diekstrak:", n)
    os.remove(tmp)
    print("Selesai. Model pengenalan wajah (w600k_mbf) sengaja tidak diambil.")


if __name__ == "__main__":
    sys.exit(main())
