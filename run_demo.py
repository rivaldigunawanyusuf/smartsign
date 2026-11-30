"""Peluncur demo: menjalankan setiap perangkat sebagai PROSES TERPISAH di laptop ini.

  broker MQTT, agregator, kamera A, layar standee, layar lebar  (5 proses; --two-cams menambah kamera B)

Tiap perangkat juga bisa dijalankan sendiri-sendiri di terminal berbeda atau di komputer berbeda, mis.:
  python -m smartsign.camera_node --id cam-a --source lorong-mal-dewasa-muda --port 8811
Tekan Ctrl+C untuk menghentikan semuanya.
"""
import argparse
import os
import signal
import socket
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.abspath(__file__))


def wait_port(port, timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            socket.create_connection(("127.0.0.1", port), 0.3).close()
            return True
        except OSError:
            time.sleep(0.2)
    return False


def pump(name, proc):
    for line in iter(proc.stdout.readline, b""):
        print(f"{name:<11}| {line.decode(errors='replace').rstrip()}", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cam-a", default="mall-kosong", help="sumber kamera A: nama klip, berkas, URL, atau nomor webcam")
    p.add_argument("--cam-b", default="kosong", help="sumber kamera B (kosong = tanpa orang)")
    p.add_argument("--two-cams", action="store_true", help="aktifkan kamera B juga (default: satu CCTV)")
    a = p.parse_args()
    py = sys.executable
    procs = []

    def start(name, *args):
        pr = subprocess.Popen([py, "-u", "-m", *args], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        procs.append((name, pr))
        threading.Thread(target=pump, args=(name, pr), daemon=True).start()
        return pr

    def stop_all(*_):
        print("\nMenghentikan semua perangkat...", flush=True)
        for _, pr in reversed(procs):
            pr.send_signal(signal.SIGINT)
        t0 = time.time()
        for _, pr in procs:
            try:
                pr.wait(max(0.1, 5 - (time.time() - t0)))
            except subprocess.TimeoutExpired:
                pr.kill()
        sys.exit(0)

    signal.signal(signal.SIGINT, stop_all)
    signal.signal(signal.SIGTERM, stop_all)

    start("broker", "smartsign.broker")
    if not wait_port(1883):
        print("Broker MQTT gagal start.")
        stop_all()
    start("aggregator", "smartsign.aggregator", "--cams", "cam-a=8811,cam-b=8812" if a.two_cams else "cam-a=8811")
    start("standee", "smartsign.screen_node", "--id", "standee", "--format", "portrait", "--port", "8821")
    start("wide", "smartsign.screen_node", "--id", "wide", "--format", "landscape", "--port", "8822")
    start("cam-a", "smartsign.camera_node", "--id", "cam-a", "--source", a.cam_a, "--port", "8811")
    if a.two_cams:
        start("cam-b", "smartsign.camera_node", "--id", "cam-b", "--source", a.cam_b, "--port", "8812")
    time.sleep(2)
    print("\nSemua perangkat berjalan.\n  Halaman pemantau : http://127.0.0.1:8800/\n  Layar standee    : http://127.0.0.1:8821/\n  Layar lebar      : http://127.0.0.1:8822/\n", flush=True)
    gone = set()
    while True:
        for name, pr in procs:
            if pr.poll() is not None and name not in gone:
                gone.add(name)
                print(f"{name} berhenti (kode {pr.returncode}).", flush=True)
                if name in ("broker", "aggregator"):  # perangkat lain boleh mati satu-satu; sistem tetap jalan
                    stop_all()
        time.sleep(1)


if __name__ == "__main__":
    main()
