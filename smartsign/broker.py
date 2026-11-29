"""Broker MQTT untuk demo (amqtt, Python murni, hanya localhost).

Untuk produksi pakai Mosquitto atau EMQX. Kontrak topik dan kode perangkat tidak berubah karena sama-sama MQTT standar.
Jalankan: python -m smartsign.broker
"""
import asyncio
import logging
import sys

from amqtt.broker import Broker

from . import config

CONFIG = {
    "listeners": {"default": {"type": "tcp", "bind": f"{config.MQTT_HOST}:{config.MQTT_PORT}"}},
    "sys_interval": 0,
    "auth": {"allow-anonymous": True, "plugins": ["auth_anonymous"]},
    "topic-check": {"enabled": False},
}


async def run():
    logging.getLogger("amqtt").setLevel(logging.WARNING)
    broker = Broker(CONFIG)
    await broker.start()
    print(f"[broker] MQTT siap di {config.MQTT_HOST}:{config.MQTT_PORT}", flush=True)
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await broker.shutdown()


def main():
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
