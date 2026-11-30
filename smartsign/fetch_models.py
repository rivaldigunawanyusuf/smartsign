"""Unduh paket InsightFace buffalo_s dan ambil hanya dua model kecil yang dipakai (detektor wajah dan usia+gender)."""
import os
import sys
import urllib.request
import zipfile

from . import config

URL = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_s.zip"
NEED = ("det_500m.onnx", "genderage.onnx")


YOLO = "https://huggingface.co/unity/inference-engine-yolo/resolve/main/models/yolov8n.onnx"  # fp16, 6 MB


FAIRFACE_VIT = "https://huggingface.co/onnx-community/fairface_age_image_detection-ONNX/resolve/main/onnx/model.onnx"  # 343 MB, usia dari wajah


def fetch_face_age():
    """Model usia dari wajah (ViT FairFace, 9 kelas: 0-2, 3-9, 10-19, ...). Menentukan anak vs dewasa."""
    out = os.path.join(config.MODELS_DIR, "fairface_vit.onnx")
    if not os.path.exists(out):
        print("Mengunduh", FAIRFACE_VIT, "(343 MB)")
        urllib.request.urlretrieve(FAIRFACE_VIT, out)
        print("  disimpan:", out)


def fetch_yolo():
    """Detektor orang YOLOv8n. Berkas aslinya fp16 (lambat di CPU), jadi diubah ke fp32 (butuh paket onnx, hanya saat unduh)."""
    out = os.path.join(config.MODELS_DIR, "yolov8n_fp32.onnx")
    if os.path.exists(out):
        return
    import numpy as np
    import onnx
    from onnx import TensorProto as T, numpy_helper
    tmp = os.path.join(config.MODELS_DIR, "yolov8n_fp16.onnx")
    print("Mengunduh", YOLO)
    urllib.request.urlretrieve(YOLO, tmp)
    m = onnx.load(tmp)
    for t in m.graph.initializer:
        if t.data_type == T.FLOAT16:
            t.CopyFrom(numpy_helper.from_array(numpy_helper.to_array(t).astype(np.float32), t.name))
    for vs in (m.graph.input, m.graph.output, m.graph.value_info):
        for v in vs:
            if v.type.tensor_type.elem_type == T.FLOAT16:
                v.type.tensor_type.elem_type = T.FLOAT
    for nd in m.graph.node:
        for a in nd.attribute:
            if a.name == "to" and a.i == T.FLOAT16:
                a.i = T.FLOAT
            if a.name == "value" and a.t.data_type == T.FLOAT16:
                a.t.CopyFrom(numpy_helper.from_array(numpy_helper.to_array(a.t).astype(np.float32)))
    onnx.save(m, out)
    os.remove(tmp)
    print("  disimpan:", out)


def main():
    os.makedirs(config.MODELS_DIR, exist_ok=True)
    fetch_yolo()
    fetch_face_age()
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
