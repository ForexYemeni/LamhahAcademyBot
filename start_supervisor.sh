#!/data/data/com.termux/files/usr/bin/bash
set -u
# Production supervisor: no development-only environment gate.
APP_DIR="${LAMHAH_APP_DIR:-$HOME/lamhah-academy-v12}"
LOCK_DIR="$APP_DIR/.supervisor.lock"
LOG="$APP_DIR/logs/supervisor.log"
mkdir -p "$APP_DIR/logs"

if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  oldpid=""
  [ -f "$LOCK_DIR/pid" ] && oldpid="$(cat "$LOCK_DIR/pid" 2>/dev/null || true)"
  if [ -n "$oldpid" ] && kill -0 "$oldpid" 2>/dev/null; then
    echo "LAMHAH V12 is already supervised (PID $oldpid)." >&2
    exit 1
  fi
  rm -rf "$LOCK_DIR"
  if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    echo "Could not acquire supervisor lock." >&2
    exit 1
  fi
fi
printf '%s\n' "$$" > "$LOCK_DIR/pid"
child=""

cleanup() {
  if [ -n "$child" ] && kill -0 "$child" 2>/dev/null; then
    kill -TERM "$child" 2>/dev/null || true
    wait "$child" 2>/dev/null || true
  fi
  if [ -f "$LOCK_DIR/pid" ] && [ "$(cat "$LOCK_DIR/pid" 2>/dev/null || true)" = "$$" ]; then
    rm -rf "$LOCK_DIR"
  fi
}

stop_now() {
  if [ -n "$child" ] && kill -0 "$child" 2>/dev/null; then
    kill -TERM "$child" 2>/dev/null || true
    wait "$child" 2>/dev/null || true
    child=""
  fi
  exit 0
}
trap cleanup EXIT
trap stop_now INT TERM

echo "Supervisor started $(date) PID=$$" >> "$LOG"
while true; do
  echo "Starting V12 $(date)" >> "$LOG"
  bash "$APP_DIR/run_v12.sh" >> "$LOG" 2>&1 &
  child=$!
  wait "$child"
  rc=$?
  child=""
  echo "V12 stopped (exit=$rc) at $(date); retry in 10s" >> "$LOG"
  sleep 10 &
  child=$!
  wait "$child" || true
  child=""
done
