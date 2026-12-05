#!/usr/bin/env bash
# =====================================================================
# apply_elite_update.sh — يطبق حزمة التحديث على مستودع البوت ويرفعها إلى GitHub
#
# الكودان الثابتان في الترمكس (نفس الأكواد دائماً مهما تغيرت النسخة):
#   الكود 1: termux-storage-get "$HOME/lamhah_update.zip"
#   الكود 2: unzip -oq "$HOME/lamhah_update.zip" -d "$HOME" && bash "$HOME/LAMHAH_ACADEMY_PG/apply_elite_update.sh" 2>/dev/null || bash "$HOME/lamhah/apply_elite_update.sh" 2>/dev/null || echo "شغّل الإعداد لمرة واحدة أولاً (git clone ~/lamhah) ثم حمّل الحزمة الأحدث وأعد الكودين"
#
# الحمايات المدمجة (كل حالة خطأ تظهر برسالة عربية واضحة، لا أخطاء خام):
#   1) لا يوجد ملف مختار          → "شغّل الكود 1 أولاً"
#   2) الملف ليس حزمة ZIP سليمة    → "أعد الكود 1 واختر الحزمة"
#   3) الملف ليس حزمة لمحة        → يُكتشف تلقائياً
#   4) الحزمة أقدم أو مطابقة للنسخة الحالية → منع الرجوع للخلف (downgrade)
#   5) مجلد البوت ~/lamhah غير موجود أو ليس مستودع git → رسالة الإعداد كاملة
#   6) إعادة فك الحزمة في مجلد مؤقت نظيف دائماً → لا تلوث من تفكيكات قديمة
#
# ملاحظة أمان: .gitignore يحجب .env و*.db وbackups/ وdata/ — لا أسرار
# ولا بيانات طلاب تصل إلى GitHub أبداً.
# =====================================================================
set -Eeuo pipefail
ZIP_PATH="${LAMHAH_UPDATE_ZIP:-$HOME/lamhah_update.zip}"
REPO="${LAMHAH_REPO_DIR:-$HOME/lamhah}"
PKG_DIR_NAME="LAMHAH_ACADEMY_PG"
GH_URL="${LAMHAH_REPO_URL:-https://github.com/ForexYemeni/LamhahAcademyBot.git}"
TOKEN="${LAMHAH_TOKEN:-}"
# رابط مع المصادقة عند توفر التوكن (مستودع خاص يتطلبه للاستنساخ والدفع)
AUTH_URL="$GH_URL"
case "$GH_URL" in
  https://*) [ -n "$TOKEN" ] && AUTH_URL="https://${TOKEN}@${GH_URL#https://}" ;;
esac

msg() { echo ""; echo "=== $1 ==="; }

# --- فحص مجلد البوت + استنساخ تلقائي عند غيابه ---
if [ ! -d "$REPO/.git" ]; then
  if [ -z "$TOKEN" ]; then
    msg "مجلد البوت غير موجود ولا يوجد توكن للاستنساخ"
    echo "شغّل الكود 2 الكامل (الذي يبدأ بـ export LAMHAH_TOKEN=...) — فهو يستنسخ تلقائياً."
    exit 1
  fi
  msg "مجلد البوت غير موجود — استنساخ تلقائي من GitHub..."
  git clone -q "$AUTH_URL" "$REPO" || { msg "فشل الاستنساخ — تحقق من التوكن والاتصال ثم أعد الكود 2"; exit 1; }
  echo "تم الاستنساخ إلى $REPO ✓"
fi
if ! git -C "$REPO" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  msg "خطأ: $REPO ليس مستودع git — احذفه وأعد git clone"
  exit 1
fi
command -v rsync >/dev/null 2>&1 || { msg "ثبّت المتطلبات أولاً: pkg install git unzip rsync -y"; exit 1; }
command -v unzip  >/dev/null 2>&1 || { msg "ثبّت المتطلبات أولاً: pkg install git unzip rsync -y"; exit 1; }

# --- فحص الحزمة المختارة ---
if [ ! -s "$ZIP_PATH" ]; then
  msg "لا يوجد ملف حزمة في: $ZIP_PATH"
  echo "شغّل الكود 1 أولاً واختر الحزمة من المُلقط:"
  echo "  termux-storage-get \"\$HOME/lamhah_update.zip\""
  exit 1
fi
if ! unzip -tqq "$ZIP_PATH" >/dev/null 2>&1; then
  msg "الملف المختار ليس حزمة ZIP سليمة"
  echo "أعد الكود 1 واختر ملف LAMHAH_ACADEMY_V*.zip الصحيح."
  exit 1
fi

