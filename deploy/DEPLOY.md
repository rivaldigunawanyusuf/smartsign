# Deploy SmartSign ke Ubuntu 22.04 (VPS bersama, RAM 8 GB, disk 20 GB)

Panduan ini menaruh SmartSign di `/var/www/smartsign` dan menyajikannya di `https://smartsign.rivaldigunawanyusuf.com`. VPS dianggap sudah berisi proyek lain, jadi:

- Semua proses SmartSign memakai **rentang port yang tidak umum** (dipilih di langkah 3) dan hanya mendengar di `127.0.0.1`.
- Nginx hanya mendapat **satu berkas situs baru** untuk domain SmartSign. Situs lain dan situs `default` tidak disentuh.
- Firewall tidak perlu dibuka untuk port SmartSign; yang dipakai hanya 80 dan 443 lewat nginx.

| Alamat | Isi | Akses |
| :--- | :--- | :--- |
| `https://smartsign.rivaldigunawanyusuf.com/` | Deck presentasi | Publik |
| `/app/compact` | Dashboard keputusan (1 layar) | Kata sandi |
| `/app/` | Dashboard lengkap | Kata sandi |
| `/svc/standee/` dan `/svc/wide/` | Layar iklan (bisa dibuka di HP) | Kata sandi |
| `/svc/cam-a/` | Pratinjau kamera A | Kata sandi |

Port diturunkan dari satu angka dasar `PORT_BASE`:

| Layanan | Port |
| :--- | :--- |
| Dashboard (agregator) | `PORT_BASE` |
| Broker MQTT | `PORT_BASE + 1` |
| Kamera A dan B | `PORT_BASE + 11`, `PORT_BASE + 12` |
| Layar standee dan wide | `PORT_BASE + 21`, `PORT_BASE + 22` |

Hasil uji: sekitar 0,9 GB RAM saat demo berjalan dan sekitar 0,7 GB disk (`.venv`, `models/`, `samples/`), ditambah video iklan sekitar 140 MB.

## 0. Sebelum mulai: DNS

Di pengelola DNS `rivaldigunawanyusuf.com`, buat record **A** `smartsign` yang mengarah ke IP VPS. Lalu di laptop:

```bash
dig +short smartsign.rivaldigunawanyusuf.com      # harus menampilkan IP VPS
```

## 1. Masuk ke VPS dan siapkan variabel

```bash
ssh user@IP_VPS
export APP_DIR=/var/www/smartsign
export DOMAIN=smartsign.rivaldigunawanyusuf.com
```

Variabel ini dipakai di semua langkah berikut. Kalau sesi SSH terputus, jalankan ulang baris `export`, termasuk `PORT_BASE` dari langkah 3.

## 2. Cek kondisi VPS

```bash
lsb_release -ds                        # Ubuntu 22.04.x
free -h                                # RAM dan swap
df -h /                                # sisa disk, butuh minimal 2 GB kosong
sudo ss -tlnp | grep -E ':(80|443)\s'  # harus nginx yang memegang 80/443
ls /etc/nginx/sites-enabled/           # situs yang sudah ada, JANGAN dihapus
test -e "$APP_DIR" && echo "PERINGATAN: $APP_DIR sudah ada" || echo "$APP_DIR belum ada, aman"
```

Kalau port 80/443 dipegang selain nginx (misalnya Apache atau Caddy), berhenti di sini dan sesuaikan langkah 11 dengan web server itu.

## 3. Pilih rentang port yang masih bebas

Perintah ini mencoba beberapa angka dasar yang tidak umum dan memilih yang keenam port turunannya masih bebas:

```bash
sudo ss -tlnH | awk '{print $4}' | sed 's/.*://' | sort -n | uniq | tr '\n' ' '; echo   # port yang sedang dipakai

for BASE in 47300 51730 38470 44190 56810; do
  busy=""
  for off in 0 1 11 12 21 22; do
    p=$((BASE + off))
    if sudo ss -tlnH "( sport = :$p )" | grep -q .; then busy="$busy $p"; fi
  done
  if [ -z "$busy" ]; then echo "PORT_BASE=$BASE bebas"; export PORT_BASE=$BASE; break; else echo "$BASE bentrok di:$busy"; fi
done
echo "Dipakai: PORT_BASE=$PORT_BASE"
```

Pastikan baris terakhir menampilkan angka. Bila kosong, tambahkan angka lain ke daftar `for BASE in ...` lalu jalankan ulang.

## 4. Pasang paket sistem

```bash
sudo apt update
sudo apt install -y python3-venv python3-pip git nginx apache2-utils libgomp1 rsync curl certbot python3-certbot-nginx
python3 --version        # 3.10.x
```

