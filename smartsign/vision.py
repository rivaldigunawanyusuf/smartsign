"""Penglihatan komputer ringan untuk satu kamera.

- Orang: detektor YOLOv8n (ONNX). Satu kotak per orang, tidak butuh wajah terlihat. Di Mac berjalan di GPU/Neural Engine lewat CoreML.
- Usia: dari TINGGI TUBUH relatif terhadap perspektif (BodyAge), hanya anak vs dewasa. Tidak memakai wajah.
- Gender: tubuh tidak membawa informasi gender, jadi bila wajah kebetulan terlihat dipakai SCRFD-500M + model usia/gender
  InsightFace khusus untuk gender (usia dari model itu dibuang). Tanpa wajah, orang dihitung tanpa gender.
- Orang dilacak antar frame (hanya di memori satu kamera). Tidak ada pengenalan wajah, tidak ada embedding, tidak ada gambar yang dikirim.
"""
import os
from collections import deque

import cv2
import numpy as np
import onnxruntime as ort

from . import config


def _session(path, accel=False, threads=2):
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    opts.intra_op_num_threads = threads  # satu kamera tidak perlu menghabiskan semua inti
    prov = ["CPUExecutionProvider"]
    if accel and not os.environ.get("SMARTSIGN_CPU") and "CoreMLExecutionProvider" in ort.get_available_providers():
        prov = [("CoreMLExecutionProvider", {"MLComputeUnits": "ALL"}), "CPUExecutionProvider"]  # GPU + Neural Engine di Mac
    return ort.InferenceSession(path, opts, providers=prov)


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


class PersonDetector:
    """Detektor orang YOLOv8n (COCO kelas 'person'). Satu kotak per orang, tidak butuh wajah terlihat."""

    def __init__(self, path=None, size=640):
        path = path or os.path.join(config.MODELS_DIR, "yolov8n_fp32.onnx")
        if not os.path.exists(path):
            raise FileNotFoundError(f"Model tidak ditemukan: {path}. Jalankan: python -m smartsign.fetch_models")
        self.sess = _session(path, accel=True)
        self.inp = self.sess.get_inputs()[0].name
        self.size = size

    def detect(self, img, conf=0.35, iou=0.5):
        h, w = img.shape[:2]
        r = min(self.size / w, self.size / h)
        nw, nh = int(w * r), int(h * r)
        px, py = (self.size - nw) // 2, (self.size - nh) // 2
        canvas = np.full((self.size, self.size, 3), 114, np.uint8)
        canvas[py:py + nh, px:px + nw] = cv2.resize(img, (nw, nh))
        x = cv2.dnn.blobFromImage(canvas, 1 / 255.0, (self.size, self.size), swapRB=True)
        o = self.sess.run(None, {self.inp: x})[0][0].T  # 8400 x 84
        sc = o[:, 4]  # kolom 4 = skor kelas person
        m = sc > conf
        o, sc = o[m], sc[m]
        if not len(o):
            return []
        boxes = np.stack([(o[:, 0] - o[:, 2] / 2 - px) / r, (o[:, 1] - o[:, 3] / 2 - py) / r, (o[:, 0] + o[:, 2] / 2 - px) / r, (o[:, 1] + o[:, 3] / 2 - py) / r], 1)
        keep = cv2.dnn.NMSBoxes([[b[0], b[1], b[2] - b[0], b[3] - b[1]] for b in boxes.tolist()], sc.tolist(), conf, iou)
        return [boxes[i].tolist() for i in np.array(keep).flatten()]


