#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail
APP_DIR="${LAMHAH_APP_DIR:-$HOME/lamhah-academy-bot}"
cd "$APP_DIR"
command -v git >/dev/null || { echo "Git غير مثبت."; exit 1; }
BRANCH="$(git branch --show-current)"
[ -n "$BRANCH" ] || { echo "تعذر تحديد فرع Git الحالي."; exit 1; }
LOCAL="$(git rev-parse HEAD)"
REMOTE="$(git ls-remote origin "refs/heads/$BRANCH" | awk 'NR==1{print $1}')"
[ -n "$REMOTE" ] || { echo "تعذر قراءة الفرع من GitHub. تحقق من الاتصال والصلاحيات."; exit 1; }
if [ "$LOCAL" != "$REMOTE" ]; then
  echo "GitHub لا يشير إلى نفس Commit المحلي."
  echo "Local : $LOCAL"
  echo "Remote: $REMOTE"
  echo "لا تبدأ النشر قبل نجاح push من أمر تحديث المصدر."
  exit 2
fi
echo "GitHub source verified: $REMOTE"
echo
echo "لا يوجد في توثيق Infrlo العام CLI أو API موثق لإطلاق Deploy من Termux."
echo "لذلك لن نخمن عنوان API أو نرسل طلباً غير موثق."
echo "خطوات التفعيل الآمنة:"
echo "  1) افتح https://dash.infrlo.com"
echo "  2) افتح تطبيق أكاديمية لمحة."
echo "  3) افتح Deployments وتأكد أن المستودع والفرع هما:"
echo "       Branch: $BRANCH"
echo "       Commit: $LOCAL"
echo "  4) اضغط Deploy / Redeploy latest commit إذا لم يبدأ النشر تلقائياً."
echo "  5) راقب Build Logs ثم Runtime Logs حتى يظهر أن التطبيق بدأ دون أخطاء."
echo "  6) تأكد أن LAMHAH_DB يشير إلى مساحة تخزين دائمة تحتوي قاعدة بيانات الأكاديمية الحالية."
echo "  7) تأكد من تشغيل نسخة واحدة فقط من التطبيق على Infrlo؛ لا تشغّل البوت على Termux."
echo
echo "مهم: لم يتم تشغيل أو إيقاف أي بوت من هذا الجهاز."
