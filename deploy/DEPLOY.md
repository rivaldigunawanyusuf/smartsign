# Deploy SmartSign ke Ubuntu 22.04 (RAM 4 GB, disk 20 GB)

Panduan ini menaruh semuanya di satu server dengan satu pintu masuk (nginx, port 80):

| Alamat | Isi | Akses |
| :--- | :--- | :--- |
| `http://IP/` | Deck presentasi | Publik |
| `http://IP/app/compact` | Dashboard keputusan (1 layar) | Kata sandi |
| `http://IP/app/` | Dashboard lengkap | Kata sandi |
| `http://IP/svc/8821/` dan `/svc/8822/` | Layar iklan standee dan wide (bisa dibuka di HP) | Kata sandi |
| `http://IP/svc/8811/` | Pratinjau kamera A | Kata sandi |

Semua proses SmartSign hanya mendengar di `127.0.0.1`. Broker MQTT (1883) tidak pernah dibuka ke internet.

Kebutuhan hasil uji di Ubuntu 22.04 (Python 3.10.12, RAM 4 GB):

- Disk: sekitar 0,7 GB untuk SmartSign (`.venv` 341 MB, `models/` 344 MB, `samples/` 21 MB), ditambah video iklan.
- RAM: sekitar 0,9 GB terpakai saat demo berjalan, dengan proses kamera sekitar 725 MB.
- CPU tanpa GPU: YOLOv8n sekitar 175 sampai 210 ms per bingkai, jadi kamera berjalan beberapa fps. Ini cukup, karena keputusan dibuat tiap 2 detik.

## 1. Masuk ke server dan perbarui sistem

```bash
ssh root@IP_SERVER            # atau ssh user@IP_SERVER lalu pakai sudo
sudo apt update && sudo apt upgrade -y
```

## 2. Tambah swap 2 GB

Ini untuk jaga-jaga saat `pip install` dan saat model besar dimuat.

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
free -h
```

## 3. Pasang paket sistem

```bash
sudo apt install -y python3-venv python3-pip git nginx apache2-utils ufw libgomp1 curl
python3 --version             # harus 3.10.x
```

## 4. Ambil kode dan buat user layanan

```bash
sudo git clone https://github.com/rivaldigunawanyusuf/smartsign.git /opt/smartsign
sudo useradd --system --no-create-home --home-dir /opt/smartsign --shell /usr/sbin/nologin smartsign
sudo chown -R smartsign:smartsign /opt/smartsign
```

## 5. Buat virtualenv dan pasang library

```bash
cd /opt/smartsign
sudo -u smartsign python3 -m venv .venv
sudo -u smartsign .venv/bin/pip install --no-cache-dir -r requirements.txt
```

`--no-cache-dir` menghemat sekitar 300 MB disk.

## 6. Unduh model AI (sekitar 350 MB)

```bash
sudo -u smartsign .venv/bin/python -m smartsign.fetch_models
```

## 7. Kirim klip uji dan video iklan dari laptop

Folder `samples/` dan `ads/` tidak ada di GitHub: klipnya berlisensi stok dan iklannya milik merek. Siapkan dulu di laptop: `samples/` sudah ada bila demo pernah dijalankan, dan `ads/` bisa diunduh sekali dengan `pip install yt-dlp` lalu `python -m smartsign.fetch_ads` (22 video, sekitar 140 MB). Lalu kirim dari laptop:

```bash
# di SERVER: siapkan folder tujuan
sudo mkdir -p /opt/smartsign/samples /opt/smartsign/ads

# di LAPTOP, dari folder smartsign
rsync -avz samples/ root@IP_SERVER:/opt/smartsign/samples/
rsync -avz ads/     root@IP_SERVER:/opt/smartsign/ads/

