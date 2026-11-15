#!/usr/bin/env bash
# =====================================================================
# update.sh — الكود 2 من الترمكس: تطبيق التحديث المختار ورفعه إلى GitHub
#
# الاستخدام (يعمل من أي مجلد):
#   bash ~/lamhah/update.sh
#
# التدفق الكامل بكودين:
#   الكود 1: bash ~/lamhah/select.sh   ← قائمة تختار منها الحزمة برقم
#   الكود 2: bash ~/lamhah/update.sh   ← يطبق الحزمة المختارة ويرفعها
#
# ماذا يفعل:
#   1) يقرأ الحزمة التي اخترتها من القائمة (أو أحدث حزمة إن لم تختر)
#   2) يفكها فوق ملفات المستودع (مع تجاهل .git والبيانات المحلية)
#   3) يرفعها إلى GitHub عبر commit + push
#   4) بعدها: اضغط زر Restart في لوحة Bot-Hosting فتُسحب النسخة تلقائياً
#
# ملاحظة أمان: البيانات الحساسة (.env و*.db وbackups/) مستبعدة عبر
# .gitignore — لن تصل إلى GitHub أبداً، وأسرار التشغيل تبقى في لوحة
# Bot-Hosting فقط (BOT_TOKEN وDATABASE_URL وADMIN_ID).
# هذا السكربت يعمل على الهاتف (الترمكس) فقط؛ على الاستضافة يكون خاملاً.
# =====================================================================
set -Eeuo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_DIR"

# --- فحوص أولية ---
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || {
  echo "خطأ: شغّل السكربت داخل مجلد المستودع المستنسخ (git clone)."; exit 1; }
BRANCH="$(git rev-parse --abbrev-ref HEAD)"
command -v unzip >/dev/null || { echo "ثبّت المتطلبات أولاً: pkg install git unzip rsync -y"; exit 1; }

# --- إيجاد الحزمة: المسار الممرر ← الاختيار المحفوظ ← أحدث حزمة ---
SELECTED_FILE="$REPO_DIR/.lamhah_selected"
ZIP="${1:-}"
SOURCE="ممرر يدوياً"
if [ -z "$ZIP" ] && [ -f "$SELECTED_FILE" ]; then
  ZIP="$(head -1 "$SELECTED_FILE")"
  SOURCE="اختيارك من القائمة"
fi
if [ -z "$ZIP" ]; then
  ZIP="$(ls -t /sdcard/Download/LAMHAH_ACADEMY_*.zip \
              /storage/emulated/0/Download/LAMHAH_ACADEMY_*.zip 2>/dev/null | head -1 || true)"
  SOURCE="أحدث حزمة في Download"
fi
if [ -z "$ZIP" ] || [ ! -f "$ZIP" ]; then
  echo "لا توجد حزمة محددة. اختر أولاً من القائمة:"
  echo "  bash ~/lamhah/select.sh"
  exit 1
fi
echo "الحزمة ($SOURCE): $(basename "$ZIP")"

# --- التفكيك والمزامنة فوق المستودع ---
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
unzip -o -q "$ZIP" -d "$TMP"
SRC="$(find "$TMP" -mindepth 1 -maxdepth 1 -type d -name 'LAMHAH_*' | head -1)"
[ -n "$SRC" ] || SRC="$TMP"
if command -v rsync >/dev/null 2>&1; then
  rsync -a --delete --exclude '.git' --exclude 'data/' --exclude 'logs/' \
        --exclude 'backups/' --exclude 'certs/' --exclude '__pycache__/' \
        "$SRC"/ "$REPO_DIR"/
else
  cp -a "$SRC"/. "$REPO_DIR"/   # .gitignore يصفّي ملفات التشغيل تلقائياً
fi
echo "تمت مزامنة الملفات فوق المستودع."

# --- الرفع إلى GitHub ---
git add -A
if git diff --cached --quiet; then
  echo "لا تغييرات جديدة عن آخر نسخة مرفوعة — لا حاجة للدفع."
  exit 0
fi
git commit -m "تحديث: $(basename "$ZIP") — $(date +%Y-%m-%d_%H:%M)"
git push origin "$BRANCH"
rm -f "$SELECTED_FILE"   # التحديث طُبّق — الاختيار القادم يكون من قائمة جديدة
echo "=============================================="
echo "تم الدفع إلى GitHub فرع $BRANCH ✓"
echo "الخطوة الأخيرة: اضغط زر Restart في لوحة Bot-Hosting"
echo "وستُسحب النسخة الجديدة تلقائياً (auto-pull on restart)."
echo "=============================================="
