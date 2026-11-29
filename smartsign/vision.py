"""Penglihatan komputer ringan: detektor wajah SCRFD-500M dan model usia+gender (InsightFace buffalo_s), keduanya ONNX di CPU.

Model pengenalan wajah dalam paket itu sengaja TIDAK dipakai. Tidak ada embedding wajah, tidak ada identitas.
Orang dihitung dari wajah yang terlihat, dilacak antar frame (hanya di memori satu kamera) agar hitungan stabil
dan taksiran usia/gender dirata-ratakan per orang.
"""
import os

import cv2
import numpy as np
import onnxruntime as ort

from . import config


def _session(path):
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    opts.intra_op_num_threads = 2  # satu kamera tidak perlu menghabiskan semua inti
    return ort.InferenceSession(path, opts, providers=["CPUExecutionProvider"])


class SCRFD:
    """Detektor wajah SCRFD-500M (strides 8/16/32, 2 anchor)."""

    def __init__(self, path, size=480):
        self.sess = _session(path)
        self.input_name = self.sess.get_inputs()[0].name
        self.out_names = [o.name for o in self.sess.get_outputs()]
        self.size = size
        self.strides = (8, 16, 32)
        self.anchors = 2
        self.fmc = 3
        self._centers = {}

    def _centers_for(self, h, w, stride):
        key = (h, w, stride)
        if key not in self._centers:
            c = np.stack(np.mgrid[:h, :w][::-1], axis=-1).astype(np.float32)
            c = (c * stride).reshape((-1, 2))
            c = np.stack([c] * self.anchors, axis=1).reshape((-1, 2))
            self._centers[key] = c
        return self._centers[key]

    def detect(self, img, thresh=0.5, nms=0.4):
        """Mengembalikan array (N, 5): x1, y1, x2, y2, skor, dalam koordinat gambar asli."""
        s = self.size
        ih, iw = img.shape[:2]
        ratio = ih / iw
        if ratio > 1.0:
            nh, nw = s, int(s / ratio)
        else:
            nw, nh = s, int(s * ratio)
        scale = nh / ih
        canvas = np.zeros((s, s, 3), np.uint8)
        canvas[:nh, :nw] = cv2.resize(img, (nw, nh))
        blob = cv2.dnn.blobFromImage(canvas, 1.0 / 128, (s, s), (127.5, 127.5, 127.5), swapRB=True)
        outs = self.sess.run(self.out_names, {self.input_name: blob})
        boxes, scores = [], []
        for i, stride in enumerate(self.strides):
            sc = outs[i].reshape(-1)
            bp = outs[i + self.fmc].reshape(-1, 4) * stride
            h, w = s // stride, s // stride
            cen = self._centers_for(h, w, stride)
            idx = np.where(sc >= thresh)[0]
            if not len(idx):
                continue
            c, d = cen[idx], bp[idx]
            boxes.append(np.stack([c[:, 0] - d[:, 0], c[:, 1] - d[:, 1], c[:, 0] + d[:, 2], c[:, 1] + d[:, 3]], axis=1))
            scores.append(sc[idx])
        if not boxes:
            return np.zeros((0, 5), np.float32)
        b = np.concatenate(boxes) / scale
        sc = np.concatenate(scores)
        keep = cv2.dnn.NMSBoxes([[float(x[0]), float(x[1]), float(x[2] - x[0]), float(x[3] - x[1])] for x in b], sc.tolist(), thresh, nms)
        keep = np.array(keep).reshape(-1)
        out = np.hstack([b[keep], sc[keep, None]]).astype(np.float32)
        out[:, [0, 2]] = out[:, [0, 2]].clip(0, iw - 1)
        out[:, [1, 3]] = out[:, [1, 3]].clip(0, ih - 1)
        return out


class GenderAge:
    """Model usia (angka) dan gender, masukan wajah 96x96."""

    def __init__(self, path, mean=0.0, std=1.0):
        self.sess = _session(path)
        self.input_name = self.sess.get_inputs()[0].name
        self.out_names = [o.name for o in self.sess.get_outputs()]
        self.mean, self.std = mean, std

    def predict(self, img, box):
        x1, y1, x2, y2 = box[:4]
        w, h = x2 - x1, y2 - y1
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        sc = 96.0 / (max(w, h) * 1.5)
        m = np.array([[sc, 0, -cx * sc + 48.0], [0, sc, -cy * sc + 48.0]], np.float32)
        crop = cv2.warpAffine(img, m, (96, 96), borderValue=0.0)
        blob = cv2.dnn.blobFromImage(crop, 1.0 / self.std, (96, 96), (self.mean,) * 3, swapRB=True)
        pred = self.sess.run(self.out_names, {self.input_name: blob})[0][0]
        e = np.exp(pred[:2] - pred[:2].max())
        p = e / e.sum()  # indeks 0 = perempuan, 1 = laki-laki
        return float(p[0]), float(pred[2] * 100.0)


class FaceAnalyzer:
    def __init__(self, det_size=480, models_dir=config.MODELS_DIR):
        det = os.path.join(models_dir, "det_500m.onnx")
        ga = os.path.join(models_dir, "genderage.onnx")
        for p in (det, ga):
            if not os.path.exists(p):
                raise FileNotFoundError(f"Model tidak ditemukan: {p}. Jalankan: python -m smartsign.fetch_models")
        self.det = SCRFD(det, det_size)
        self.ga = GenderAge(ga)

    def analyze(self, img, thresh=0.5, min_face=28):
        """Daftar wajah: box, skor, peluang perempuan, taksiran usia."""
        res = []
        for b in self.det.detect(img, thresh):
            if min(b[2] - b[0], b[3] - b[1]) < min_face:
                continue
            pf, age = self.ga.predict(img, b)
            res.append({"box": b[:4].tolist(), "score": float(b[4]), "p_female": pf, "age": age})
        return res


def iou(a, b):
    ix1, iy1, ix2, iy2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


class Track:
    _next = 1

    def __init__(self, f):
        self.id = Track._next
        Track._next += 1
        self.box = f["box"]
        self.age = f["age"]
        self.pf = f["p_female"]
        self.hits = 1
        self.miss = 0

    def bucket(self):
        return config.age_bucket(self.age)

    def update(self, f, alpha=0.3):
        self.box = f["box"]
        self.age += alpha * (f["age"] - self.age)
        self.pf += alpha * (f["p_female"] - self.pf)
        self.hits += 1
        self.miss = 0


class Tracker:
    """Pelacak IoU sederhana. ID hanya hidup di memori kamera ini dan tidak pernah dikirim ke mana pun."""

    def __init__(self, min_hits=3, max_miss=6, iou_thr=0.25):
        self.tracks = []
        self.min_hits, self.max_miss, self.iou_thr = min_hits, max_miss, iou_thr

    def update(self, faces):
        unmatched = list(range(len(faces)))
        for t in sorted(self.tracks, key=lambda t: -t.hits):
            best, bi = 0.0, -1
            for i in unmatched:
                v = iou(t.box, faces[i]["box"])
                if v > best:
                    best, bi = v, i
            if bi >= 0 and best >= self.iou_thr:
                t.update(faces[bi])
                unmatched.remove(bi)
            else:
                t.miss += 1
        for i in unmatched:
            self.tracks.append(Track(faces[i]))
        self.tracks = [t for t in self.tracks if t.miss <= self.max_miss]
        return self.active()

    def active(self):
        """Orang yang saat ini terlihat dan sudah terkonfirmasi."""
        return [t for t in self.tracks if t.hits >= self.min_hits and t.miss <= 1]
