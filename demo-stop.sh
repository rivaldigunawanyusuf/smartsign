#!/usr/bin/env bash
# Mematikan simulasi yang dinyalakan demo-start.sh. Hanya proses yang tercatat di .run/ yang dihentikan.
set -uo pipefail
cd "$(dirname "$0")"
RUN="$(pwd)/.run"

stop() {
  local name=$1 match=$2 f="$RUN/$1.pid" pid
  [ -f "$f" ] || { echo "$name: tidak berjalan"; return; }
  pid=$(cat "$f")
  if kill -0 "$pid" 2>/dev/null && ps -p "$pid" -o command= | grep -q "$match"; then
    kill -TERM "$pid" 2>/dev/null
    for _ in $(seq 1 10); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
    if kill -0 "$pid" 2>/dev/null; then
      pkill -KILL -P "$pid" 2>/dev/null; kill -KILL "$pid" 2>/dev/null
    fi
    echo "$name: dimatikan"
  else
    echo "$name: sudah tidak berjalan"
  fi
  rm -f "$f"
}

stop demo run_demo.py
stop deck http.server

left=""
for p in 4173 1883 8800 8811 8821 8822; do
  if lsof -nP -iTCP:"$p" -sTCP:LISTEN >/dev/null 2>&1; then left="$left $p"; fi
done
if [ -n "$left" ]; then
  echo "Masih ada yang memakai port:$left (cek: lsof -nP -iTCP:<port> -sTCP:LISTEN)"
else
  echo "Semua port demo sudah kosong."
fi
