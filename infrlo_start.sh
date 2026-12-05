#!/usr/bin/env bash
# =====================================================================
# نقطة دخول Infrlo لأكاديمية لمحة — وضع Supabase PostgreSQL (V13.5+)
# المتطلبات في متغيرات بيئة Infrlo:
#   BOT_TOKEN      رمز البوت (سري)
#   DATABASE_URL   رابط Supabase Session Pooler (سري — لا يوضع في الكود)
#   ADMIN_ID       6195038575 (هوية المدير)
# لا يعتمد هذا الإقلاع على أي ملف SQLite.
# =====================================================================
set -Eeuo pipefail
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

: "${BOT_TOKEN:?Set BOT_TOKEN in Infrlo environment variables}"
: "${DATABASE_URL:?Set DATABASE_URL to the Supabase Session Pooler URI (secret; never commit it)}"
export ADMIN_ID="${ADMIN_ID:-6195038575}"

# مسارات التشغيل — V15.0.0: دائمة داخل مجلد التطبيق بدل /tmp العابر.
# كانت النسخ الاحتياطية والشهادات وحالات الجلسات تُمحى مع كل إعادة تشغيل
# الحاوية (كانت /tmp تفريغها يعني فقدان سلسلة النسخ المحلية بالكامل).
# لا قاعدة بيانات هنا: البيانات كلها في Supabase PostgreSQL — وهذا المجلد
# يحفظ فقط سلسلة أمان النسخ + شهادات PDF + حالة الجلسات.
export LAMHAH_DATA_DIR="${LAMHAH_DATA_DIR:-$APP_DIR/data/lamhah-runtime}"
export LAMHAH_BACKUP_DIR="${LAMHAH_BACKUP_DIR:-$LAMHAH_DATA_DIR/backups}"
export LAMHAH_CERT_DIR="${LAMHAH_CERT_DIR:-$LAMHAH_DATA_DIR/certs}"
export LAMHAH_PERSIST="${LAMHAH_PERSIST:-$LAMHAH_DATA_DIR/lamhah_persistence.pickle}"
export LAMHAH_LOG="${LAMHAH_LOG:-$LAMHAH_DATA_DIR/logs/lamhah.log}"
mkdir -p "$LAMHAH_BACKUP_DIR" "$LAMHAH_CERT_DIR" "$(dirname "$LAMHAH_LOG")"

python - <<'PY'
import os
from urllib.parse import urlparse

u = urlparse(os.environ["DATABASE_URL"])
if u.scheme not in ("postgres", "postgresql") or not u.hostname or not u.username or not u.password:
    raise SystemExit("DATABASE_URL ليس رابط PostgreSQL صحيحاً.")
print("تنسيق DATABASE_URL: سليم (بيانات الاعتماد مخفية)")
try:
    import psycopg
    from psycopg_pool import ConnectionPool  # noqa: F401
except Exception as e:
    raise SystemExit("تبعيات psycopg غير مثبتة: " + str(e))
print("psycopg 3 + psycopg_pool: متوفران")
PY

# فحص الاتصال والجداول وحساب الإدارة قبل أي تشغيل (إيقاف آمن عند الفشل).
python scripts/pg_check.py

if [ "${LAMHAH_STARTUP_CHECK_ONLY:-0}" = "1" ]; then
  echo "STARTUP CHECK OK: PostgreSQL ready, admin verified."
  exit 0
fi

exec python "$APP_DIR/main.py"