Swap hanya perlu bila belum ada (`free -h` menunjukkan Swap 0B). Dengan RAM 8 GB, 2 GB sudah cukup:

```bash
if ! swapon --show | grep -q .; then
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
fi
free -h
```

## 5. Ambil kode dan buat user layanan

```bash
sudo mkdir -p /var/www
sudo git clone https://github.com/rivaldigunawanyusuf/smartsign.git "$APP_DIR"
id smartsign >/dev/null 2>&1 || sudo useradd --system --no-create-home --home-dir "$APP_DIR" --shell /usr/sbin/nologin smartsign
sudo chown -R smartsign:smartsign "$APP_DIR"
```

## 6. Virtualenv, library, dan model AI

```bash
cd "$APP_DIR"
sudo -u smartsign python3 -m venv .venv
sudo -u smartsign .venv/bin/pip install --no-cache-dir -r requirements.txt
sudo -u smartsign .venv/bin/python -m smartsign.fetch_models      # sekitar 350 MB
```

## 7. Klip uji dan video iklan

**Tanpa SSH dari laptop (cara paling mudah):** unduh langsung di VPS dengan satu baris:

```bash
cd /var/www/smartsign && sudo -u smartsign git pull -q && sudo -u smartsign .venv/bin/python -m smartsign.fetch_samples && sudo -u smartsign .venv/bin/pip install -q --no-cache-dir yt-dlp && (sudo -u smartsign .venv/bin/python -m smartsign.fetch_ads || echo "Sebagian iklan gagal diunduh"); ls samples ads
```

`fetch_samples` mengunduh klip Pexels dan menyusun `demo-reel.mp4`. Adegan lorong kosong memakai bingkai gelap karena klip `mall-kosong` hanya ada di laptop. YouTube kadang memblokir IP server cloud; bila iklan gagal diunduh, sistem tetap berjalan dan layar menampilkan halaman SmartSign.

**Dengan SSH dari laptop:** salin dari laptop dengan rsync seperti di bawah.


`samples/` dan `ads/` tidak ada di GitHub. Di **VPS**, izinkan user SSH kamu menulis sementara:

```bash
sudo mkdir -p "$APP_DIR/samples" "$APP_DIR/ads"
sudo chown -R "$USER" "$APP_DIR/samples" "$APP_DIR/ads"
```

Di **laptop**, dari folder `smartsign`:

```bash
rsync -avz --progress samples/ user@IP_VPS:/var/www/smartsign/samples/
rsync -avz --progress ads/     user@IP_VPS:/var/www/smartsign/ads/
```

Kembali di **VPS**:

```bash
sudo chown -R smartsign:smartsign "$APP_DIR"
ls "$APP_DIR/samples" "$APP_DIR/ads" | head
```

Tanpa langkah ini sistem tetap berjalan: klip uji Pexels diunduh otomatis saat pertama dipakai. Tetapi `demo-reel`, `mall-kosong`, dan video iklan hanya ada di laptop.

## 8. Buat berkas konfigurasi dari template

```bash
cd "$APP_DIR"
sudo -u smartsign bash deploy/render.sh "$APP_DIR" "$DOMAIN" "$PORT_BASE"
sudo -u smartsign sed -i 's/^SMARTSIGN_CAM=.*/SMARTSIGN_CAM=demo-reel/' deploy/out/smartsign.env   # bila samples/demo-reel.mp4 sudah dikirim
cat deploy/out/smartsign.env
```

## 9. Cek kesiapan dan uji manual

```bash
cd "$APP_DIR"
sudo -u smartsign env SMARTSIGN_PORT_BASE=$PORT_BASE .venv/bin/python preflight.py
sudo -u smartsign env SMARTSIGN_PORT_BASE=$PORT_BASE .venv/bin/python run_demo.py --cam-a rombongan-perempuan
# tunggu sampai muncul "perintah baru: ...", lalu tekan Ctrl+C
```

## 10. Jalankan sebagai layanan systemd

```bash
sudo cp "$APP_DIR/deploy/out/smartsign.service" /etc/systemd/system/smartsign.service
sudo cp "$APP_DIR/deploy/out/smartsign.env" /etc/default/smartsign
sudo systemctl daemon-reload
sudo systemctl enable --now smartsign
sleep 20
sudo systemctl status smartsign --no-pager | head -8
sudo ss -tlnp | grep -E ":($PORT_BASE|$((PORT_BASE+1))|$((PORT_BASE+11))|$((PORT_BASE+21))|$((PORT_BASE+22)))\s"
```

Baris terakhir harus menampilkan port-port itu dengan alamat `127.0.0.1`, bukan `0.0.0.0`.

## 11. Nginx dan kata sandi dashboard

