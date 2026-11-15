#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail
APP_DIR="${LAMHAH_APP_DIR:-$HOME/lamhah-academy-v12}"
cd "$APP_DIR"
ENV_FILE="$HOME/.config/lamhah/bot.env"
if [ -f "$ENV_FILE" ]; then set -a; source "$ENV_FILE"; set +a; fi
DB_PATH="$APP_DIR/data/lamhah_v12.db"
[ -s "$DB_PATH" ] || { echo "ERROR: V12 database is missing or empty: $DB_PATH" >&2; exit 20; }
export LAMHAH_APP_DIR="$APP_DIR" LAMHAH_DB="$DB_PATH" LAMHAH_REQUIRE_PERSISTENT_DB=0
export LAMHAH_BACKUP_DIR="$APP_DIR/backups" LAMHAH_LOG="$APP_DIR/logs/lamhah.log"
export LAMHAH_CERT_DIR="$APP_DIR/certs" LAMHAH_PERSIST="$APP_DIR/lamhah_persistence.pickle"
mkdir -p "$LAMHAH_BACKUP_DIR" "$APP_DIR/logs" "$LAMHAH_CERT_DIR"
python - "$DB_PATH" <<'PYCHK'
import sqlite3,sys
c=sqlite3.connect(f"file:{sys.argv[1]}?mode=ro",uri=True)
try:
 r=c.execute('PRAGMA integrity_check').fetchone()[0]
 t={x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
 req={'students','courses','enrollments','lessons','certificates','academy_settings','schema_migrations'}
 if r!='ok' or req-t: raise SystemExit(f"V12 DB preflight failed: {r}; missing={sorted(req-t)}")
finally:c.close()
PYCHK
exec python "$APP_DIR/lamhah_academy.py"
