#!/usr/bin/env bash
# Membuat berkas deploy jadi dari template: deploy/out/{nginx-smartsign.conf,smartsign.service,smartsign.env}
# Pemakaian: bash deploy/render.sh /var/www/smartsign smartsign.contoh.com 47300
set -euo pipefail
APP_DIR=${1:?APP_DIR}; DOMAIN=${2:?DOMAIN}; BASE=${3:?PORT_BASE}
[[ "$BASE" =~ ^[0-9]+$ ]] && (( BASE >= 1024 && BASE + 22 <= 65535 )) || { echo "PORT_BASE harus angka 1024 sampai 65513" >&2; exit 1; }
[[ "$DOMAIN" =~ ^[A-Za-z0-9.-]+$ ]] || { echo "DOMAIN tidak valid" >&2; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd); OUT="$HERE/out"; mkdir -p "$OUT"
for f in nginx-smartsign.conf smartsign.service smartsign.env; do
  sed -e "s#__APP_DIR__#$APP_DIR#g" -e "s#__DOMAIN__#$DOMAIN#g" -e "s#__PORT_BASE__#$BASE#g" \
      -e "s#__P_AGG__#$BASE#g" -e "s#__P_CAMA__#$((BASE + 11))#g" -e "s#__P_CAMB__#$((BASE + 12))#g" \
      -e "s#__P_STANDEE__#$((BASE + 21))#g" -e "s#__P_WIDE__#$((BASE + 22))#g" "$HERE/$f" > "$OUT/$f"
done
echo "Berkas jadi di $OUT. Port: MQTT $((BASE + 1)), pemantau $BASE, kamera $((BASE + 11))/$((BASE + 12)), layar $((BASE + 21))/$((BASE + 22))"
