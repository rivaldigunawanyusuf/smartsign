"""Pembungkus paho-mqtt: koneksi otomatis, Last Will (status offline), dan pesan JSON."""
import json
import threading
import time

import paho.mqtt.client as mqtt

from . import config


class Bus:
    """Satu koneksi MQTT milik satu perangkat. Saat perangkat mati, broker menerbitkan status "offline" (Last Will)."""

    def __init__(self, client_id, status_topic, host=config.MQTT_HOST, port=config.MQTT_PORT, info=None):
        self.client_id = client_id
        self.status_topic = status_topic
        self.info = info or {}
        self.host, self.port = host, port
        self._subs = {}
        self._handlers = []
        self.raw_hook = None   # dipanggil untuk SETIAP pesan yang diterima (dipakai agregator untuk visualisasi lalu lintas MQTT)
        self.connected = threading.Event()
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=True)
        self.c.will_set(status_topic, json.dumps({"state": "offline", "id": client_id, "ts": int(time.time() * 1000)}), qos=1, retain=True)
        self.c.on_connect = self._on_connect
        self.c.on_message = self._on_message
        self.c.on_disconnect = lambda *a, **k: self.connected.clear()
        self.c.reconnect_delay_set(min_delay=1, max_delay=5)

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        if getattr(reason_code, "is_failure", False):
            return
        self.connected.set()
        client.publish(self.status_topic, json.dumps({"state": "online", "id": self.client_id, "ts": int(time.time() * 1000), **self.info}), qos=1, retain=True)
        for topic, qos in self._subs.items():
            client.subscribe(topic, qos)

    def _on_message(self, client, userdata, msg):
        if self.raw_hook:
            try:
                self.raw_hook(msg)
            except Exception:
                pass
        for pattern, cb in list(self._handlers):
            if mqtt.topic_matches_sub(pattern, msg.topic):
                try:
                    cb(msg.topic, json.loads(msg.payload.decode("utf8")))
                except Exception as e:  # satu pesan rusak tidak boleh mematikan perangkat
                    print(f"[{self.client_id}] pesan {msg.topic} gagal diproses: {e}", flush=True)

    def subscribe(self, topic, callback, qos=1):
        self._handlers.append((topic, callback))
        self._subs[topic] = qos
        if self.connected.is_set():
            self.c.subscribe(topic, qos)

    def publish(self, topic, obj, qos=1, retain=False):
        if not self.connected.is_set():
            return False
        self.c.publish(topic, json.dumps(obj, separators=(",", ":")), qos=qos, retain=retain)
        return True

    def start(self, wait=8.0):
        self.c.connect_async(self.host, self.port, keepalive=10)
        self.c.loop_start()
        if not self.connected.wait(wait):
            print(f"[{self.client_id}] broker MQTT di {self.host}:{self.port} belum terjangkau, mencoba terus...", flush=True)

    def stop(self):
        try:
            self.c.publish(self.status_topic, json.dumps({"state": "offline", "id": self.client_id, "ts": int(time.time() * 1000)}), qos=1, retain=True).wait_for_publish(2)
        except Exception:
            pass
        self.c.loop_stop()
        self.c.disconnect()
