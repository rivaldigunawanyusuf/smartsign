# Presentasi Final SmartSign AIoT

Deck interaktif 3D untuk final AIoT Innovation Competition, BINUS Robotics Cup 2026 (tim Edge of Earth). Situs statis murni (HTML, CSS, JavaScript) tanpa build step dan tanpa dependensi.

## Isi (13 slide, 12 menit)

| # | Topik | Pembicara | Interaksi |
|---|---|---|---|
| 1 | Cover | Rivaldi | |
| 2 | Masalah: display blindness, energi, privasi | Rivaldi | |
| 3 | Kenapa sekarang: pasar dan regulasi | Rivaldi | grafik 3D pasar |
| 4 | Tanpa perangkat IoT baru | Rivaldi | |
| 5 | Arsitektur dan kontrak MQTT | Rivaldi | klik komponen, 3D ikut menyorot |
| 6 | AI di perangkat tepi | Rivaldi | |
| 7 | Simulator kebijakan keputusan | Naufal | atur audiens, layar 3D berubah |
| 8 | Privacy by design | Naufal | geser jumlah kamera: video vs vektor |
| 9 | Eco mode dan energi | Naufal | kalkulator kWh dan rupiah |
| 10 | Hasil uji | Naufal | tab per klip, transport, cara membaca |
| 11 | Demo langsung | Naufal | salin perintah, tautan dashboard lokal |
| 12 | Keterbatasan dan pengembangan | Rivaldi | |
| 13 | Penutup | Rivaldi | |

## Kontrol

| Tombol | Aksi |
|---|---|
| `→`, `PageDown`, `Spasi` | Slide berikutnya |
| `←`, `PageUp` | Slide sebelumnya |
| `Home` / `End` | Slide pertama / terakhir |
| `1` sampai `9`, `0` | Lompat ke slide 1 sampai 10 |
| `F` | Layar penuh |
| `T` | Mulai/jeda stopwatch 12 menit (klik dua kali tombolnya untuk reset) |

Alamat `#7` membuka slide 7 langsung. Visual 3D bisa diseret dan di-zoom dengan scroll.

## Menjalankan lokal

```bash
npm run dev
# atau: python3 -m http.server 4173 -d public
# buka http://localhost:4173
```

## Deploy ke Vercel

```bash
cd presentation
npx vercel --prod
```

Atau impor repositori di dashboard Vercel dan isi **Root Directory** dengan `presentation`. Tidak perlu build command; `vercel.json` mengarahkan output ke `public/`.

## Offline

Service worker (`public/sw.js`) menyimpan deck setelah dibuka sekali saat online, jadi tetap jalan bila Wi-Fi venue mati. Untuk paling aman, jalankan lokal dengan perintah di atas: tidak butuh internet sama sekali (font jatuh ke font sistem).

## Catatan

- Angka di slide berasal dari proposal dan pengujian ulang repositori (benchmark, audit privasi, metrik MQTT). Angka energi adalah hitungan dari asumsi daya, bukan hasil ukur.
- Tautan di slide 11 menuju `127.0.0.1`, jadi hanya berfungsi di laptop yang sedang menjalankan `run_demo.py`.
