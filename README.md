# SmartSign AIoT

Layar iklan digital (digital signage) di mal yang **menyesuaikan iklan dengan orang yang sedang lewat**, dan **mati sendiri saat lorong kosong**. Kamera CCTV berperan sebagai sensor IoT, model AI berjalan di setiap kamera, dan yang dikirim ke pusat hanya **ringkasan angka** lewat MQTT, bukan video atau wajah. Proyek ini dibuat untuk BINUS Robotics Cup 2026 (AIoT Innovation Competition) oleh tim Edge of Earth.

| Skenario pasangan | Mal kosong (Eco mode) |
|---|---|
| ![Dashboard saat audiens pasangan](assets/dashboard-pasangan.jpg) | ![Dashboard saat mal kosong, kedua layar mati](assets/dashboard-eco-mode.jpg) |

Tangkapan layar di atas adalah halaman `/compact` dari dashboard. Kiri atas: kartu kamera dengan kotak deteksi. Kanan atas: keputusan agregator. Bawah: dua layar (standee portrait dan layar lebar landscape).

## Cara kerja

![Arsitektur SmartSign AIoT](assets/arsitektur.png)

1. **Node kamera** (satu per CCTV) membaca video, lalu di perangkat itu sendiri:
   - YOLOv8n mendeteksi orang dan pelacak IoU mengikutinya antar-bingkai,
   - FairFace (Vision Transformer) menaksir kelompok usia dari wajah, SCRFD dan InsightFace `genderage` menaksir gender,
   - orang yang berdekatan dan sedalam sama dianggap berjalan bersama (pasangan, keluarga, rombongan).
2. Setiap 2 detik node kamera mengirim **satu vektor agregat** (jumlah orang per usia, gender, kelompok, keyakinan; sekitar 270 byte) lewat MQTT. **Gambar tidak pernah dikirim.**
3. **Agregator** (server) menggabungkan vektor semua kamera, menghaluskannya, memberi skor pada katalog iklan dengan komponen yang bisa dijelaskan, lalu mengirim perintah ke tiap layar lewat MQTT.
4. **Layar** (standee portrait dan layar lebar landscape) memutar video iklan sesuai perintah. Layar mati (Eco mode) bila mal kosong lebih dari 6 detik.
5. **Dashboard** web menampilkan keputusan, alasan, energi yang dihemat, dan lalu lintas MQTT.

Aturan keputusan:
- Jenis iklan (anak, pasangan, perhiasan, olahraga, dan seterusnya) hanya **ditargetkan bila ada bukti spesifik** tentang audiens (keluarga, anak, pasangan, rombongan perempuan). Kecocokan usia saja bukan bukti.
- Tanpa bukti, deteksi tidak stabil, atau kamera hilang: layar menayangkan **iklan umum**.
- Skor tiap jenis dirata-ratakan selama 6 detik terakhir, lalu jenis baru harus unggul 2 putaran keputusan berturut-turut (1 putaran = 1 detik) sebelum menggantikan yang tayang; jenis yang sedang tayang dipertahankan bila tertinggal kurang dari 0,08. Gabungan ketiganya membuat layar tidak berganti-ganti.
- Energi yang dihemat dihitung dari **asumsi** daya layar (standee 150 W, layar lebar 350 W), bukan hasil ukur.

### Topik MQTT

| Topik | Arah | Keterangan |
|---|---|---|
| `smartsign/camera/{id}/vector` | kamera ke agregator | vektor agregat, QoS 1 |
| `smartsign/camera/{id}/status` | kamera ke semua | online atau offline (retained, LWT) |
| `smartsign/screen/{id}/command` | agregator ke layar | mode, antrean iklan, alasan (QoS 1, retained) |
| `smartsign/screen/{id}/playing` | layar ke agregator | iklan yang sedang tayang |
| `smartsign/screen/{id}/status` | layar ke semua | online atau offline (retained, LWT) |
| `smartsign/aggregator/state` | agregator ke dashboard | keadaan penuh |

## Struktur repositori

