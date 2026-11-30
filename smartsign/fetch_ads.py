"""Unduh video iklan untuk layar demo ke folder ads/ (satu berkas per iklan dan format).

Daftar iklan dan ID YouTube-nya ada di smartsign/catalog.json. Berkas yang sudah ada dilewati.
Iklan adalah milik masing-masing merek dan hanya dipakai untuk demonstrasi non-komersial.

  pip install yt-dlp
  python -m smartsign.fetch_ads
"""
import os
import sys

from . import config

# Resolusi dibatasi agar berkas kecil dan cukup untuk demo.
FMT_LANDSCAPE = "bv[vcodec^=avc1][height<=720]/bv[vcodec^=avc1]"
FMT_PORTRAIT = "bv[vcodec^=avc1][width<=720]/bv[vcodec^=avc1]"


def main():
    try:
        import yt_dlp
    except ImportError:
        print("Paket yt-dlp belum terpasang. Jalankan: pip install yt-dlp")
        return 1
    os.makedirs(config.ADS_DIR, exist_ok=True)
    todo = []
    for ad in config.load_catalog()["ads"]:
        media = ad.get("media", {})
        if media.get("yt"):
            todo.append((f"{ad['id']}-wide", media["yt"], FMT_LANDSCAPE))
        if media.get("p", {}).get("yt"):
            todo.append((f"{ad['id']}-portrait", media["p"]["yt"], FMT_PORTRAIT))
    gagal = []
    for name, vid, fmt in todo:
        path = os.path.join(config.ADS_DIR, name + ".mp4")
        if os.path.exists(path) and os.path.getsize(path) > 0:
            print("sudah ada :", name)
            continue
        opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "format": fmt,
                "max_filesize": 80 * 1024 * 1024, "outtmpl": os.path.join(config.ADS_DIR, name + ".%(ext)s")}
        print("mengunduh :", name, f"(https://www.youtube.com/watch?v={vid})", flush=True)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([f"https://www.youtube.com/watch?v={vid}"])
        except Exception as e:  # satu iklan gagal tidak menghentikan yang lain
            print("  GAGAL:", e)
            gagal.append(name)
    print(f"Selesai. {len(todo) - len(gagal)} dari {len(todo)} berkas tersedia." + (f" Gagal: {', '.join(gagal)}" if gagal else ""))
    return 1 if gagal else 0


if __name__ == "__main__":
    sys.exit(main())
