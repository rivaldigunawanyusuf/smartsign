"""Node layar: satu proses = satu layar iklan (standee atau layar besar).

Berlangganan perintah dari agregator lewat MQTT (retained, jadi layar yang baru menyala langsung tahu isi terakhirnya),
lalu menyajikan halaman pemutar yang HANYA menampilkan perintah itu. Halaman dibuka di browser mode penuh pada layar tsb.

Contoh: python -m smartsign.screen_node --id standee --format portrait --port 8821
"""
import argparse
import os
import time

from . import config
from .mqtt_util import Bus
from .webserver import App, Hub


def main():
    p = argparse.ArgumentParser(description="Node layar SmartSign")
    p.add_argument("--id", required=True, help="ID layar, mis. standee")
    p.add_argument("--format", choices=["portrait", "landscape"], required=True)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--bind", default="127.0.0.1", help="0.0.0.0 agar halaman layar bisa dibuka dari HP/tablet/TV di jaringan yang sama")
    p.add_argument("--mqtt-host", default=config.MQTT_HOST)
    p.add_argument("--mqtt-port", type=int, default=config.MQTT_PORT)
    a = p.parse_args()

    hub = Hub()
    state = {"id": a.id, "format": a.format, "command": None, "connected": False, "received": 0, "last": None}

    def on_cmd(topic, msg):
        state["command"] = msg
        state["received"] += 1
        state["last"] = int(time.time() * 1000)
        hub.publish({"id": a.id, "format": a.format, "command": msg, "latency_ms": max(0, state["last"] - msg.get("ts", state["last"]))})
        who = msg["ad"]["name"] if msg.get("ad") else ("layar mati (Eco mode)" if msg.get("mode") == "off" else "konten umum")
        print(f"[{a.id}] perintah baru: {who}", flush=True)

    bus = Bus(a.id, config.T_SCREEN_STATUS.format(id=a.id), host=a.mqtt_host, port=a.mqtt_port, info={"format": a.format})
    bus.subscribe(config.T_SCREEN_CMD.format(id=a.id), on_cmd, qos=1)

    app = App()
    app.statics["/"] = os.path.join(config.WEB_DIR, "screen.html")
    app.dirs["/ads/"] = config.ADS_DIR
    app.hubs["/events"] = hub
    def playing(q):
        state["playing"] = q.get("ad")
        bus.publish(config.T_SCREEN_PLAYING.format(id=a.id), {"ad": q.get("ad"), "ts": int(time.time() * 1000)}, qos=1, retain=True)
        print(f"[{a.id}] sedang tayang: {q.get('ad')}", flush=True)
        return {"ok": True}

    app.calls["/playing"] = playing
    app.jsons["/state"] = lambda: {**state, "connected": bus.connected.is_set()}
    app.serve(a.port, host=a.bind)
    hub.publish({"id": a.id, "format": a.format, "command": None, "latency_ms": 0})
    bus.start()
    print(f"[{a.id}] layar {a.format} di http://127.0.0.1:{a.port}/", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        bus.stop()


if __name__ == "__main__":
    main()
