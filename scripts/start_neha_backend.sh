#!/data/data/com.termux/files/usr/bin/bash
set -u

PROJECT="$HOME/My--ai--assistant-"
LOG="$PROJECT/logs/backend.log"
PIDFILE="$PROJECT/logs/backend.pid"
PORT=8765

cd "$PROJECT" || exit 1
mkdir -p "$PROJECT/logs"

# Refuse to create a duplicate server if anything already listens on the API port.
python - "$PORT" <<'PY'
import socket, sys
s = socket.socket()
try:
    s.settimeout(1)
    s.connect(("127.0.0.1", int(sys.argv[1])))
except OSError:
    pass
else:
    print("PORT_IN_USE")
    sys.exit(10)
finally:
    s.close()
PY
PORT_CHECK=$?
if [ "$PORT_CHECK" -eq 10 ]; then
  echo "Port 8765 is already occupied. Refusing duplicate startup."
  exit 0
elif [ "$PORT_CHECK" -ne 0 ]; then
  echo "Could not check whether port 8765 is available."
  exit 1
fi

export PYTHONPATH="$PROJECT/src${PYTHONPATH:+:$PYTHONPATH}"

nohup "$PREFIX/bin/python" "$PROJECT/src/app_api.py" \
  >> "$LOG" 2>&1 </dev/null &

PID=$!
echo "$PID" > "$PIDFILE"
echo "Backend process started: $PID"

for i in $(seq 1 30); do
  if python - <<'PY'
import json, urllib.request
try:
    with urllib.request.urlopen("http://127.0.0.1:8765/health", timeout=2) as r:
        data = json.load(r)
        if data.get("ready") is True:
            print("NEHA_BACKEND_READY")
            raise SystemExit(0)
except Exception:
    pass
raise SystemExit(1)
PY
  then
    exit 0
  fi

  if ! kill -0 "$PID" 2>/dev/null; then
    echo "Backend process exited. Check $LOG"
    exit 1
  fi
  sleep 1
done

echo "Backend did not become ready within 30 seconds."
echo "Check logs: $LOG"
exit 1