class FaceAgeModel:
    """Kelompok usia dari WAJAH: ViT FairFace (9 kelas: 0-2, 3-9, 10-19, 20-29, 30-39, 40-49, 50-59, 60-69, 70+).

    Uji pada klip kita: wajah anak terbaca 0-9 th (92%), wajah dewasa hampir tidak pernah (0-8%). Jauh lebih andal daripada
    model usia angka InsightFace (balita terbaca 22 tahun) dan aturan tinggi tubuh. Dijalankan pada potongan wajah + margin 40%.
    """

    MIDS = np.array([1, 6, 15, 25, 35, 45, 55, 65, 75], np.float32)

    def __init__(self, path=None):
        path = path or os.path.join(config.MODELS_DIR, "fairface_vit.onnx")
        self.sess = _session(path, accel=False, threads=4) if os.path.exists(path) else None

    def predict(self, img, box, margin=0.4):
        """Mengembalikan (peluang anak 0-9 th, taksiran usia) atau None."""
        if self.sess is None:
            return None
        x1, y1, x2, y2 = box
        cx, cy, sz = (x1 + x2) / 2.0, (y1 + y2) / 2.0, max(x2 - x1, y2 - y1) * (1 + margin)
        sc = 224.0 / sz
        m = np.array([[sc, 0, -cx * sc + 112.0], [0, sc, -cy * sc + 112.0]], np.float32)
        c = cv2.warpAffine(img, m, (224, 224), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        x = ((c[:, :, ::-1].astype(np.float32) / 255.0 - 0.5) / 0.5).transpose(2, 0, 1)[None]
        lg = self.sess.run(["logits"], {"pixel_values": x})[0][0]
        p = np.exp(lg - lg.max())
        p /= p.sum()
        return float(p[0] + p[1]), float((p * self.MIDS).sum())


class AttrModel:
    """Model atribut pejalan kaki (ConvNeXt V2 Tiny, Awiros): usia (5 kelas) dan gender dari potongan SATU ORANG, tanpa wajah.

    Dipakai: head `gender` (indeks 0 = perempuan) dan `age`. Kelas usia hasil pemetaan empiris pada klip uji:
    0 = anak, 1 = dewasa muda, 2 = dewasa, 3 = senior, 4 = tidak dapat dipastikan (mis. kepala terpotong).
    Masukan harus nilai piksel mentah 0-255 (RGB): normalisasi ada di dalam model.
    """

    CHILD, UNKNOWN = 0, 4

    def __init__(self, path=None):
        path = path or os.path.join(config.MODELS_DIR, "person_attr.onnx")
        if not os.path.exists(path):
            self.sess = None
            return
        self.sess = _session(path, accel=False, threads=4)   # CoreML justru lebih lambat untuk model ini (batch dinamis)
        self.inp = self.sess.get_inputs()[0].name

    def predict(self, img, boxes):
        """boxes -> daftar (peluang_perempuan, peluang_usia[5])."""
        if self.sess is None or not boxes:
            return []
        xs = []
        for b in boxes:
            x1, y1, x2, y2 = [int(v) for v in b]
            c = img[max(0, y1):max(y2, y1 + 1), max(0, x1):max(x2, x1 + 1)]
            xs.append(cv2.resize(c, (224, 224))[:, :, ::-1].astype(np.float32).transpose(2, 0, 1))
        o = self.sess.run(["gender", "age"], {self.inp: np.stack(xs)})
        return [(float(g[0]), a) for g, a in zip(o[0], o[1])]


class BodyTrack:
    _next = 1

    def __init__(self, box):
        self.id = BodyTrack._next
        BodyTrack._next += 1
        self.box = box
        self.hits, self.miss = 1, 0
        self.vx = self.vy = 0.0     # kecepatan titik tengah (piksel/frame), untuk memperkirakan posisi saat hilang sesaat
        self.edge = False           # kotak terakhir menyentuh tepi bingkai: orang mungkin setengah keluar, jangan cepat dilupakan
        self.motion = None          # rata-rata perubahan piksel di dalam kotak (membedakan orang hidup dari benda diam)
        self.c0 = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        self.travel = 0.0           # jarak terjauh titik tengah dari posisi awal (dalam tinggi kotak)
        self.static = False         # benda diam (manekin, poster): tidak dihitung sebagai orang
        self.ks = deque(maxlen=40)  # tinggi tubuh / jarak ke garis horison, hanya dari kotak yang utuh
        self.rvotes = deque(maxlen=30)  # suara RELATIF: True = jauh lebih pendek dari teman sekelompok di kedalaman sama
        self.votes = deque(maxlen=30)  # tiap pengukuran valid memberi suara: True = tampak seperti anak
        self.last_valid = -10**9    # nomor frame pengukuran tinggi valid terakhir
        self.fage = None            # taksiran usia dari wajah (hanya bila wajah terlihat), dipakai untuk muda/matang/senior
        self.pf = None              # peluang perempuan (rata-rata), None = belum ada wajah yang terlihat
        self.apf = None             # peluang perempuan dari model atribut tubuh (tanpa wajah)
        self.pc = 0.0               # peluang anak dari model atribut (rata-rata bergerak, hanya sampel yang meyakinkan)
        self.n_attr = 0             # jumlah sampel atribut yang meyakinkan
        self.n_seen = 0             # berapa kali model atribut sudah menilai trek ini
        self.cp = 0.0               # peluang anak (0-9 th) dari wajah, rata-rata bergerak
        self.n_age = 0              # jumlah penilaian usia-wajah
        self.fa = None              # taksiran usia (tahun) dari wajah, rata-rata bergerak

    def k(self):
        return float(np.median(self.ks)) if self.ks else None

    def gp(self):
        """Peluang perempuan: dari wajah bila pernah terlihat, jika tidak dari model atribut tubuh. None = belum diketahui."""
        return self.pf if self.pf is not None else (self.apf if self.n_attr >= 3 else None)

    def predicted(self):
        """Posisi perkiraan: kotak terakhir digeser sesuai kecepatan, selama kehilangan deteksi."""
        m = self.miss
        return [self.box[0] + self.vx * m, self.box[1] + self.vy * m, self.box[2] + self.vx * m, self.box[3] + self.vy * m]


class BodyTracker:
    """Pelacak kotak tubuh. ID hanya hidup di memori kamera ini.

    - Pencocokan serakah berdasarkan IoU terhadap posisi PERKIRAAN (memakai kecepatan), dengan syarat tinggi kotak mirip,
      supaya trek anak tidak 'melompat' ke kotak orang dewasa di dekatnya.
    - Orang yang kotaknya menyentuh tepi bingkai diingat lebih lama (edge_miss) dan tetap dihitung, karena ia mungkin
      hanya setengah keluar dan detektor kehilangannya sesaat.
    - Benda diam (manekin, poster) ditandai static dan tidak dihitung.
    """

    def __init__(self, min_hits=3, max_miss=6, iou_thr=0.3, edge_miss=20):
        self.tracks, self.min_hits, self.max_miss, self.iou_thr, self.edge_miss = [], min_hits, max_miss, iou_thr, edge_miss

    @staticmethod
    def _touch(b, W, H):
        return b[0] <= 0.02 * W or b[2] >= 0.98 * W or b[1] <= 0.02 * H or b[3] >= 0.98 * H

    def update(self, boxes, W=None, H=None):
        W, H = W or 10**9, H or 10**9
        cands = []
        for ti, t in enumerate(self.tracks):
            pb = t.predicted()
            ht = max(pb[3] - pb[1], 1.0)
            for di, d in enumerate(boxes):
                hd = max(d[3] - d[1], 1.0)
                touching = t.edge or self._touch(d, W, H)
                ratio = hd / ht
                if not touching and not (0.7 <= ratio <= 1.45):
                    continue   # tinggi berubah drastis: bukan orang yang sama (mis. kotak anak menyatu dengan ibunya)
                v = iou(pb, d)
                if v < self.iou_thr and touching:   # setengah keluar bingkai: kotak mengecil mendadak, tolerir pergeseran
                    cx = abs((pb[0] + pb[2]) / 2 - (d[0] + d[2]) / 2)
                    if cx <= 0.6 * max(pb[2] - pb[0], d[2] - d[0]) and abs(pb[3] - d[3]) <= 0.25 * ht:
                        v = self.iou_thr
                if v >= self.iou_thr:
                    cands.append((v, ti, di))
        cands.sort(reverse=True)
        used_t, used_d = set(), set()
        for v, ti, di in cands:
            if ti in used_t or di in used_d:
                continue
            used_t.add(ti), used_d.add(di)
            t, d = self.tracks[ti], boxes[di]
            cxo, cyo = (t.box[0] + t.box[2]) / 2, (t.box[1] + t.box[3]) / 2
            cxn, cyn = (d[0] + d[2]) / 2, (d[1] + d[3]) / 2
            n = t.miss + 1
            t.vx = 0.6 * t.vx + 0.4 * (cxn - cxo) / n
            t.vy = 0.6 * t.vy + 0.4 * (cyn - cyo) / n
            t.box, t.hits, t.miss = d, t.hits + 1, 0
            t.edge = self._touch(d, W, H)
            t.travel = max(t.travel, ((cxn - t.c0[0]) ** 2 + (cyn - t.c0[1]) ** 2) ** 0.5 / max(d[3] - d[1], 1.0))
        for ti, t in enumerate(self.tracks):
            if ti not in used_t:
                t.miss += 1
        self.tracks += [BodyTrack(boxes[i]) for i in range(len(boxes)) if i not in used_d]
        for t in self.tracks[len(self.tracks) - (len(boxes) - len(used_d)):]:
            t.edge = self._touch(t.box, W, H)
        self.tracks = [t for t in self.tracks if t.miss <= (self.edge_miss if t.edge else self.max_miss)]

    def update_static(self, motion_of, min_frames=40, motion_max=2.0, travel_max=0.12):
        """Tandai benda diam. motion_of(box) -> rata-rata perubahan piksel di kotak. Orang hidup selalu sedikit bergerak
        (napas, bergeser, kamera/gambar bergoyang); manekin dan poster tidak, dan titik tengahnya tidak berpindah."""
        for t in self.tracks:
            if t.miss > 0:
                continue
            m = motion_of(t.box)
            t.motion = m if t.motion is None else 0.9 * t.motion + 0.1 * m
            if t.hits >= min_frames and t.motion < motion_max and t.travel < travel_max:
                t.static = True
            elif t.static and (t.motion >= 2 * motion_max or t.travel >= 2 * travel_max):
                t.static = False

    def active(self):
        return [t for t in self.tracks if t.hits >= self.min_hits and not t.static and (t.miss <= 1 or (t.edge and t.miss <= self.edge_miss))]

    def assign_genders(self, faces, alpha=0.3):
        """Wajah (bila terlihat) dipasangkan ke tubuh yang memuat titik tengah wajah di bagian atasnya. Dipakai untuk gender dan
        usia. Mengembalikan daftar (trek, wajah) yang cocok."""
        matched = []
        for f in faces:
            fx, fy = (f["box"][0] + f["box"][2]) / 2, (f["box"][1] + f["box"][3]) / 2
            for t in self.active():
                x1, y1, x2, y2 = t.box
                if x1 <= fx <= x2 and y1 <= fy <= y1 + 0.45 * (y2 - y1):
                    t.pf = f["p_female"] if t.pf is None else t.pf + alpha * (f["p_female"] - t.pf)
                    t.fage = f["age"] if t.fage is None else t.fage + alpha * (f["age"] - t.fage)
                    matched.append((t, f))
                    break
        return matched


class BodyAge:
    """Kelompok usia dari TINGGI TUBUH relatif, tanpa wajah.

    Kamera setinggi badan melihat garis horison kira-kira di tinggi kamera, sehingga orang dewasa di jarak berbeda punya
    tinggi_px ~ k * (y_kaki - y_horison) dengan k yang sama. Anak (<~10 th, tinggi <~1,2 m) punya k jauh lebih kecil.
    k dewasa diambil dari orang-orang di bingkai (persentil 60, anak umumnya minoritas) dan dicampur dengan nilai awal.
    Hanya anak vs dewasa yang bisa dibedakan dari tubuh; remaja dan lansia tidak (tinggi tubuh remaja ~ dewasa).
    """

    def __init__(self, horizon=0.5, prior=1.3, child_ratio=0.75, min_feet=0.12, min_aspect=1.8, min_samples=4):
        self.horizon, self.prior, self.child_ratio, self.min_feet = horizon, prior, child_ratio, min_feet
        self.min_aspect, self.min_samples = min_aspect, min_samples
        self.ref = prior
        self.crowd = False
        self.frame = 0
        self.fresh_frames = 6   # label anak hanya berlaku bila pengukuran valid terakhir masih baru (~0,6 dtk pada 10 fps)

    def sample(self, t, H):
        y1, y2 = t.box[1], t.box[3]
        dy = y2 - self.horizon * H
        w, h = t.box[2] - t.box[0], y2 - y1
        if y2 >= H - 3 or y1 <= 2 or dy < self.min_feet * H:
            return  # kaki/kepala terpotong atau orang terlalu dekat horison: tidak bisa diukur
        if h / max(w, 1) < self.min_aspect:
            return  # bukan tubuh berdiri yang utuh (duduk, terhalang orang lain): tinggi kotak tidak mewakili tinggi badan
        t.ks.append(h / dy)
        t.votes.append(h / dy / self.ref < self.child_ratio)
        t.last_valid = self.frame

    def relative(self, tracks, H, ratio=0.72, depth=0.12):
        """Bandingkan tinggi di dalam kelompok yang berjalan bersama. Tidak bergantung pada sudut kamera atau horison, dan
        tetap bekerja bila kepala orang dewasa terpotong (tingginya makin besar, perbandingan makin jelas)."""
        for g in link_groups(tracks):
            if len(g) < 2:
                continue
            tall = max(g, key=lambda t: t.box[3] - t.box[1])
            ht = tall.box[3] - tall.box[1]
            for t in g:
                if t is tall:
                    t.rvotes.append(False)
                    continue
                h_t, w_t = t.box[3] - t.box[1], max(t.box[2] - t.box[0], 1.0)
                # Perbandingan hanya sah bila KAKI calon anak terlihat (tidak terpotong tepi bawah), ia berdiri tegak (bukan duduk),
                # dan sedalam sama dengan yang tertinggi. Orang tua boleh terpotong (tingginya makin besar, perbandingan makin jelas).
                # calon anak: kaki harus terlihat; tidak sedang duduk (tas belanja dan lengan melebarkan kotak, jadi batasnya longgar)
                if t.box[3] >= H - 3 or h_t / w_t < 0.9:
                    continue
                # pembanding tertinggi harus orang dewasa yang UTUH (berdiri, atau terpotong di tepi bawah). Potongan badan yang
                # tertutup orang lain bukan pembanding yang sah.
                if not (tall.box[3] >= H - 3 or ht / max(tall.box[2] - tall.box[0], 1.0) >= 1.8):
                    continue
                if h_t / ht < 0.40:   # terlalu kecil untuk anak di kedalaman yang sama: kemungkinan orang jauh
                    continue
                same_depth = abs(t.box[3] - tall.box[3]) <= depth * ht
                t.rvotes.append(bool(same_depth and h_t / ht < ratio))

    def update_ref(self, tracks):
        self.crowd = len(tracks) >= 6   # di kerumunan, orang yang tertutup terukur pendek: aturan tinggi tidak boleh menentukan anak
        ks = [t.k() for t in tracks if len(t.ks) >= self.min_samples]
        w = min(len(ks), 6) / 6.0
        self.ref = w * float(np.percentile(ks, 60)) + (1 - w) * self.prior if ks else self.prior

    def bucket(self, t):
        k = t.k()
        if t.n_age >= 3:
            return "c" if t.cp >= 0.5 else "a"   # usia dari WAJAH menentukan; aturan tinggi tubuh hanya cadangan untuk orang tanpa wajah
        if t.n_attr >= 3:
            return "c" if t.pc >= 0.5 else "a"   # model atribut tubuh (eksperimen, mati bawaan)
        if self.crowd:
            return "a"   # tanpa usia dari wajah, di kerumunan tidak ada dasar yang andal untuk menyebut seseorang anak
        rv = list(t.rvotes)
        if len(rv) >= 8 and sum(rv) / len(rv) >= 0.7:
            return "c"  # jauh lebih pendek dari orang-orang yang berjalan bersamanya, konsisten
        if k is None or len(t.ks) < self.min_samples or self.frame - t.last_valid > self.fresh_frames:
            return "a"  # belum cukup data, atau pengukuran sudah basi (mis. orang duduk / terpotong): jangan menebak anak
        # Label anak sensitif (langsung mengubah iklan), jadi harus didukung banyak pengukuran: minimal 8 suara dan >= 70% bersuara anak.
        v = list(t.votes)
        return "c" if len(v) >= 8 and sum(v) / len(v) >= 0.7 else "a"


def adult_age(t):
    """Sub-kelompok dewasa dari usia wajah: y muda (<30), m matang (30-49), o senior (50+). None bila wajah belum terlihat."""
    a = t.fa if t.n_age >= 2 else t.fage
    if a is None:
        return None
    return "y" if a < 30 else "m" if a < 50 else "o"


def link_groups(tracks):
    """Kelompokkan orang yang berjalan bersama: berdekatan (jarak tengah <= 0,55 x tinggi terbesar atau kotak bersentuhan)
    dan sedalam sama (selisih posisi kaki <= 0,25 x tinggi). Mengembalikan daftar kelompok (daftar trek)."""
    n = len(tracks)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            a, b = tracks[i].box, tracks[j].box
            ha, hb = a[3] - a[1], b[3] - b[1]
            sc = max(ha, hb)
            gap = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))   # celah horizontal antar kotak (0 bila bersentuhan/tumpang-tindih)
            near = abs((a[0] + a[2]) / 2 - (b[0] + b[2]) / 2) <= 0.55 * sc or gap <= 0.08 * sc
            if near and abs(a[3] - b[3]) <= 0.25 * sc:
                parent[find(i)] = find(j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(tracks[i])
    return list(groups.values())


def compose(tracks, is_child):
    """Komposisi audiens: siapa berjalan bersama siapa (lihat link_groups), lalu tiap kelompok digolongkan.

    Mengembalikan: grp (jumlah kelompok per jenis), cage (usia dewasa, per orang), pair (usia pasangan, per pasangan).
    """
    grp = {"couple": 0, "family": 0, "women": 0, "men": 0, "group": 0, "solo": 0}
    fam = 0
    pair = {"y": 0, "m": 0, "o": 0}
    for g in link_groups(tracks):
        kids = [t for t in g if is_child(t)]
        adults = [t for t in g if t not in kids]
        gens = [("f" if t.gp() >= 0.5 else "m") for t in adults if t.gp() is not None]
        if len(g) == 1:
            grp["solo"] += 1
        elif kids and adults and len(g) <= 5:   # keluarga = kelompok KECIL; kelompok besar adalah kerumunan, bukan keluarga
            grp["family"] += 1
            fam += len(g)
        elif len(adults) == 2 and len(gens) == 2 and gens[0] != gens[1]:
            grp["couple"] += 1
            ages = [adult_age(t) for t in adults if adult_age(t)]
            if ages:  # pasangan "muda" bila keduanya muda; "senior" bila salah satunya senior; selebihnya matang
                pair["y" if all(a == "y" for a in ages) else "o" if "o" in ages else "m"] += 1
        elif len(gens) >= 2 and gens.count("f") / len(gens) >= 0.75:
            grp["women"] += 1
        elif len(gens) >= 2 and gens.count("m") / len(gens) >= 0.75:
            grp["men"] += 1
        else:
            grp["group"] += 1
    cage = {"y": 0, "m": 0, "o": 0}
    for t in tracks:
        if not is_child(t) and adult_age(t):
            cage[adult_age(t)] += 1
    return {"grp": grp, "cage": cage, "pair": pair, "fam": fam}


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
