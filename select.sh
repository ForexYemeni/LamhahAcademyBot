#!/usr/bin/env bash
# =====================================================================
# select.sh — الكود 1 من الترمكس: قائمة لاختيار حزمة التحديث برقم
#
# الاستخدام (يعمل من أي مجلد):
#   bash ~/lamhah/select.sh
#
# ماذا يفعل:
#   1) يعرض كل حزم LAMHAH_ACADEMY_*.zip الموجودة في مجلد Download
#      مرقّمة مع الحجم والتاريخ
#   2) تُدخل رقم الحزمة المطلوبة
#   3) يحفظ اختيارك، ثم تنفّذ الكود 2: bash ~/lamhah/update.sh
# =====================================================================
set -Eeuo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SELECTED_FILE="$REPO_DIR/.lamhah_selected"
SCAN_DIRS=(
  "${1:-}"
  "/sdcard/Download"
  "/storage/emulated/0/Download"
)

# --- جمع الحزم من كل مجلدات الفحص (دون تكرار) ---
declare -A ZIPS_SEEN=()
LIST=()
for d in "${SCAN_DIRS[@]}"; do
  [ -n "$d" ] && [ -d "$d" ] || continue
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    real="$(realpath "$f" 2>/dev/null)" || real="$f"
    [ -n "${ZIPS_SEEN[$real]:-}" ] && continue
    ZIPS_SEEN[$real]=1
    LIST+=("$real")
  done < <(ls -t "$d"/LAMHAH_ACADEMY_*.zip 2>/dev/null || true)
done

if [ "${#LIST[@]}" -eq 0 ]; then
  echo "لا توجد حزم LAMHAH_ACADEMY_*.zip في Download."
  echo "ضع الحزمة في مجلد Download ثم أعد المحاولة، أو مرر مساراً:"
  echo "  bash ~/lamhah/select.sh /path/to/zip"
  exit 1
fi

# --- عرض القائمة ---
echo "=============================================="
echo "  أكاديمية لمحة — اختر حزمة التحديث"
echo "=============================================="
i=1
for f in "${LIST[@]}"; do
  size="$(du -h "$f" 2>/dev/null | cut -f1)"
  date="$(stat -c '%y' "$f" 2>/dev/null | cut -d' ' -f1 || true)"
  printf "  [%d] %s  (%s — %s)\n" "$i" "$(basename "$f")" "${size:-?}" "${date:-?}"
  i=$((i + 1))
done
echo "----------------------------------------------"

# --- قراءة الاختيار ---
read -rp "أدخل رقم الحزمة [1-${#LIST[@]}]: " CHOICE
case "$CHOICE" in
  ''|*[!0-9]*) echo "إدخال غير صحيح: يجب أن يكون رقماً."; exit 1 ;;
esac
if [ "$CHOICE" -lt 1 ] || [ "$CHOICE" -gt "${#LIST[@]}" ]; then
  echo "الرقم خارج النطاق [1-${#LIST[@]}]."
  exit 1
fi
PICKED="${LIST[$((CHOICE - 1))]}"
printf '%s\n' "$PICKED" > "$SELECTED_FILE"
echo "=============================================="
echo "✓ تم اختيار: $(basename "$PICKED")"
echo "الآن نفّذ الكود 2 لتطبيق التحديث ورفعه:"
echo "  bash ~/lamhah/update.sh"
echo "=============================================="
