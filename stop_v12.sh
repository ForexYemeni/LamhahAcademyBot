#!/data/data/com.termux/files/usr/bin/bash
APP_DIR="${LAMHAH_APP_DIR:-$HOME/lamhah-academy-v12}"
LOCK_DIR="$APP_DIR/.supervisor.lock"
if [ -f "$LOCK_DIR/pid" ]; then
  pid="$(cat "$LOCK_DIR/pid" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    kill -TERM "$pid"
    echo "Stop signal sent to supervisor PID $pid"
  else
    rm -rf "$LOCK_DIR"
    echo "Stale lock removed"
  fi
else
  echo "V12 supervisor is not running"
fi
