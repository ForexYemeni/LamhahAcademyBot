#!/data/data/com.termux/files/usr/bin/bash

clear

echo "╔══════════════════════════════════════════╗"
echo "║                                          ║"
echo "║       ✨ LAMHAH ACADEMY V13.5 ✨         ║"
echo "║          POSTGRESQL CONFIGURATION        ║"
echo "║                                          ║"
echo "╚══════════════════════════════════════════╝"
echo
echo "       مرحباً بك في معالج إعداد الأكاديمية"
echo "       سنجهز اتصال البوت وقاعدة البيانات"
echo
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

ENV_FILE="$HOME/.lamhah_env"

read -rsp "🔐 أدخل رمز البوت الجديد: " BOT_TOKEN
echo

read -rsp "🗄️ أدخل رابط Supabase الجديد: " DATABASE_URL
echo

if [[ -z "$BOT_TOKEN" || -z "$DATABASE_URL" ]]; then
    echo
    echo "❌ لم يتم الحفظ: توجد بيانات ناقصة."
    unset BOT_TOKEN DATABASE_URL
    exit 1
fi

if [[ "$BOT_TOKEN" != *:* ]]; then
    echo "❌ صيغة رمز البوت غير صحيحة."
    unset BOT_TOKEN DATABASE_URL
    exit 1
fi

if [[ "$DATABASE_URL" != postgresql://* && "$DATABASE_URL" != postgres://* ]]; then
    echo "❌ رابط قاعدة البيانات غير صحيح."
    unset BOT_TOKEN DATABASE_URL
    exit 1
fi

TEMP_FILE="$(mktemp "$HOME/.lamhah_env.XXXXXX")" || exit 1

{
    printf 'export BOT_TOKEN=%q\n' "$BOT_TOKEN"
    printf 'export DATABASE_URL=%q\n' "$DATABASE_URL"
    echo 'export ADMIN_ID=6195038575'
    echo 'export LAMHAH_PG_POOL_MAX=8'
} > "$TEMP_FILE"

chmod 600 "$TEMP_FILE"
mv -f "$TEMP_FILE" "$ENV_FILE"

unset BOT_TOKEN DATABASE_URL

source "$ENV_FILE"

echo
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "          ✅ اكتمل إعداد المتغيرات"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo
echo "  🤖 رمز البوت       : محفوظ"
echo "  🗄️ اتصال Supabase  : محفوظ"
echo "  👑 رقم المدير      : 6195038575"
echo "  ⚙️ حجم الاتصال     : 8"
echo
echo "  🔒 حماية الملف     : مفعلة"
echo
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "     أكاديمية لمحة | LAMHAH ACADEMY"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

