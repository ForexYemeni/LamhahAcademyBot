#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail

APP_DIR="${LAMHAH_APP_DIR:-$HOME/lamhah-academy-v12}"
ZIP_PATH="${LAMHAH_UPDATE_ZIP:-$HOME/LAMHAH_ACADEMY_FINAL.zip}"
STAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_ROOT="$HOME/lamhah-safe-backups"
BACKUP="$BACKUP_ROOT/lamhah_before_update_$STAMP.tar.gz"
TMP="$(mktemp -d)"
cleanup(){ rm -rf "$TMP"; }
trap cleanup EXIT

fail(){ echo "ERROR: $*" >&2; exit 1; }
command -v python >/dev/null || fail "Python غير مثبت."
command -v git >/dev/null || fail "Git غير مثبت."
command -v unzip >/dev/null || fail "unzip غير مثبت. نفّذ: pkg install unzip git python"
[ -d "$APP_DIR/.git" ] || fail "المجلد ليس مستودع Git: $APP_DIR"
[ -s "$ZIP_PATH" ] || fail "ملف التحديث غير موجود: $ZIP_PATH"

mkdir -p "$BACKUP_ROOT"
chmod 700 "$BACKUP_ROOT"
cd "$APP_DIR"

# لا نتابع إذا كانت ملفات بيانات حساسة مضافة مسبقاً إلى Git.
TRACKED_PRIVATE="$(git ls-files | grep -Ei '(^|/)(data|certs|backups|logs|secrets)(/|$)|(^|/)\.env($|\.)|\.((db)|(sqlite)|(sqlite3)|(pickle))($|-)' || true)"
[ -z "$TRACKED_PRIVATE" ] || {
  echo "ملفات خاصة متتبعة في Git؛ أوقفنا التحديث حتى لا تُرفع:" >&2
  echo "$TRACKED_PRIVATE" >&2
  fail "أزل الملفات الحساسة من التتبع بعد أخذ نسخة آمنة، ثم أعد المحاولة."
}

# نسخة احتياطية من المصدر والبيانات والشهادات؛ ملف الأسرار خارج المشروع لا يُلمس.
BACKUP_ITEMS=()
for item in lamhah_academy.py lamhah_v12_migrations.py requirements.txt run_v12.sh start_supervisor.sh stop_v12.sh fonts assets tests data certs backups logs lamhah_persistence.pickle; do
  [ ! -e "$item" ] || BACKUP_ITEMS+=("$item")
done
[ "${#BACKUP_ITEMS[@]}" -gt 0 ] || fail "لم نعثر على ملفات المشروع المراد نسخها احتياطياً."
tar -czf "$BACKUP" "${BACKUP_ITEMS[@]}"
chmod 600 "$BACKUP"
tar -tzf "$BACKUP" >/dev/null || fail "فشل التحقق من النسخة الاحتياطية."
echo "Backup OK: $BACKUP"

unzip -q "$ZIP_PATH" -d "$TMP"
SRC="$TMP/LAMHAH_ACADEMY_FINAL"
[ -s "$SRC/lamhah_academy.py" ] || fail "ملف المصدر الرئيسي غير موجود داخل ZIP."
[ -s "$SRC/lamhah_v12_migrations.py" ] || fail "ملف الترحيلات غير موجود داخل ZIP."

# تحديث ملفات المصدر فقط. لا نلمس قاعدة البيانات أو الشهادات أو الأسرار أو بيانات التشغيل.
install -m 644 "$SRC/lamhah_academy.py" "$APP_DIR/lamhah_academy.py"
install -m 644 "$SRC/lamhah_v12_migrations.py" "$APP_DIR/lamhah_v12_migrations.py"
install -m 644 "$SRC/requirements.txt" "$APP_DIR/requirements.txt"
for f in run_v12.sh start_supervisor.sh stop_v12.sh infrlo_start.sh; do
  [ ! -f "$SRC/$f" ] || install -m 755 "$SRC/$f" "$APP_DIR/$f"
done
[ ! -d "$SRC/fonts" ] || { mkdir -p "$APP_DIR/fonts"; cp -a "$SRC/fonts/." "$APP_DIR/fonts/"; }
[ ! -d "$SRC/assets" ] || { mkdir -p "$APP_DIR/assets"; cp -a "$SRC/assets/." "$APP_DIR/assets/"; }
[ ! -d "$SRC/tests" ] || { mkdir -p "$APP_DIR/tests"; cp -a "$SRC/tests/." "$APP_DIR/tests/"; }
for f in README_AR.md REPORT_AR.md; do
  [ ! -f "$SRC/$f" ] || install -m 644 "$SRC/$f" "$APP_DIR/$f"
done

python -m py_compile "$APP_DIR/lamhah_academy.py" "$APP_DIR/lamhah_v12_migrations.py"
if [ -d "$APP_DIR/tests" ]; then
  python -m unittest discover -s "$APP_DIR/tests" -v
fi
git diff --check

# نضيف ملفات المصدر المعروفة فقط، ولا نستخدم git add -A.
ADD_PATHS=(lamhah_academy.py lamhah_v12_migrations.py requirements.txt run_v12.sh start_supervisor.sh stop_v12.sh infrlo_start.sh)
for item in fonts assets tests README_AR.md REPORT_AR.md; do [ ! -e "$item" ] || ADD_PATHS+=("$item"); done
git add -- "${ADD_PATHS[@]}"
STAGED_PRIVATE="$(git diff --cached --name-only | grep -Ei '(^|/)(data|certs|backups|logs|secrets)(/|$)|(^|/)\.env($|\.)|\.((db)|(sqlite)|(sqlite3)|(pickle))($|-)' || true)"
[ -z "$STAGED_PRIVATE" ] || fail "اكتُشفت ملفات خاصة في منطقة Git المرحلية: $STAGED_PRIVATE"

if git diff --cached --quiet; then
  echo "لا توجد تغييرات مصدر جديدة لإرسالها."
else
  git commit -m "feat: Lamhah V12.8 premium branded bot UI and certificate logo"
  BRANCH="$(git branch --show-current)"
  [ -n "$BRANCH" ] || fail "تعذر تحديد الفرع الحالي."
  git push origin "$BRANCH"
fi

echo
BRANCH="$(git branch --show-current)"
LOCAL_HEAD="$(git rev-parse HEAD)"
REMOTE_HEAD="$(git ls-remote origin "refs/heads/$BRANCH" | awk 'NR==1{print $1}')"
[ -n "$REMOTE_HEAD" ] || fail "تعذر التحقق من GitHub بعد الرفع."
[ "$LOCAL_HEAD" = "$REMOTE_HEAD" ] || fail "Commit المحلي لا يطابق GitHub: $LOCAL_HEAD != $REMOTE_HEAD"
echo "SUCCESS: تم تحديث المصدر محلياً وإرسال الملفات البرمجية إلى GitHub."
echo "قاعدة البيانات والشهادات وملف الأسرار لم يتم استبدالها."
echo "النسخة الاحتياطية: $BACKUP"
echo "الفرع: $(git branch --show-current)"
echo "آخر Commit: $(git rev-parse --short HEAD)"
echo "تم التحقق من تطابق Commit المحلي مع GitHub."
echo "إذا كان تطبيق Infrlo مربوطاً بهذا المستودع والفرع ومفعّلاً للنشر عند Push، فسيبدأ Infrlo البناء والتشغيل تلقائياً دون دخول لوحة التحكم."
echo "لم يتم تشغيل أي نسخة بوت على Termux."
