#!/usr/bin/env bash
# Infrlo production entrypoint. Requires an actual persistent volume mount.
set -Eeuo pipefail
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

: "${LAMHAH_DB:?Set LAMHAH_DB to an absolute path on Infrlo persistent storage (outside the source checkout).}"
case "$LAMHAH_DB" in
  /*) ;;
  *) echo "ERROR: LAMHAH_DB must be an absolute path." >&2; exit 20 ;;
esac
DB_PATH="$(python - "$LAMHAH_DB" <<'PY'
import os,sys
print(os.path.abspath(os.path.expanduser(sys.argv[1])))
PY
)"
APP_REAL="$(realpath "$APP_DIR")"
DB_PARENT="$(dirname "$DB_PATH")"
mkdir -p "$DB_PARENT"
DB_REAL="$(realpath -m "$DB_PATH")"
case "$DB_REAL" in
  "$APP_REAL"|"$APP_REAL"/*)
    echo "ERROR: database path is inside the deployment source directory." >&2
    echo "Use a mounted persistent path outside $APP_REAL." >&2
    exit 21 ;;
esac

# If an older database is still present in the previous app layout, migrate it
# once with SQLite's online backup API. Never overwrite an existing target.
if [ ! -s "$DB_PATH" ]; then
  FOUND=""
  for candidate in "$APP_DIR/lamhah.db" "$APP_DIR/lamhah_v12.db" "$APP_DIR/data/lamhah_v12.db" "$APP_DIR/data/lamhah.db"; do
    if [ -s "$candidate" ] && [ "$(realpath "$candidate")" != "$DB_REAL" ]; then FOUND="$candidate"; break; fi
  done
  if [ -n "$FOUND" ]; then
    echo "Found legacy SQLite database: $FOUND"
    python - "$FOUND" "$DB_PATH" <<'PY'
import sqlite3,sys,os
src,dst=sys.argv[1:]
os.makedirs(os.path.dirname(dst),exist_ok=True)
a=sqlite3.connect(src,timeout=60)
b=sqlite3.connect(dst,timeout=60)
try:
    a.backup(b)
    integrity=b.execute('PRAGMA integrity_check').fetchone()[0]
    tables={r[0] for r in b.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    required={'students','courses','enrollments','certificates','academy_settings'}
    missing=required-tables
    if integrity!='ok' or missing:
        raise SystemExit(f'Legacy DB rejected: integrity={integrity}; missing={sorted(missing)}')
finally:
    b.close(); a.close()
print('Legacy database copied and verified; original preserved.')
PY
  elif [ "${LAMHAH_ALLOW_EMPTY_DB:-0}" = "1" ]; then
    echo "WARNING: first-time empty database creation explicitly allowed."
  else
    echo "ERROR: persistent database not found. Refusing to create an empty academy database." >&2
    echo "If this is a first installation only, set LAMHAH_ALLOW_EMPTY_DB=1 for the first boot." >&2
    exit 22
  fi
fi

if [ -s "$DB_PATH" ]; then
  python - "$DB_PATH" <<'PY'
import sqlite3,sys
p=sys.argv[1]
c=sqlite3.connect(f'file:{p}?mode=ro',uri=True,timeout=30)
try:
    integrity=c.execute('PRAGMA integrity_check').fetchone()[0]
    tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    required={'students','courses','enrollments','certificates','academy_settings'}
    missing=required-tables
    if integrity!='ok' or missing: raise SystemExit(f'Database preflight failed: {integrity}; missing={sorted(missing)}')
finally: c.close()
print('Persistent SQLite database: integrity OK.')
PY
fi

export LAMHAH_DB="$DB_PATH"
export LAMHAH_DATA_DIR="${LAMHAH_DATA_DIR:-$DB_PARENT}"
export LAMHAH_BACKUP_DIR="${LAMHAH_BACKUP_DIR:-$LAMHAH_DATA_DIR/backups}"
export LAMHAH_CERT_DIR="${LAMHAH_CERT_DIR:-$LAMHAH_DATA_DIR/certs}"
export LAMHAH_PERSIST="${LAMHAH_PERSIST:-$LAMHAH_DATA_DIR/lamhah_persistence.pickle}"
export LAMHAH_LOG="${LAMHAH_LOG:-$LAMHAH_DATA_DIR/logs/lamhah.log}"
export LAMHAH_REQUIRE_PERSISTENT_DB=1
mkdir -p "$LAMHAH_BACKUP_DIR" "$LAMHAH_CERT_DIR" "$(dirname "$LAMHAH_LOG")"

if [ "${LAMHAH_STARTUP_CHECK_ONLY:-0}" = "1" ]; then
  echo "STARTUP CHECK OK: persistent data paths configured."
  exit 0
fi
exec python "$APP_DIR/lamhah_academy.py"