```
run_demo.py            peluncur demo: broker, agregator, kamera, 2 layar sebagai proses terpisah
benchmark.py           uji skenario: klip uji vs jenis iklan yang diharapkan
smartsign/
  camera_node.py       node kamera (deteksi, usia, gender, pengelompokan, kirim vektor)
  aggregator.py        agregator (penggabungan, skor, keputusan, Eco mode, energi)
  screen_node.py       node layar
  broker.py            broker MQTT demo (amqtt)
  fetch_models.py      unduh model ONNX
  fetch_ads.py         unduh video iklan untuk layar (opsional)
  catalog.json         katalog iklan dan jenisnya
  web/                 dashboard (monitor.html, monitor_compact.html) dan halaman layar
assets/                gambar untuk README
```

## Menjalankan dari komputer kosong

Diuji di macOS dengan Python 3.12. Berlaku juga di Linux dan Windows. Disarankan Python 3.10 atau lebih baru.

### 1. Pasang prasyarat

- **Git** dan **Python 3.10+** (python.org atau `brew install python`, `apt install python3 python3-venv`).
- Ruang disk sekitar 1 GB (pustaka Python dan model) dan koneksi internet untuk unduhan pertama.

### 2. Ambil kode dan pasang pustaka

macOS dan Linux:

```bash
git clone <url-repositori-ini> smartsign
cd smartsign
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows (PowerShell):

```powershell
git clone <url-repositori-ini> smartsign
cd smartsign
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Pemasangan pertama bisa memakan beberapa menit.

### 3. Unduh model AI (sekali saja, sekitar 350 MB)

```bash
python -m smartsign.fetch_models
```

Skrip ini mengunduh ke folder `models/`: YOLOv8n (deteksi orang), FairFace ViT (usia dari wajah, sekitar 343 MB), serta detektor wajah dan `genderage` dari paket InsightFace `buffalo_s`.

### 4. Jalankan demo

Cara tercepat, deck dan demo sekaligus (macOS atau Linux):

```bash
./demo-start.sh             # reel 6 adegan, mode LAN, kontrak Garuda 90 dtk/jam; membuka deck dan dashboard
./demo-start.sh --cam-a 0   # argumen lain diteruskan ke run_demo.py, misalnya webcam
./demo-stop.sh              # mematikan semuanya
```

Log tersimpan di `.run/demo.log`. Atau jalankan manual dan pilih satu sumber kamera:

```bash
# a) Klip uji: diunduh otomatis sekali ke folder samples/ (daftar dan lisensinya di bawah)
python run_demo.py --cam-a rombongan-perempuan

# b) Tanpa video apa pun: kamera "kosong", untuk melihat Eco mode (layar mati)
python run_demo.py --cam-a kosong

# c) Webcam laptop (nomor 0), atau berkas video milik sendiri
python run_demo.py --cam-a 0
python run_demo.py --cam-a /jalur/ke/video-saya.mp4
```

Buka di browser:

| Halaman | Alamat |
|---|---|
| Dashboard | http://127.0.0.1:8800/ |
| Dashboard satu layar tanpa scroll | http://127.0.0.1:8800/compact |
| Layar standee (portrait) | http://127.0.0.1:8821/ |
| Layar lebar (landscape) | http://127.0.0.1:8822/ |

Tekan `Ctrl+C` di terminal untuk menghentikan semua proses. Di server yang sudah berisi proyek lain, geser semua port sekaligus dengan `SMARTSIGN_PORT_BASE`, misalnya `SMARTSIGN_PORT_BASE=47300 python run_demo.py` (MQTT 47301, pemantau 47300, kamera 47311, layar 47321/47322). Tambahkan `--two-cams` untuk menjalankan dua kamera sekaligus (kamera B dengan `--cam-b`).

Di dashboard, kartu kamera punya menu untuk mengganti klip. Klip yang ada di folder `samples/` otomatis muncul di daftar itu.

### 5. (Opsional) Video iklan di layar

Tanpa langkah ini sistem tetap berjalan: dashboard dan keputusan agregator tetap benar, tetapi layar tidak punya video untuk diputar. Video iklan tidak ikut di repositori karena milik masing-masing merek. Untuk mengunduhnya dari YouTube (ID-nya ada di `smartsign/catalog.json`):

```bash
pip install yt-dlp
python -m smartsign.fetch_ads
```

Berkas disimpan di `ads/` dengan nama `{id}-wide.mp4` dan `{id}-portrait.mp4`. Anda juga bisa menaruh video sendiri dengan nama yang sama, dan memakai video milik sendiri untuk iklan.