```bash
sudo htpasswd -c /etc/nginx/smartsign.htpasswd juri          # isi kata sandi saat diminta
sudo cp "$APP_DIR/deploy/out/nginx-smartsign.conf" /etc/nginx/sites-available/smartsign
sudo ln -sf /etc/nginx/sites-available/smartsign /etc/nginx/sites-enabled/smartsign
sudo nginx -t && sudo systemctl reload nginx
curl -sI -H "Host: $DOMAIN" http://127.0.0.1/ | head -1         # HTTP/1.1 200 OK
```

Jangan hapus `sites-enabled/default` atau situs lain. Berkas `smartsign.htpasswd` khusus SmartSign, jadi `-c` tidak menimpa kata sandi proyek lain.

## 12. HTTPS

```bash
sudo certbot --nginx -d "$DOMAIN" --redirect --agree-tos -m email@kamu.com --no-eff-email
sudo nginx -t && sudo systemctl reload nginx
```

Certbot hanya mengubah blok `server` milik SmartSign dan memasang perpanjangan otomatis.

## 13. Firewall

```bash
sudo ufw status
```

- Bila **aktif**: pastikan `OpenSSH`, `80`, dan `443` sudah diizinkan (`sudo ufw allow 'Nginx Full'`). Port SmartSign **tidak** perlu dibuka.
- Bila **tidak aktif**: biarkan. Mengaktifkan ufw di VPS bersama bisa memutus proyek lain yang memakai port mereka sendiri.

## 14. Verifikasi dari laptop

```bash
curl -sI https://smartsign.rivaldigunawanyusuf.com/ | head -1                                     # 200
curl -s -o /dev/null -w '%{http_code}\n' https://smartsign.rivaldigunawanyusuf.com/app/compact    # 401 tanpa login
curl -s -u juri:KATA_SANDI https://smartsign.rivaldigunawanyusuf.com/app/config | head -c 200; echo
```

Lalu buka di browser:

- Deck: `https://smartsign.rivaldigunawanyusuf.com/`
- Dashboard: `https://smartsign.rivaldigunawanyusuf.com/app/compact`
- Layar di HP: `https://smartsign.rivaldigunawanyusuf.com/svc/standee/`

## Operasional

Log dan status:

```bash
sudo journalctl -u smartsign -f
free -h && df -h / && systemctl status smartsign --no-pager | head -5
```

Ganti klip kamera atau argumen (misalnya Eco mode, daya hasil ukur):

```bash
sudo nano /etc/default/smartsign      # SMARTSIGN_CAM=mall-kosong, SMARTSIGN_ARGS=--contracts garuda=90 --watts standee=95,wide=210
sudo systemctl restart smartsign
```

Perbarui kode:

```bash
cd /var/www/smartsign
sudo -u smartsign git pull
sudo -u smartsign .venv/bin/pip install --no-cache-dir -r requirements.txt
sudo systemctl restart smartsign
```

Bila berkas di `deploy/` berubah, ulangi langkah 8, 10, dan 11. Nilai `PORT_BASE` tersimpan di `/etc/default/smartsign`.

Audit privasi langsung di server:

```bash
cd /var/www/smartsign
PB=$(grep ^SMARTSIGN_PORT_BASE /etc/default/smartsign | cut -d= -f2)
sudo -u smartsign env SMARTSIGN_PORT_BASE=$PB .venv/bin/python -m smartsign.privacy_audit --seconds 12
```

## Memecahkan masalah

| Gejala | Penyebab dan solusi |
| :--- | :--- |
| `502 Bad Gateway` di `/app/` | Layanan belum jalan atau masih memuat model (10 sampai 20 detik). Cek `journalctl -u smartsign -n 50`. |
| Layanan gagal start, log menyebut port terpakai | Proyek lain mengambil port setelah langkah 3. Ulangi langkah 3, 8, 10, dan 11 dengan `PORT_BASE` baru. |
| Layar iklan hitam | Folder `ads/` kosong. Ulangi langkah 7. |
| Certbot gagal | DNS belum mengarah ke VPS (cek langkah 0) atau port 80 tertutup di firewall penyedia VPS. |
| Diminta login terus | Kata sandi salah. Buat ulang dengan `sudo htpasswd /etc/nginx/smartsign.htpasswd juri`. |

## Catatan desain

Server cloud cocok untuk memamerkan deck dan simulasi dengan klip uji. Pada pemasangan nyata, simpul kamera harus berjalan di perangkat **di lokasi yang sama** dengan CCTV (edge), yaitu mini PC atau NVR di mal. Kalau video CCTV ditarik lewat internet ke server cloud, klaim privasinya hilang. Yang boleh keluar dari lokasi hanya vektor sekitar 277 byte.