# kembali di SERVER: kembalikan kepemilikan ke user layanan
sudo chown -R smartsign:smartsign /opt/smartsign
```

Kalau login SSH bukan `root`, ganti `root@` dengan nama user kamu dan jalankan dulu `sudo chown -R $USER /opt/smartsign/samples /opt/smartsign/ads` di server.

Kalau tidak sempat menyalin `samples/`, klip `pasangan-belanja-natal` dan `rombongan-perempuan-belanja` akan diunduh otomatis dari Mixkit saat pertama dipakai. Klip `mall-kosong` harus disalin dari laptop.

Video iklan juga bisa diunduh langsung di server (`pip install yt-dlp` lalu `python -m smartsign.fetch_ads`), tetapi YouTube sering memblokir IP server cloud. Menyalin dari laptop lebih pasti.

## 8. Cek kesiapan dan uji manual

```bash
cd /opt/smartsign
sudo -u smartsign .venv/bin/python preflight.py
```

Semua baris harus `OK`. Baris kecepatan yang ditandai `??` di server tanpa GPU masih wajar. Lalu uji sebentar:

```bash
sudo -u smartsign .venv/bin/python run_demo.py --cam-a pasangan-belanja-natal
# tunggu sampai muncul "perintah baru: ...", lalu tekan Ctrl+C
```

## 9. Jalankan sebagai layanan systemd

Layanan ini otomatis hidup saat server boot dan restart sendiri bila crash.

```bash
sudo cp /opt/smartsign/deploy/smartsign.service /etc/systemd/system/
sudo cp /opt/smartsign/deploy/smartsign.env /etc/default/smartsign
sudo systemctl daemon-reload
sudo systemctl enable --now smartsign
sudo systemctl status smartsign --no-pager
sudo journalctl -u smartsign -f          # lihat log, Ctrl+C untuk keluar
```

## 10. Pasang nginx dan kata sandi dashboard

```bash
sudo htpasswd -c /etc/nginx/smartsign.htpasswd juri     # isi kata sandi saat diminta
sudo cp /opt/smartsign/deploy/nginx-smartsign.conf /etc/nginx/sites-available/smartsign
sudo ln -sf /etc/nginx/sites-available/smartsign /etc/nginx/sites-enabled/smartsign
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl reload nginx
```

## 11. Firewall

```bash
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
sudo ufw status
```

Jangan buka port 1883, 8800, 8811, 8821, atau 8822. Semuanya sudah lewat nginx.

## 12. Buka di browser

- Deck: `http://IP_SERVER/`
- Dashboard: `http://IP_SERVER/app/compact` (login `juri` dan kata sandi dari langkah 10)
- Layar iklan di HP: `http://IP_SERVER/svc/8821/`

## 13. HTTPS (opsional, bila punya domain)

Arahkan DNS domain ke IP server, ganti `server_name _;` di `/etc/nginx/sites-available/smartsign` dengan nama domain, lalu:

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d smartsign.domainmu.com
```

## Operasional

Ganti klip kamera, misalnya ke mall kosong untuk menunjukkan Eco mode:

```bash
sudo nano /etc/default/smartsign          # ubah SMARTSIGN_CAM=mall-kosong
sudo systemctl restart smartsign
```

Perbarui kode dari GitHub:

```bash
cd /opt/smartsign
sudo -u smartsign git pull
sudo -u smartsign .venv/bin/pip install --no-cache-dir -r requirements.txt
sudo systemctl restart smartsign
```

Kalau ada berkas deploy yang berubah, ulangi juga `cp` di langkah 9 atau 10.

Audit privasi langsung di server, untuk membuktikan nol gambar di jaringan:

```bash
cd /opt/smartsign
sudo -u smartsign .venv/bin/python -m smartsign.privacy_audit --seconds 12
```

Cek pemakaian sumber daya:

```bash
free -h && df -h / && systemctl status smartsign --no-pager | head -5
```

## Memecahkan masalah

| Gejala | Penyebab dan solusi |
| :--- | :--- |
| `502 Bad Gateway` di `/app/` | Layanan belum jalan atau masih memuat model. Cek `journalctl -u smartsign -n 50`. Model butuh 10 sampai 20 detik untuk dimuat. |
| Layar iklan hitam | Folder `ads/` kosong. Lakukan langkah 7. |
| `Killed` saat `pip install` | RAM habis. Pastikan swap di langkah 2 aktif (`free -h`). |
| Kamera berhenti, layar menayangkan iklan umum | Ini perilaku yang benar (Last Will MQTT). Klip berakhir atau URL RTSP tidak terjangkau. |
| Diminta login terus | Kata sandi salah. Buat ulang dengan `sudo htpasswd /etc/nginx/smartsign.htpasswd juri`. |

## Catatan desain

Server cloud cocok untuk memamerkan deck dan simulasi dengan klip uji. Pada pemasangan nyata, simpul kamera harus berjalan di perangkat **di lokasi yang sama** dengan CCTV (edge), yaitu mini PC atau NVR di mal. Kalau video CCTV ditarik lewat internet ke server cloud, klaim privasinya hilang, karena gambar sudah keluar dari lokasi. Yang boleh keluar dari lokasi hanya vektor 277 byte.
