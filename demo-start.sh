#!/usr/bin/env bash
# Menyalakan simulasi SmartSign di laptop: deck presentasi dan demo (broker, agregator, kamera, 2 layar).
# Pakai: ./demo-start.sh                -> reel 6 adegan, mode LAN, kontrak Garuda 90 dtk/jam
#        ./demo-start.sh --cam-a 0      -> argumen lain diteruskan ke run_demo.py (contoh: webcam)
#        NO_OPEN=1 ./demo-start.sh      -> jangan buka browser otomatis
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
RUN="$ROOT/.run"
PY="$ROOT/.venv/bin/python"
DECK_PORT=4173
mkdir -p "$RUN"

alive() { [ -f "$RUN/$1.pid" ] && kill -0 "$(cat "$RUN/$1.pid")" 2>/dev/null; }

if alive demo || alive deck; then
  echo "Simulasi sudah berjalan. Matikan dulu dengan ./demo-stop.sh"
  exit 1
fi
[ -x "$PY" ] || { echo "Tidak ada .venv. Jalankan: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
[ -f samples/demo-reel.mp4 ] || echo "Peringatan: samples/demo-reel.mp4 tidak ada. Jalankan: .venv/bin/python -m smartsign.fetch_samples"
[ -d ads ] && [ -n "$(ls -A ads 2>/dev/null)" ] || echo "Peringatan: folder ads/ kosong, layar akan menampilkan kartu merek."

busy=""
for p in $DECK_PORT 1883 8800 8811 8821 8822; do
  if lsof -nP -iTCP:"$p" -sTCP:LISTEN >/dev/null 2>&1; then busy="$busy $p"; fi
done
if [ -n "$busy" ]; then
  echo "Port sudah dipakai program lain:$busy"
  echo "Cek dengan: lsof -nP -iTCP:<port> -sTCP:LISTEN"
  exit 1
fi

if [ $# -eq 0 ]; then
  set -- --cam-a demo-reel --lan --contracts garuda=90
fi

nohup python3 -m http.server "$DECK_PORT" -d presentation/public >"$RUN/deck.log" 2>&1 &
echo $! >"$RUN/deck.pid"
nohup "$PY" run_demo.py "$@" >"$RUN/demo.log" 2>&1 &
echo $! >"$RUN/demo.pid"

printf "Menyalakan"
for _ in $(seq 1 60); do
  if grep -q "Semua perangkat berjalan" "$RUN/demo.log" && curl -fs -o /dev/null "http://127.0.0.1:8800/compact"; then ready=1; sleep 1; break; fi
  if ! alive demo; then break; fi
  printf "."; sleep 1
done
echo
if [ "${ready:-0}" != 1 ]; then
  echo "Demo gagal menyala. 30 baris terakhir log ($RUN/demo.log):"
  tail -30 "$RUN/demo.log"
  "$ROOT/demo-stop.sh" >/dev/null 2>&1 || true
  exit 1
fi

echo "Simulasi berjalan (argumen: $*)"
echo "  Deck presentasi : http://127.0.0.1:$DECK_PORT/"
echo "  Dashboard demo  : http://127.0.0.1:8800/compact"
echo "  Dashboard penuh : http://127.0.0.1:8800/"
echo "  Layar standee   : http://127.0.0.1:8821/"
echo "  Layar lebar     : http://127.0.0.1:8822/"
echo "  Kamera A        : http://127.0.0.1:8811/"
grep -E "http://[0-9.]+:88" "$RUN/demo.log" | grep -v 127.0.0.1 | sed -E 's/^ +/  LAN: /' || true
echo "Log: $RUN/demo.log   Matikan: ./demo-stop.sh"

if [ -z "${NO_OPEN:-}" ] && command -v open >/dev/null; then
  open "http://127.0.0.1:$DECK_PORT/" "http://127.0.0.1:8800/compact"
fi