# --- فك نظيف في مجلد مؤقت (يتجاهل أي بقايا تفكيك قديمة) ---
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
unzip -oq "$ZIP_PATH" -d "$TMP"
STAGE="$TMP/$PKG_DIR_NAME"
# حزم FLAT (ملفات الحزمة بجذرها مباشرة مثل LAMHAH_V14*_UPLOAD_FLAT.zip)
# صالحة تماماً: نعتبر جذر الحزمة نفسه هو مرحلة المزامنة.
if [ ! -f "$STAGE/lamhah_academy.py" ] && [ -f "$TMP/lamhah_academy.py" ] && [ -f "$TMP/main.py" ]; then
  STAGE="$TMP"
fi
if [ ! -f "$STAGE/lamhah_academy.py" ]; then
  msg "الملف المختار ليس حزمة لمحة"
  echo "اختر ملف LAMHAH_ACADEMY_V*.zip أو LAMHAH_V*_UPLOAD_FLAT.zip من المُلقط."
  exit 1
fi

# --- حارس النسخة: منع الرجوع للخلف ---
# آمنة دائماً: ملف مفقود أو مستودع فارغ → إخراج فارغ دون أي انهيار
ver_of() { [ -f "$1" ] && sed -n 's/^VERSION = "\([^"]*\)".*/\1/p' "$1" 2>/dev/null | head -1 || true; }
STAGE_VER="$(ver_of "$STAGE/lamhah_academy.py")"
REPO_VER="$(ver_of "$REPO/lamhah_academy.py")"
if [ -n "$STAGE_VER" ] && [ -n "$REPO_VER" ]; then
  if [ "$STAGE_VER" = "$REPO_VER" ]; then
    rm -f "$ZIP_PATH"
    msg "النسخة مطابقة (V$STAGE_VER) — التحديث مكتمل مسبقاً ✓"
    echo "المتبقي فقط: زر Restart في لوحة Bot-Hosting لتفعيلها على الاستضافة."
    exit 0
  fi
  OLDEST="$(printf '%s\n%s\n' "$REPO_VER" "$STAGE_VER" | sort -V | head -1)"
  if [ "$OLDEST" = "$STAGE_VER" ]; then
    rm -f "$ZIP_PATH"
    msg "الحزمة المختارة (V$STAGE_VER) أقدم من نسخة البوت الحالية (V$REPO_VER)"
    echo "حمّل الحزمة الأحدث إلى الهاتف ثم أعد الكود 1 والكود 2."
    exit 0
  fi
fi

# --- المزامنة الدقيقة فوق المستودع ---
cd "$REPO"
# ضمان أن remote يحمل التوكن (لدفع سليم من جهاز جديد أو مستنسخ سابقاً بلا توكن)
if [ -n "$TOKEN" ] && ! git remote get-url origin 2>/dev/null | grep -q "$TOKEN"; then
  git remote set-url origin "$AUTH_URL"
fi
BRANCH="$(git rev-parse --abbrev-ref HEAD)"
# هوية git محلية عند غيابها (لئلا يفشل الـ commit في جهاز جديد)
git config user.name  >/dev/null 2>&1 || git config user.name  "Lamhah Termux"
git config user.email >/dev/null 2>&1 || git config user.email "lamhah@termux.local"

EXCLUDES=(--exclude '.git/' --exclude 'data/' --exclude 'logs/'
          --exclude 'backups/' --exclude 'certs/' --exclude '__pycache__/')
# حماية نسخة السكربت داخل المستودع إن كانت الحزمة المختارة قديمة بلا سكربت
[ -f "$STAGE/apply_elite_update.sh" ] || EXCLUDES+=(--exclude '/apply_elite_update.sh')

rsync -a --delete "${EXCLUDES[@]}" "$STAGE"/ "$REPO"/
echo "تمت مزامنة الحزمة V$STAGE_VER فوق البوت ($REPO، فرع $BRANCH)."

# --- الرفع إلى GitHub ---
git add -A
if git diff --cached --quiet; then
  # حتى بدون تغييرات: إن كان الدفع السابق قد فشل (الإصدار المحلي متقدم عن GitHub) أعد المحاولة
  if git rev-parse "origin/$BRANCH" >/dev/null 2>&1 && [ "$(git rev-parse HEAD)" = "$(git rev-parse "origin/$BRANCH")" ]; then
    echo "لا تغييرات جديدة — الحزمة مطابقة لآخر نسخة مرفوعة."
  else
    git push -q origin "$BRANCH"
    echo "أُكمل الدفع المعلّق إلى GitHub (فرع $BRANCH) ✓"
  fi
else
  git commit -q -m "تحديث عبر الترمكس: V$STAGE_VER — $(date +%Y-%m-%d_%H:%M)"
  git push -q origin "$BRANCH"
  echo "تم الدفع إلى GitHub (فرع $BRANCH) ✓"
fi

# --- التنظيف ---
rm -f "$ZIP_PATH"

msg "✓ التحديث جاهز — النسخة V$STAGE_VER"
echo "الخطوة الأخيرة: زر Restart في لوحة Bot-Hosting"
echo "وستُسحب النسخة الجديدة تلقائياً (auto-pull)."