### Menjalankan perangkat secara terpisah (komputer berbeda)

`run_demo.py` hanya memudahkan menjalankan semuanya di satu laptop. Tiap perangkat adalah proses sendiri dan bisa dijalankan di terminal atau komputer berbeda, selama menuju broker MQTT yang sama (`--mqtt-host`):

```bash
python -m smartsign.broker                                   # broker MQTT demo (port 1883)
python -m smartsign.aggregator --cams cam-a=8811
python -m smartsign.screen_node --id standee --format portrait --port 8821
python -m smartsign.screen_node --id wide --format landscape --port 8822
python -m smartsign.camera_node --id cam-a --source 0 --port 8811
```

Untuk produksi, broker demo dapat diganti Mosquitto atau EMQX.

### Benchmark skenario

`benchmark.py` memproses klip dengan kode kamera dan agregator yang sama dengan demo (tanpa MQTT), lalu menghitung berapa persen keputusan agregator sama dengan jenis iklan yang diharapkan. Klip uji tidak ikut di repositori; taruh klip di `samples/` dengan nama seperti yang tercantum di `benchmark.py`, lalu:

```bash
python benchmark.py                 # semua skenario
python benchmark.py pasangan-stasiun
```

### Klip uji dan lisensinya

Semua klip uji yang diunduh otomatis berasal dari Pexels dan memakai [Pexels License](https://www.pexels.com/license/): boleh dipakai gratis, termasuk untuk keperluan komersial, dan boleh diubah. Klip hanya dipakai sebagai pengganti rekaman CCTV untuk menguji sistem, tidak dijual ulang dan tidak ditampilkan sebagai iklan.

| Nama di `samples/` | Pexels ID | Isi | Harapan |
|---|---|---|---|
| `rombongan-perempuan` | [9872555](https://www.pexels.com/video/9872555/) | tiga perempuan dewasa | Perhiasan |
| `pasangan-stasiun` | [13931633](https://www.pexels.com/video/13931633/) | laki-laki dan perempuan, menghadap kamera | Pasangan |
| `pasangan-muda` | [5174176](https://www.pexels.com/video/5174176/) | pasangan muda | Pasangan |
| `keluarga-dengan-anak` | [6300822](https://www.pexels.com/video/6300822/) | orang tua bersama anak | Anak |
| `dua-pria` | [5545117](https://www.pexels.com/video/5545117/) | dua laki-laki dewasa | Olahraga |
| `kerumunan-mal` | [4750056](https://www.pexels.com/video/4750056/) | kerumunan campuran di mal | Umum |
| `kerumunan-mal-2` | [4750083](https://www.pexels.com/video/4750083/) | kerumunan campuran di mal | Umum |
| `mall-kosong` | disiapkan manual | lorong mal tanpa orang | Layar mati |

Video iklan di `ads/` adalah milik masing-masing merek, diunduh dari kanal resmi mereka, dan hanya dipakai untuk demonstrasi nonkomersial. Pemasangan nyata memakai materi iklan dari pengiklan yang membayar slot.

### Jatah tayang iklan berbayar (bukti tayang)

Pengiklan membayar slot tayang, jadi iklan mereka harus tetap tayang walaupun audiens yang terbaca tidak cocok. Opsi `--contracts` memberi jatah tayang per jam:

```bash
python run_demo.py --cam-a demo-reel --contracts garuda=90
```

- Jatah dihitung dari lama layar menyala (Eco mode tidak dihitung) dibanding tayangan yang benar-benar dilaporkan layar.
- Saat konteks netral (iklan umum), iklan yang tertinggal satu tayang langsung disisipkan ke salah satu layar. Saat iklan bertarget sedang berjalan, iklan kontrak baru dipaksa masuk bila tertinggal dua tayang.
- Iklan kontrak tidak dipotong di tengah tayang, juga saat pengaturan "ganti iklan langsung" hidup.
- Setiap tayangan tercatat di `reports/proof-of-play.csv` (waktu, layar, iklan, brand, kontrak atau bukan) sebagai bukti untuk pengiklan. Status jatah tampil di dashboard `/compact`.

## Pembaruan menuju Final (17 Desember 2026)

Progres sejak video Tahap 1, sesuai rencana "perbaikan aturan" dan Tabel 6 proposal:

| Pembaruan | Cara memakai | Kaitan dengan proposal |
|---|---|---|
| Cek kesiapan demo | `python preflight.py` | Model, klip, video iklan, port, dan kecepatan inferensi diperiksa tanpa internet |
| Audit privasi lalu lintas MQTT | `python -m smartsign.privacy_audit --seconds 20` (saat demo berjalan) | Metrik "Privasi: nol gambar, nol identitas" kini diukur dari byte yang lewat broker, bukan diklaim |
| Tingkat pengiriman dan latensi di dashboard | otomatis di `/compact` (pil MQTT) | Target "median < 2 detik, pengiriman >= 95%"; tingkat pengiriman dihitung dari nomor urut (`seq`) vektor |
| Benchmark dengan confusion matrix dan P/R/F1 | `python benchmark.py --report` | Metrik "Kinerja model" Tabel 6; laporan ke `reports/` |
| Label klip dari berkas | `samples/labels.json` | Klip baru dan label penilai independen tanpa mengubah kode |
| Daya layar hasil ukur | `python run_demo.py --watts standee=95,wide=210` | Ganti asumsi 150/350 W dengan hasil colokan pengukur watt |
| Layar dari perangkat yang sudah ada | `python run_demo.py --lan` | HP/tablet/TV di Wi-Fi yang sama menjadi node layar; pratinjau kamera tetap hanya lokal |
| Alasan saat kamera putus | otomatis | Dashboard membedakan putus lewat Last Will MQTT dan diam lebih dari 9 detik |

Uji ketahanan saat demo (terminal kedua): `pkill -9 -f "camera_node --id cam-a"`. Dalam beberapa detik broker menerbitkan Last Will, agregator menandai kamera offline, dan kedua layar beralih ke konten umum.

Klip uji: hasil uji yang dilaporkan tetap angka di proposal (94% dari 90 keputusan pada 6 klip). Klip demo dan klip yang diunduh otomatis kini berasal dari Pexels yang lisensinya jelas.

## Presentasi

Deck interaktif 3D untuk final ada di [`presentation/`](presentation/README.md): situs statis tanpa build step, bisa dijalankan lokal atau di-deploy ke Vercel (Root Directory `presentation`).

## Deploy ke server

Panduan langkah demi langkah untuk Ubuntu 22.04 (RAM 4 GB, disk 20 GB) ada di [`deploy/DEPLOY.md`](deploy/DEPLOY.md). Deck, dashboard, kamera, dan layar dijalankan dengan systemd di balik nginx berkata sandi. Broker MQTT tidak dibuka ke internet.

## Keterbatasan

- Ini **prototipe** yang diuji pada klip video stok, bukan instalasi mal sungguhan. Sebagian klip bukan sudut CCTV asli.
- Hasil uji awal masih kecil (klip pendek, label dibuat tim sendiri), jadi **bukan klaim akurasi**.
- Usia dan gender dibaca dari wajah, sehingga butuh wajah yang terlihat dan cukup besar. Orang yang membelakangi kamera tidak bisa dinilai.
- Model usia FairFace dilaporkan akurasinya sekitar 59% pada sembilan kelas usia; pemisahan anak dari dewasa jauh lebih baik, tetapi belum diukur luas pada data CCTV.
- Penghematan energi dihitung dari asumsi daya layar, bukan hasil ukur.
- Taksiran usia dan gender dari wajah dapat tergolong pemrosesan data biometrik menurut UU PDP No. 27 Tahun 2022. Sebelum dipakai di tempat sungguhan, perlu penilaian dampak pelindungan data dan telaah hukum.

## Lisensi dan atribusi

- **Model**: YOLOv8n dari Ultralytics berlisensi **AGPL-3.0**. Paket InsightFace `buffalo_s` setahu kami hanya untuk riset non-komersial. Model usia FairFace ViT (`dima806/fairface_age_image_detection`) berlisensi Apache-2.0. Periksa ketentuan masing-masing sebelum penggunaan komersial.
- **Klip uji** berasal dari Pexels (Pexels License) dan tidak disertakan di repositori; daftar dan sumbernya ada di bagian "Klip uji dan lisensinya".
- **Iklan** yang ditampilkan di layar adalah milik masing-masing merek dan hanya dipakai untuk demonstrasi non-komersial.
