# -*- coding: utf-8 -*-
# =====================================================================
#  أكاديمية لمحة التعليمية — ROYAL EXAMS — سرية الإجابات وبوابة الإعادة الملكية
#  منصة تعليمية متكاملة داخل تيليجرام: دورات، وحدات ودروس، مدفوعات محلية
#  وعملات متعددة، اشتراكات، مدربون، إحالات ومحافظ، اختبارات وشهادات PDF
#  بمُعرّف فريد وQR، مكتبة، واجبات، فصول مباشرة، حضور، مسارات، ومساعد ذكي.
#
#  الترقية من V4 آمنة: كل تغييرات قاعدة البيانات إضافية فقط
#  (CREATE TABLE IF NOT EXISTS + ALTER TABLE ADD COLUMN) — لا يُفقد أي طالب
#  أو دورة أو سجل مالي قديم.
#
#  إصلاح جذري لمشكلة تكرار «اختر قسماً من القائمة»:
#  كل المعالجات في مجموعة واحدة بترتيب أولوية صارم، فلا تُنفَّذ قائمة عامة
#  فوق محادثة نشطة إطلاقاً (كان السبب في V4 تشغيل القائمة في مجموعة معالجة
#  ثانية متوازية بجوار مجموعة المحادثات، فتُنفَّذ الاثنتان على نفس الرسالة).
# =====================================================================

import os
import re
import io
import tempfile
import csv
import json
import random
import math
import shutil
import sqlite3
import time as _time
# PostgreSQL حقيقي فوق psycopg3: Pool + ترجمة لهجة SQLite + معاملات متوافقة.
# يُفعَّل فقط عند ضبط DATABASE_URL؛ بدونه يعمل التطوير المحلي على SQLite.
from lamhah_pg import (PG_SSLMODE as _PG_SSLMODE,
                       install as _install_postgres_compat,
                       validate_schema as _pg_validate_schema,
                       ensure_schema as _pg_ensure_schema,
                       heal_columns as _pg_heal_columns,
                       ensure_admin_account as _pg_ensure_admin,
                       acquire_instance_lock as _pg_acquire_lock,
                       release_instance_lock as _pg_release_lock,
                       db_info_safe as _pg_info,
                       foreign_key_violations as _pg_foreign_key_violations)
POSTGRES_MODE = _install_postgres_compat()
# نظام الهوية البصرية الفاخرة (HTML) + خزنة النسخ الاحتياطي والاستعادة
import lamhah_ui as ui
import lamhah_backup as lbackup
import lamhah_seed as lseed
from telegram.constants import ParseMode
import logging
import asyncio
import urllib.request
import urllib.error
from http.server import HTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timedelta
from contextlib import contextmanager

from telegram import (Update, ReplyKeyboardMarkup, InlineKeyboardMarkup,
                      InlineKeyboardButton, ReplyKeyboardRemove, KeyboardButton)
from telegram.ext import (Defaults, Application, CommandHandler, MessageHandler,
                          ConversationHandler, CallbackQueryHandler,
                          ContextTypes, filters, PicklePersistence)

# ---------------------------------------------------------------------
# إصدار لمحة 13.6 — تجربة التعلم الفاخرة + خزنة النسخ الاحتياطي والاستعادة
VERSION = "15.1.1"
# الإعدادات العامة (متغيرات البيئة)
# ---------------------------------------------------------------------
TOKEN = (os.getenv("BOT_TOKEN") or "").strip().replace("\r", "").replace("\n", "")
ADMIN_ID = int((os.getenv("ADMIN_ID") or "6195038575").strip() or "6195038575")
APP_ROOT = os.path.dirname(os.path.abspath(__file__))
_CONFIGURED_DB = (os.getenv("LAMHAH_DB") or "").strip()
# Never scatter runtime files across the current working directory. In production,
# bothosting_start.sh keeps runtime data inside APP_ROOT/data (persistent volume).
_DEFAULT_DATA_ROOT = os.path.join(APP_ROOT, "data")
_DATA_ROOT = os.path.abspath(os.path.expanduser(
    os.getenv("LAMHAH_DATA_DIR") or
    (os.path.dirname(os.path.abspath(os.path.expanduser(_CONFIGURED_DB))) if _CONFIGURED_DB else _DEFAULT_DATA_ROOT)
))
DB = os.path.abspath(os.path.expanduser(_CONFIGURED_DB)) if _CONFIGURED_DB else os.path.join(_DATA_ROOT, "lamhah_v12.db")
BACKUP_DIR = os.getenv("LAMHAH_BACKUP_DIR", os.path.join(_DATA_ROOT, "backups"))
BACKUP_LAST_ERROR = ""  # سبب آخر فشل للنسخة الاحتياطية — يظهر للمدير بدل رسالة غامضة
LOG_FILE = os.getenv("LAMHAH_LOG", os.path.join(_DATA_ROOT, "logs", "lamhah.log"))
CERT_DIR = os.getenv("LAMHAH_CERT_DIR", os.path.join(_DATA_ROOT, "certs"))
PERSIST_FILE = os.getenv("LAMHAH_PERSIST", os.path.join(_DATA_ROOT, "lamhah_persistence.pickle"))
# فخ التطوير: مطور يعتمد ملف البيئة محلياً يجد الأسرار فارغة بصمت —
# التحميل في وضع التطوير فقط (بلا DATABASE_URL) وبلا أي أثر إنتاجي.
if not POSTGRES_MODE and not os.getenv("LAMHAH_SKIP_DOTENV"):
    try:
        from dotenv import load_dotenv as _load_dotenv
        _load_dotenv(os.path.join(APP_ROOT, ".env"))
    except Exception:
        pass

# مساعد لمحة الذكي (اختياري): أي واجهة متوافقة مع OpenAI Chat Completions
AI_BASE = (os.getenv("LAMHAH_AI_BASE") or "").strip().rstrip("/")
AI_KEY = (os.getenv("LAMHAH_AI_KEY") or "").strip()
AI_MODEL = (os.getenv("LAMHAH_AI_MODEL") or "gpt-4o-mini").strip()

DEFAULT_BOT_NAME = "أكاديمية لمحة"

# ---------------------------------------------------------------------
# السجلات: ملف + وحدة تحكم
# ---------------------------------------------------------------------
log = logging.getLogger("lamhah")
if not log.handlers:
    log.setLevel(logging.INFO)
    _fmt = logging.Formatter("%(asctime)s %(levelname)s: %(message)s")
    try:
        # V14.8.0 — تدوير السجل: الملف لا ينمو للأبد (10MB × 3 نسخ) فلا تمتلئ
        # وحدة التخزين ولا تصبح قراءة «حالة التشغيل» عملية ثقيلة على الذاكرة.
        from logging.handlers import RotatingFileHandler as _RotFH
        _fh = _RotFH(LOG_FILE, maxBytes=10 * 1024 * 1024, backupCount=3, encoding="utf-8")
        _fh.setFormatter(_fmt)
        log.addHandler(_fh)
    except Exception:
        pass
    _sh = logging.StreamHandler()
    _sh.setFormatter(_fmt)
    log.addHandler(_sh)
logging.getLogger("httpx").setLevel(logging.WARNING)

# ---------------------------------------------------------------------
# ثوابت ثابتة
# ---------------------------------------------------------------------
COUNTRIES = [
    ["🇾🇪 اليمن", "🇸🇦 السعودية"], ["🇪🇬 مصر", "🇦🇪 الإمارات"],
    ["🇴🇲 عُمان", "🇰🇼 الكويت"], ["🇶🇦 قطر", "🇧🇭 البحرين"],
    ["🇯🇴 الأردن", "🇵🇸 فلسطين"], ["🇮🇶 العراق", "🇸🇾 سوريا"],
    ["🇲🇦 المغرب", "🇩🇿 الجزائر"], ["🇹🇳 تونس", "🇸🇩 السودان"],
    ["🇹🇷 تركيا", "🇬🇧 بريطانيا"], ["🇺🇸 الولايات المتحدة", "🌍 دولة أخرى"],
]
COUNTRY_KEYBOARD = ReplyKeyboardMarkup(COUNTRIES, resize_keyboard=True, one_time_keyboard=True)

CURRENCIES = {
    "YER": "ريال يمني", "SAR": "ريال سعودي", "USD": "دولار أمريكي",
    "AED": "درهم إماراتي", "EGP": "جنيه مصري", "EUR": "يورو",
    "GBP": "جنيه إسترليني", "KWD": "دينار كويتي", "QAR": "ريال قطري",
    "OMR": "ريال عماني", "BHD": "دينار بحريني", "JOD": "دينار أردني",
    "TRY": "ليرة تركية", "USDT": "تيثر USDT",
}

LEVELS = {"beginner": "مبتدئ", "intermediate": "متوسط", "advanced": "متقدم"}
TIERS = {0: "غير مشمولة بالاشتراكات (تُشترى منفردة)",
         1: "مشمولة بالعضوية الأساسية فما فوق",
         2: "مشمولة بالعضوية الاحترافية فما فوق",
         3: "حصراً لأعضاء VIP"}

DEFAULT_METHODS = [
    ("jeeb", "جيب"), ("jawali", "جوالي"), ("kuraimi", "الكريمي"),
    ("um_floos", "أم فلوس"), ("cash", "كاش / نقداً"), ("one_cash", "ون كاش"),
    ("saba_cash", "سبأ كاش"), ("bank_transfer", "حوالة بنكية / صرافة"),
    ("usdt_trc20", "USDT — TRC20"), ("usdt_erc20", "USDT — ERC20"),
    ("usdt_bep20", "USDT — BEP20"), ("usdt_polygon", "USDT — Polygon"),
    ("usdt_arbitrum", "USDT — Arbitrum"), ("usdt_ton", "USDT — TON"),
    ("usdt_solana", "USDT — Solana"),
]
CRYPTO_KEYS = {"usdt_trc20", "usdt_erc20", "usdt_bep20", "usdt_polygon",
               "usdt_arbitrum", "usdt_ton", "usdt_solana"}

# ---------------------------------------------------------------------
# V15.1.0 — نظام وسائل الدفع الملكي: تصنيفات ووسائل جاهزة فاخرة
# ---------------------------------------------------------------------
PAY_CATEGORY_NAMES = {"local": "محلية", "international": "دولية", "crypto": "عامة (عملات رقمية)"}
PAY_CATEGORY_EMOJI = {"local": "💠", "international": "🌍", "crypto": "🪙", "": "💳"}
# المحافظ اليمنية المحلية الجاهزة (يختار منها الإدارة بضغطة واحدة)
LOCAL_WALLET_OPTIONS = ["جيب", "جوالي", "الكريمي", "أم فلوس", "كاش", "ون كاش",
                        "سبأ كاش", "محفظة كاش", "حوالة بنكية / صرافة"]
# شبكات التحويل الدولية الجاهزة
INTL_NETWORK_OPTIONS = ["وسترن يونيون", "موني جرام", "ريا للتحويلات", "ترانس فاست",
                        "زي إكسبريس", "التلغراف العالمي"]
# العملات الرقمية العامة وشبكاتها الجاهزة
CRYPTO_COIN_OPTIONS = ["USDT"]
CRYPTO_NETWORK_OPTIONS = ["TRC20", "ERC20", "BEP20", "Polygon", "Arbitrum", "TON", "Solana"]
PAY_CATEGORY_ORDER = {"local": 0, "international": 1, "crypto": 2, "": 3}


# مفاتيح الوسائل الافتراضية المحلية (للاستنتاج التلقائي لفئة الوسائل القديمة)
LOCAL_DEFAULT_KEYS = {"jeeb", "jawali", "kuraimi", "um_floos", "cash",
                      "one_cash", "saba_cash", "bank_transfer"}


def method_category(m):
    """تصنيف وسيلة الدفع: الجديد من العمود، والقديم يُستنتج من مفتاحه المعروف."""
    cat = (m["category"] or "").strip() if "category" in m.keys() else ""
    if cat in PAY_CATEGORY_NAMES:
        return cat
    key = (m["method_key"] or "") if "method_key" in m.keys() else ""
    if key in CRYPTO_KEYS:
        return "crypto"
    if key in LOCAL_DEFAULT_KEYS:
        return "local"
    return ""


def method_badge(m):
    """شارة الوسيلة: إيموجي الفئة + الاسم — للعرض في القوائم والأزرار."""
    return f"{PAY_CATEGORY_EMOJI.get(method_category(m), '💳')} {m['method_name']}"


def method_transfer_lines(m):
    """أسطر بيانات التحويل الفاخرة لوسيلة دفع (HTML جاهز للبطاقات الملكية).
    تعرض النوع والمحفظة/الشبكة واسم صاحب الحساب ورقم الحساب مع نسخ بلمسة."""
    esc = _elite_esc
    cat = method_category(m)
    lines = [f"{PAY_CATEGORY_EMOJI.get(cat, '💳')} نوع الدفع: <b>{esc(PAY_CATEGORY_NAMES.get(cat, 'عام'))}</b>"]
    label = "المحفظة" if cat == "local" else ("الشبكة" if cat in ("international", "crypto") else "الوسيلة")
    shown = m["network"] if cat in ("international", "crypto") and m["network"] else m["method_name"]
    lines.append(f"🏛 {label}: <b>{esc(shown)}</b>")
    if m["account_holder"]:
        lines.append(f"👤 صاحب الحساب: <b>{esc(m['account_holder'])}</b>")
    if m["account_number"]:
        lines.append(f"🔢 رقم الحساب: <code>{esc(m['account_number'])}</code> — انسخه بلمسة")
    if m["payment_details"]:
        lines.append(f"📝 ملاحظات: {esc(m['payment_details'][:400])}")
    return lines

# ---------------------------------------------------------------------
# أزرار قائمة الطالب (عربي/إنجليزي) — أساس تعدد اللغات
# ---------------------------------------------------------------------
BTNS = {
    "courses":    ("✨📚 استكشف الدورات", "✨ Explore Courses"),
    "my_courses": ("🎓 دوراتي", "🎓 My Courses"),
    "quizzes":    ("🧠 قاعة الاختبارات", "🧠 Exams Hall"),
    "certs":      ("🏅 شهاداتي", "🏅 Certificates"),
    "wallet":     ("💎 محفظتي", "💎 Wallet"),
    "refer":      ("🎁 دعوة صديق", "🎁 Invite a Friend"),
    "subs":       ("👑 العضويات الفاخرة", "👑 Lamha Academy Membership"),
    "library":    ("📖 المكتبة الرقمية", "📖 Digital Library"),
    "paths":      ("🛤 المسارات التعليمية", "🛤 Learning Tracks"),
    "attend":     ("🗓 سجل الحضور", "🗓 Attendance"),
    "account":    ("👤 حسابي", "👤 Account"),
    "support":    ("☎️ الدعم الفني المباشر", "☎️ Support"),
    "chat":       ("💬 محادثة الإدارة", "💬 Chat with Admin"),
    "register":   ("✍️ التسجيل والانضمام", "✍️ Register"),
    "ai":         ("🤖 مساعد لمحة الذكي", "🤖 Lamha AI"),
    "resume":     ("▶️ أكمل من حيث توقفت", "▶️ Continue Where You Left Off"),
    "search":     ("🔍 البحث الشامل", "🔍 Universal Search"),
    "faq":        ("❓ الأسئلة الشائعة", "❓ FAQ"),
    "comp":       ("🏁 المسابقات", "🏁 Competitions"),
    "tops":       ("🏆 المتفوقون", "🏆 Top Students"),
}
ADMIN_HOME = "👑 لوحة الإدارة"
INSTRUCTOR_HOME = "🧑‍🏫 لوحة المدرب"
STUDENT_HOME = "🔙 واجهة الطالب"
CANCEL_WORDS = {"إلغاء", "الغاء", "إلغاء.", "cancel", "Cancel", "❌", "❌ إلغاء", "🚫 إلغاء"}


def btext(key, lang="ar"):
    pair = BTNS[key]
    return pair[0] if lang == "ar" else pair[1]


def btn_re(*keys):
    """نمط Regex يطابق الزر بالعربية والإنجليزية معاً."""
    parts = []
    for k in keys:
        parts.append(re.escape(BTNS[k][0]))
        parts.append(re.escape(BTNS[k][1]))
    return "^(?:" + "|".join(parts) + ")$"


def student_kb(lang="ar", role="student"):
    # واجهة الطالب حصرية للحسابات التي ما زال دورها student — وV14.8.0:
    # المتقدم ليصبح مدرباً (pending_instructor) يُعامل طالباً كاملاً حتى القرار،
    # كما يوعد رد الطلب نفسه («يمكنك متابعة التعلم كطالب») — كان يُقصى من كل
    # شيء فوراً رغم الوعد (العلاج الجذري للفخ الأسود).
    if role == "admin":
        return ADMIN_KB_EN if lang == "en" else ADMIN_KB
    if role == "instructor":
        return INSTRUCTOR_KB_EN if lang == "en" else INSTRUCTOR_KB
    if role == "supervisor":
        return ReplyKeyboardMarkup([[KeyboardButton("🔙 لوحة الإدارة", style="primary")]], resize_keyboard=True)
    if role not in ("student", "pending_instructor"):
        return REGISTER_KB
    rows = [
        [KeyboardButton(btext("resume", lang), style="success")],
        [KeyboardButton(btext("courses", lang), style="primary"), KeyboardButton(btext("my_courses", lang), style="primary")],
        [KeyboardButton(btext("quizzes", lang), style="primary"), KeyboardButton(btext("certs", lang), style="primary")],
        [KeyboardButton(btext("wallet", lang), style="primary"), KeyboardButton(btext("refer", lang), style="primary")],
        [KeyboardButton(btext("subs", lang), style="primary"), KeyboardButton(btext("attend", lang), style="primary")],
        [KeyboardButton(btext("library", lang), style="primary"), KeyboardButton(btext("paths", lang), style="primary")],
        [KeyboardButton(btext("search", lang), style="success"), KeyboardButton(btext("faq", lang), style="primary")],
        [KeyboardButton(btext("comp", lang), style="primary"), KeyboardButton(btext("tops", lang), style="primary")],
        [KeyboardButton(btext("account", lang), style="primary"), KeyboardButton(btext("support", lang), style="primary")],
        [KeyboardButton(btext("chat", lang), style="primary"), KeyboardButton(btext("ai", lang), style="primary")],
    ]
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)

# عودة زر «✍️ التسجيل والانضمام» للخلفية عند الترحيب بالزوار
REGISTER_KB = ReplyKeyboardMarkup([[KeyboardButton(BTNS["register"][0], style="success")]], resize_keyboard=True)

ADMIN_KB = ReplyKeyboardMarkup([
    [KeyboardButton("👥 إدارة المستخدمين", style="primary"), KeyboardButton("🎓 الأكاديمية والدورات", style="primary")],
    [KeyboardButton("💰 المالية والمدفوعات", style="primary"), KeyboardButton("📣 التواصل والدعم", style="primary")],
    [KeyboardButton("💬 محادثات الأعضاء", style="primary")],
    [KeyboardButton("🏆 الشهادات والتقارير", style="primary"), KeyboardButton("⚙️ النظام والأمان", style="primary")],
    [KeyboardButton("🔐 الخزنة السيادية", style="primary"), KeyboardButton("📥 تراخيص التنزيل", style="primary")],
    [KeyboardButton("✨ إضافة دورة", style="primary"), KeyboardButton("➕ إضافة درس", style="primary")],
    [KeyboardButton("🧠 قاعة الاختبارات", style="primary"), KeyboardButton("🖥 مركز تشغيل الأكاديمية", style="primary")],
], resize_keyboard=True, input_field_placeholder="اختر مساحة الإدارة التي تريد العمل عليها")

ADMIN_KB_EN = ReplyKeyboardMarkup([
    [KeyboardButton("👥 Students", style="primary"), KeyboardButton("🎓 Instructors", style="primary")],
    [KeyboardButton("📚 Courses", style="primary"), KeyboardButton("✅ Approvals", style="success")],
    [KeyboardButton("➕ Add Course", style="primary"), KeyboardButton("➕ Add Lesson", style="primary")],
    [KeyboardButton("📝 Exams", style="primary"), KeyboardButton("➕ Create Exam", style="primary")],
    [KeyboardButton("💳 Payments", style="primary"), KeyboardButton("⚙️ Pay Settings", style="primary")],
    [KeyboardButton("💼 Memberships", style="primary"), KeyboardButton("🎁 Referrals", style="primary")],
    [KeyboardButton("🏆 Certificates", style="primary"), KeyboardButton("📢 Broadcast", style="primary")],
    [KeyboardButton("📊 Reports", style="primary"), KeyboardButton("🎫 Support", style="primary")],
    [KeyboardButton("🛠 System Tools", style="primary")],
    [KeyboardButton("🖥 System Control", style="primary")],
], resize_keyboard=True)

INSTRUCTOR_KB = ReplyKeyboardMarkup([
    [KeyboardButton("📚 دوراتي", style="primary"), KeyboardButton("✨ دورة جديدة", style="primary")],
    [KeyboardButton("➕ إضافة درس", style="primary"), KeyboardButton("📋 واجباتي", style="primary")],
    [KeyboardButton("➕ واجب جديد", style="primary"), KeyboardButton("📝 اختباراتي", style="primary")],
    [KeyboardButton("✨ إنشاء اختبار", style="primary"), KeyboardButton("🎥 الفصول المباشرة", style="primary")],
    [KeyboardButton("➕ فصل مباشر", style="primary"), KeyboardButton("🗓 افتتاح حضور", style="success")],
    [KeyboardButton("👥 طلابي", style="primary"), KeyboardButton("💰 مستحقاتي", style="primary")],
    [KeyboardButton("💳 بيانات السحب", style="primary"), KeyboardButton("⭐ تقييماتي", style="primary")],
], resize_keyboard=True)

INSTRUCTOR_KB_EN = ReplyKeyboardMarkup([
    [KeyboardButton("📚 My Courses", style="primary"), KeyboardButton("➕ New Course", style="primary")],
    [KeyboardButton("➕ Add Lesson", style="primary"), KeyboardButton("📋 My Assignments", style="primary")],
    [KeyboardButton("➕ New Assignment", style="primary"), KeyboardButton("📝 My Exams", style="primary")],
    [KeyboardButton("➕ Create Exam", style="primary"), KeyboardButton("🎥 Live Classes", style="primary")],
    [KeyboardButton("➕ Add Live Class", style="primary"), KeyboardButton("🗓 Open Attendance", style="success")],
    [KeyboardButton("👥 My Students", style="primary"), KeyboardButton("💰 My Dues", style="primary")],
    [KeyboardButton("💳 Payout Method", style="primary"), KeyboardButton("⭐ My Ratings", style="primary")],
], resize_keyboard=True)

# ---------------------------------------------------------------------
# حالات المحادثات (مساحة أسماء واحدة آمنة من التعارض)
# ---------------------------------------------------------------------
class S:
    _n = 0

    @classmethod
    def next(cls):
        cls._n += 1
        return cls._n


NAME = S.next(); PHONE = S.next(); COUNTRY = S.next()
C_TITLE = S.next(); C_DESC = S.next(); C_GOALS = S.next(); C_PRICE = S.next()
C_LEVEL = S.next(); C_DATES = S.next(); C_HOURS = S.next(); C_COVER = S.next()
C_CONFIRM = S.next()
L_COURSE = S.next(); L_MODULE = S.next(); L_MODULE_TITLE = S.next()
L_TITLE = S.next(); L_TYPE = S.next(); L_CONTENT = S.next()
E_COURSE = S.next(); E_TITLE = S.next(); E_DURATION = S.next(); E_PASS = S.next()
E_ATTEMPTS = S.next(); E_FINAL = S.next(); E_QTYPE = S.next(); E_QTEXT = S.next()
E_QOPTS = S.next(); E_QCORRECT = S.next(); E_MOREQ = S.next()
BROADCAST = S.next(); DEL_COURSE = S.next(); DEL_CONFIRM = S.next()
PM_NAME = S.next(); PM_DETAILS = S.next(); PM_CURRENCIES = S.next(); PM_FEE = S.next()
LIB_TITLE = S.next(); LIB_DESC = S.next(); LIB_FILE = S.next()
LIVE_COURSE = S.next(); LIVE_TITLE = S.next(); LIVE_LINK = S.next(); LIVE_TIME = S.next()
ASG_COURSE = S.next(); ASG_TITLE = S.next(); ASG_INSTR = S.next(); ASG_DUE = S.next()
AI_CHAT = S.next()
L_BATCH_TITLES = S.next()  # حالة إضافية في نهاية التسلسل للحفاظ على أرقام الحالات القديمة
# =====================================================================
#  طبقة قاعدة البيانات — ترحيل آمن إضافي (لا يحذف ولا يعيد تسمية شيئاً)
# =====================================================================
TS_FMT = "%Y-%m-%d %H:%M"
TS_FULL_FMT = "%Y-%m-%d %H:%M:%S"


def now():
    """V15.0.0 — دقة الثواني: كانت الدقائق فقط، وترتيبها المعجمي سليم مع القديم
    (البادئة تسبق الامتداد)، وتؤسس ميزات دقيقة مستقبلاً (سلاسل التعلم وغيرها)."""
    return datetime.now().strftime(TS_FULL_FMT)


def today():
    return datetime.now().strftime("%Y-%m-%d")


def ts_minus(minutes=0, days=0):
    return (datetime.now() - timedelta(minutes=minutes, days=days)).strftime(TS_FMT)


def parse_ts(value):
    try:
        return datetime.strptime(value, TS_FMT)
    except Exception:
        return None


# ---------------------------------------------------------------------
# ذاكرة استجابة فورية (V14.3.0 — بسرعة البرق):
# كاش قصير الأجل لدور الحساب وصف الطالب، يقلّص استعلامات القاعدة المتكررة
# في كل ضغطة زر (كانت تصل إلى 6 استعلامات متتالية قبل عرض الشاشة).
# الإبطال تلقائي فوري: أي كتابة على جدول students عبر q()/tx() تفريغ الكاش
# لحظياً — فلا يتأخر ظهور تغيير الدور أو الحظر أو اللغة ولا ثانية.
# ---------------------------------------------------------------------
_STU_CACHE = {}      # telegram_id -> صف الطالب المُخزّن مؤقتاً
_STU_CACHE_TTL = 1.5
_ROLE_CACHE = {}     # telegram_id -> (الدور, لحظة التخزين)
_ROLE_CACHE_TTL = 5.0
_STUDENT_WRITE_RE = re.compile(
    r"^\s*(?:INSERT\s+INTO|REPLACE\s+INTO|UPDATE|DELETE\s+FROM)\s+students\b", re.I)


def forget_student(uid=None):
    """إبطال كاش الطالب/الدور فوراً (كامل عند عدم تحديد معرف)."""
    if uid is None:
        _STU_CACHE.clear()
        _ROLE_CACHE.clear()
    else:
        _STU_CACHE.pop(int(uid), None)
        _ROLE_CACHE.pop(int(uid), None)


def _maybe_invalidate_students(sql):
    """إبطال الكاش تلقائياً عند أي كتابة على جدول students."""
    try:
        if _STUDENT_WRITE_RE.match(sql or ""):
            forget_student()
    except Exception:
        pass


_RESTORE_ACTIVE = False   # V15.0.0: إيقاف مؤقت أثناء الاستعادة/التصفير — نافذة فقدان البيانات مغلقة


def _set_restore(active):
    global _RESTORE_ACTIVE
    _RESTORE_ACTIVE = bool(active)


def _restore_blocked():
    return _RESTORE_ACTIVE


def q(sql, params=(), fetch=None):
    """استعلام واحد مع فتح وإغلاق الاتصال (يمنع تسريبات الاتصالات).
    V14.8.0 — بسرعة البرق: في وضع PostgreSQL تُتخطى PRAGMA كلياً — كانت تُترجم
    إلى استعلام SELECT 1 + commit على السحابة (رحلة شبكة مضاعفة لكل استعلام
    في الأكاديمية كلها). وضع SQLite يحتفظ بها كما هي.
    V15.0.0 — أثناء الاستعادة/التصفير يُرفض أي استعلام برسالة صادقة بدل أن
    يُمحى صف طالب كتب أثناء النافذة أو ينفجر بتكرار مفتاح."""
    if _RESTORE_ACTIVE:
        raise RuntimeError("جارٍ تنفيذ استعادة/تصفير قاعدة البيانات — حاول بعد دقائق قليلة")
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    if not POSTGRES_MODE:
        con.execute("PRAGMA foreign_keys=ON")
    try:
        cur = con.execute(sql, params)
        if fetch == "one":
            res = cur.fetchone()
        elif fetch == "all":
            res = cur.fetchall()
        else:
            res = cur.lastrowid
        con.commit()
        _maybe_invalidate_students(sql)
        return res
    finally:
        con.close()


@contextmanager
def tx():
    """معاملة متعددة الأوامر مع تراجع آمن عند الخطأ (وبطء الصفر: تفريغ كاش
    students عند الاعتماد فقط — لا تؤثر القراءات داخل المعاملة على الكاش).
    V15.0.0 — مرفوضة كلياً أثناء نافذة الاستعادة/التصفير."""
    if _RESTORE_ACTIVE:
        raise RuntimeError("جارٍ تنفيذ استعادة/تصفير قاعدة البيانات — حاول بعد دقائق قليلة")
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    if not POSTGRES_MODE:
        con.execute("PRAGMA foreign_keys=ON")
    try:
        con.execute("BEGIN IMMEDIATE")
        yield con
        con.commit()
        forget_student()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _add_cols(con, table, cols):
    """إضافة أعمدة الجديدة فقط إن لم تكن موجودة (ترحيل تراكمي آمن)."""
    exists = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                         (table,)).fetchone()
    if not exists:
        return
    existing = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
    for col, typ in cols:
        if col not in existing:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")


def _pg_jsonable(v):
    """تحويل قيمة PostgreSQL إلى JSON آمن."""
    import base64
    if isinstance(v, (datetime,)):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if isinstance(v, (bytes, memoryview, bytearray)):
        return {"__b64__": base64.b64encode(bytes(v)).decode("ascii")}
    try:
        import decimal
        if isinstance(v, decimal.Decimal):
            return float(v)
    except ImportError:
        pass
    return v


def _pg_backup_write_json(payload, reason):
    """كتابة حمولة النسخة الاحتياطية JSON على القرص + سياسة الاحتفاظ بآخر 14 نسخة."""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dest = os.path.join(BACKUP_DIR, f"lamhah_{reason}_{stamp}.json")
    tmp = dest + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    if os.path.getsize(tmp) <= 2:
        raise sqlite3.DatabaseError("ملف النسخة الاحتياطية فارغ")
    os.replace(tmp, dest)
    try:
        old_backups = sorted(
            os.path.join(BACKUP_DIR, name)
            for name in os.listdir(BACKUP_DIR)
            if name.startswith("lamhah_") and os.path.isfile(os.path.join(BACKUP_DIR, name))
        )
        _prune_backups(old_backups)
    except Exception:
        log.exception("تعذر تطبيق سياسة الاحتفاظ بالنسخ الاحتياطية")
    return dest


def _pg_backup_json(reason="auto"):
    """نسخة احتياطية كاملة من قاعدة PostgreSQL بصيغة JSON متسقة (لقطة واحدة داخل معاملة قراءة).
    تُستخدم في وضع PostgreSQL بديلاً عن ملفات SQLite؛ بيانات الأسرار (إن وجدت) تبقى كما هي
    في قاعدة البيانات ولا تُطبع في السجلات."""
    con = sqlite3.connect(DB, timeout=60)
    snapshot = False
    try:
        # V15.0.0 — لقطة متسقة معاملياً: كل الجداول تُقرأ من لحظة واحدة (REPEATABLE
        # READ) — كانت كل قراءة معاملة منفصلة فتتبدل البيانات بين جداول النسخة.
        con.execute("BEGIN SNAPSHOT REPEATABLE READ")
        snapshot = True
        cur = con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='public' AND table_type='BASE TABLE' "
            "AND table_name NOT LIKE 'pg\\_%' ORDER BY table_name")
        tables = [r["table_name"] for r in cur.fetchall()]
        payload = {"format": "lamhah-pg-json", "version": VERSION, "tag": reason,
                   "created_at": now(), "tables": {}}
        for t in tables:
            cur = con.execute(f'SELECT * FROM "{t}"')
            cols = [d.name for d in cur.description]
            rows = []
            for row in cur.fetchall():
                values = row.values() if isinstance(row, dict) else row
                rows.append([_pg_jsonable(v) for v in values])
            payload["tables"][t] = {"columns": cols, "rows": rows}
        if snapshot:
            con.rollback()  # قراءة فقط: ننهي اللقطة نظيفة بلا التزام
    finally:
        con.close()
    dest = _pg_backup_write_json(payload, reason)
    log.info("نسخة PostgreSQL احتياطية سليمة (%s): %s (%d جداول)", reason, os.path.basename(dest), len(tables))
    return dest


def _pg_backup_json_direct(reason="auto"):
    """مسار نسخ احتياطي مستقل تماماً: اتصال psycopg مباشر من غير Pool ومن غير طبقة التوافق.
    يُستدعى تلقائياً فقط عند فشل المسار الأساسي مرتين — علاج لحالات انقطاع الـ Pool
    أو تعثر مُجمّع الاتصالات، ولن يعمل إلا إذا كان DATABASE_URL مضبوطاً."""
    import psycopg
    from psycopg.rows import dict_row
    dsn = (os.getenv("DATABASE_URL") or "").strip()
    if not dsn:
        raise RuntimeError("DATABASE_URL غير مضبوط لنسخة الاحتياطية المباشرة")
    with psycopg.connect(dsn, sslmode=_PG_SSLMODE, connect_timeout=25,
                         row_factory=dict_row) as pcon:
        with pcon.cursor() as cur:
            # V15.0.0 — نفس اللقطة المتسقة في المسار المباشر
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema='public' AND table_type='BASE TABLE' "
                "AND table_name NOT LIKE 'pg\\_%' ORDER BY table_name")
            tables = [r["table_name"] for r in cur.fetchall()]
            payload = {"format": "lamhah-pg-json", "version": VERSION, "tag": reason,
                       "created_at": now(), "tables": {}}
            for t in tables:
                cur.execute(f'SELECT * FROM "{t}"')
                cols = [d.name for d in cur.description]
                rows = [[_pg_jsonable(v) for v in tuple(r.values())] for r in cur.fetchall()]
                payload["tables"][t] = {"columns": cols, "rows": rows}
    dest = _pg_backup_write_json(payload, reason)
    log.warning("نسخة PostgreSQL احتياطية سليمة عبر المسار المباشر (%s): %s (%d جداول)",
                reason, os.path.basename(dest), len(tables))
    return dest


def _vault_fk_delete_order(con, tables):
    """ترتيب حذف آمن: الجداول المُشار إليها (الأبناء) قبل الجداول المُشارِكة (الآباء)
    اعتماداً على قيود المفاتيح الخارجية الفعلية في القاعدة نفسها — يعمل في SQLite
    وفي PostgreSQL عبر طبقة التوافق. الفائدة: نجاح الحذف حتى لو كانت قيود القاعدة
    فورية غير قابلة للتأجيل (مخططات مزوّدة بنسخ قديمة) وبأي ترتيب جداول —
    هذا هو العلاج الجذري لفشل التصفير الشامل المتكرر (V13.9.5)."""
    tables = [t for t in dict.fromkeys(tables)]
    tset = set(tables)
    children = {t: set() for t in tables}   # children[p] = الجداول التي تشير إلى p
    for t in tables:
        try:
            for fk in con.execute(f'PRAGMA foreign_key_list("{t}")'):
                try:
                    ref = fk["table"]
                except Exception:
                    ref = fk[2] if len(fk) > 2 else None
                if isinstance(ref, str) and ref in tset and ref != t:
                    children[ref].add(t)
        except Exception as exc:
            log.warning("تعذر قراءة مفاتيح الجدول %s أثناء ترتيب التصفير: %s", t, exc)
    order, done = [], set()
    remaining = list(tables)
    while remaining:
        ready = [t for t in remaining if not (children[t] - done)]
        if not ready:
            # دورات مرجعية نادرة: تُحذف آخراً — القيود المؤجلة (defer) تتكفل بها
            order.extend(remaining)
            break
        order.extend(ready)
        done.update(ready)
        remaining = [t for t in remaining if t not in done]
    return order


def _run_reset_tx(step_box):
    """Atomic reset transaction — runs in a worker thread via asyncio.to_thread.
    V15.0.0 — حركة الكتابة موقوفة طوال التصفير: لا صف طالب يُكتب ثم يُمحى."""
    _set_restore(True)
    try:
        return _run_reset_tx_impl(step_box)
    finally:
        _set_restore(False)


def _run_reset_tx_impl(step_box):
    con = sqlite3.connect(DB, timeout=90)
    con.row_factory = sqlite3.Row
    try:
        step_box[0] = "فتح الاتصال وبدء المعاملة"
        con.execute("PRAGMA foreign_keys=ON")
        if POSTGRES_MODE:
            # رفع أي مهلة تنفيذ للجلسة: التصفير الشامل قد يمس ملايين الصفوف
            # على قواعد الإنتاج (Supabase) دون أن يقطعها timeout مفاجئ (V14.4.0).
            con.execute("SET statement_timeout=0")
            con.execute("SET lock_timeout=0")
        con.execute("BEGIN IMMEDIATE")
        con.execute("PRAGMA defer_foreign_keys=ON")
        step_box[0] = "قراءة قائمة الجداول"
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        # سجلات التدقيق وتاريخ الترحيلات لا تُمحى — أثر العمليات ومطابقة امتثالية
        # V15.0.0 — يُحفظ أيضاً: الخطط، الأسئلة الشائعة، الكوبونات (توجيه المالك الدائم):
        # التصفير عودة لنقطة بداية تعليمية لا إدارية — خطط البيع والأسئلة والأكواد تبقى.
        preserve = {"academy_settings", "payment_methods", "students",
                    "vault_audit", "v12_audit_events", "admin_log", "schema_migrations",
                    "faqs", "coupons", "sub_plans"}
        step_box[0] = "حذف البيانات التعليمية"
        # حذف بترتيب آمن (الأبناء قبل الآباء) — نجاح مضمون حتى مع قيود فورية غير قابلة للتأجيل
        for table in _vault_fk_delete_order(con, [t for t in tables if t not in preserve]):
            con.execute('DELETE FROM "' + table.replace('"', '""') + '"')
        step_box[0] = "حفظ حساب المدير"
        if "students" in tables:
            # V15.0.0 — المشرفون يبقون مع الإدارة: كان التصفير يمحو حساباتهم كالطلاب
            con.execute("DELETE FROM students WHERE telegram_id!=? AND COALESCE(role,'') NOT IN ('admin','supervisor')", (ADMIN_ID,))
            con.execute("DELETE FROM students WHERE telegram_id!=? AND COALESCE(role,'') NOT IN ('admin','supervisor')", (ADMIN_ID,))
        step_box[0] = "تهيئة بذر المحتوى الملكي"
        # التصفير عودة لنقطة البداية: يُمحى علم البذر كي يعاد بذر المكتبة الرقمية
        # والمسارات التعليمية بالمحتوى الحقيقي تلقائياً بعد التصفير (V14.6.1) —
        # فلا تجد الأكاديمية بعد التصفير أقساماً فارغة لا مكتبة فيها ولا مسارات.
        con.execute("DELETE FROM academy_settings WHERE setting_key LIKE 'seed%'")
        step_box[0] = "تهيئة العدادات"
        if POSTGRES_MODE:
            # «نقطة البداية» حرفية في الإنتاج أيضاً: ضبط تسلسلات كل الجداول المحوَة
            # (تُتخطى الجداول بلا تسلسل مرتبط بأمان تام — لا فشل تكرار تصفير هنا)
            wiped = [t for t in tables if t not in preserve]
            for t in wiped:
                has_id = con.execute(
                    "SELECT 1 FROM information_schema.columns WHERE table_schema='public' "
                    "AND table_name=%s AND column_name='id'", (t,)).fetchone()
                if has_id:
                    con.execute("SELECT setval(seq, 1, false) FROM "
                                "(SELECT pg_get_serial_sequence(%s,'id') AS seq) s "
                                "WHERE seq IS NOT NULL", (t,))
            if "students" in tables:
                con.execute("SELECT setval(pg_get_serial_sequence('students','id'), "
                            "GREATEST((SELECT COALESCE(MAX(id),1) FROM students),1), true)")
        elif con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sqlite_sequence'").fetchone():
            con.execute("DELETE FROM sqlite_sequence WHERE name!='students'")
            if "students" in tables:
                con.execute("UPDATE sqlite_sequence SET seq=(SELECT COALESCE(MAX(id),0) FROM students) WHERE name='students'")
        step_box[0] = "فحص الاتساق النهائي"
        if POSTGRES_MODE:
            # فحص مفاتيح خارجي حقيقي من كتالوج القاعدة (كان استعلاماً فارغاً زائفاً)
            viol = _pg_foreign_key_violations(con)
            if viol:
                raise sqlite3.IntegrityError(f"FK violations after reset: {viol[:5]}")
        else:
            violations = con.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise sqlite3.IntegrityError(f"FK violations after reset: {len(violations)}")
        step_box[0] = "اعتماد التصفير"
        con.commit()
        return len(tables)
    finally:
        try:
            con.close()
        except Exception:
            pass


def _pg_restore_json(path):

    """استعادة نسخة JSON فوق قاعدة PostgreSQL داخل معاملة واحدة ذرّية:
    فحص الملف ← حذف كل الجداول (مع قيود مؤجلة) ← إعادة إدراج كل الصفوف ← مزامنة التسلسلات.
    V15.0.0 — رفع مهلة العبارة داخل المعاملة (كانت تورث 45 ثانية من المسبح فتنهار
    الاستعادة الكبيرة) + إيقاف حركة الكتابة حتى لا يُمحى ما يُكتب أثناءها."""
    _set_restore(True)
    try:
        return _pg_restore_json_impl(path)
    finally:
        _set_restore(False)


def _pg_restore_json_impl(path):
    with open(path, "r", encoding="utf-8") as f:
        payload = json.load(f)
    if payload.get("format") != "lamhah-pg-json":
        return False, "الملف ليس نسخة PostgreSQL بصيغة lamhah-pg-json"
    tables = payload.get("tables") or {}
    if len(tables) < 5:
        return False, "الملف لا يشبه نسخة الأكاديمية (جداول قليلة جداً)"
    con = sqlite3.connect(DB, timeout=120)
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute("SET LOCAL statement_timeout=0")
        con.execute("SET LOCAL idle_in_transaction_session_timeout=0")
        con.execute("SET CONSTRAINTS ALL DEFERRED")
        cur_names = con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='public' AND table_type='BASE TABLE' "
            "AND table_name NOT LIKE 'pg\\_%'").fetchall()
        live_tables = {r["table_name"] for r in cur_names}
        unknown = set(tables) - live_tables
        if unknown:
            con.rollback()
            return False, "المخطط الحالي لا يطابق النسخة (جداول غير موجودة): " + ", ".join(sorted(unknown))
        # V14.8.0 — الاستعادة لا تمحو إلا جداول النسخة نفسها: كانت تحذف كل الجداول
        # الحية ثم تعيد إدخال ما في الملف فقط، فتُدَمّر جداول أحدث المخطط (بيانات
        # حية تُفقد إلى الأبد داخل معاملة ذرّية خاطئة). الجداول الحية الزائدة
        # تبقى كما هي، وإن كانت تحمل مفاتيح أجنبية نحو الجداول المستعادة فنرفض
        # الاستعادة برسالة واضحة حمايةً من صفوف يتيمة.
        target_tables = set(tables)
        extra_tables = live_tables - target_tables
        if extra_tables:
            blocking = []
            for ext in sorted(extra_tables):
                try:
                    for fk in con.execute(f'PRAGMA foreign_key_list("{ext}")'):
                        try:
                            ref = fk["table"]
                        except Exception:
                            ref = fk[2] if len(fk) > 2 else None
                        if isinstance(ref, str) and ref in target_tables:
                            blocking.append(f"{ext} ← {ref}")
                            break
                except Exception:
                    pass
            if blocking:
                con.rollback()
                return False, ("النسخة أقدم من المخطط الحالي: جداول إضافية (" + ", ".join(sorted(extra_tables))
                               + ") مرتبطة بجداول النسخة (" + ", ".join(blocking)
                               + ") — استخدم نسخة بنفس إصدار المخطط لحماية البيانات")
        for t in _vault_fk_delete_order(con, [t for t in live_tables if t in target_tables]):
            con.execute(f'DELETE FROM "{t}"')
        raw = con.cursor()  # مؤشر psycopg خام للإدراج الجماعي السريع
        for t, spec in tables.items():
            cols = spec.get("columns") or []
            rows = spec.get("rows") or []
            if not cols:
                continue
            col_sql = ", ".join(f'"{c}"' for c in cols)
            ph = ", ".join(["%s"] * len(cols))
            insert = f'INSERT INTO "{t}" ({col_sql}) VALUES ({ph})'
            if rows:
                raw.executemany(insert, [tuple(r) for r in rows])
        for t in sorted(tables):
            has_id = con.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_schema='public' "
                "AND table_name=%s AND column_name='id'", (t,)).fetchone()
            if has_id:
                raw.execute(f'SELECT setval(pg_get_serial_sequence(%s, %s), '
                            f'GREATEST((SELECT COALESCE(MAX(id), 1) FROM "{t}"), 1), true)', (t, "id"))
        con.commit()
        log.warning("استُعيدت نسخة PostgreSQL من %s (%d جداول)", os.path.basename(path), len(tables))
        return True, f"استُعيدت {os.path.basename(path)} بنجاح ({len(tables)} جداول)"
    except Exception as exc:
        try:
            con.rollback()
        except Exception:
            pass
        log.exception("فشلت استعادة نسخة PostgreSQL")
        return False, f"فشلت الاستعادة وتم التراجع عنها بالكامل: {exc}"
    finally:
        con.close()


# وسوم النسخ المحمية: آخر خمس نسخ لكل وسم لا تُحذف أبداً بغض النظر عن السقف العام.
_PROTECTED_BACKUP_TAGS = ("vault_before_full_academy_reset", "vault_before_bulk_delete",
                          "vault_before_delete", "restore_safety", "pre_restore",
                          "before_restore", "before_course_delete", "before_student_delete")


def _prune_backups(paths):
    """حذف الأقدمية فوق سقف 14 نسخة مع حماية آخر 5 نسخ لكل وسم حساس —
    وعد رسالة التصفير بحفظ النسخة يبقى صادقاً دائماً."""
    protected = []
    for tag in _PROTECTED_BACKUP_TAGS:
        t_files = [p for p in paths if f"_{tag}_" in os.path.basename(p)]
        protected.extend(t_files[-5:])
    deletable = [p for p in paths[:-14] if p not in protected]
    for old_path in deletable:
        try:
            os.remove(old_path)
        except OSError:
            log.warning("تعذر حذف النسخة القديمة: %s", old_path)


def backup_db(reason="auto"):
    """نسخة احتياطية متسقة: JSON لقطة كاملة في PostgreSQL، وملف SQLite عبر Backup API محلياً."""
    if POSTGRES_MODE:
        global BACKUP_LAST_ERROR
        last_err = None
        for attempt in (1, 2):
            try:
                out = _pg_backup_json(reason)
                BACKUP_LAST_ERROR = ""
                return out
            except Exception as exc:
                last_err = exc
                log.exception("تعذر إنشاء نسخة PostgreSQL الاحتياطية (محاولة %d/2): %s", attempt, exc)
        # مسار احتياطي مستقل (اتصال مباشر من غير Pool) قبل الاستسلام — V13.9.5
        for attempt in (1, 2):
            try:
                out = _pg_backup_json_direct(reason)
                BACKUP_LAST_ERROR = ""
                return out
            except Exception as exc:
                last_err = exc
                log.exception("فشل المسار الاحتياطي المباشر للنسخة (محاولة %d/2): %s", attempt, exc)
        BACKUP_LAST_ERROR = f"{type(last_err).__name__}: {last_err}"[:200]
        return None
    if not os.path.exists(DB):
        return None
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dest = os.path.join(BACKUP_DIR, f"lamhah_{reason}_{stamp}.sqlite3")
    src_con = sqlite3.connect(DB, timeout=60)
    dst_con = None
    try:
        dst_con = sqlite3.connect(dest, timeout=60)
        src_con.backup(dst_con)
        check = dst_con.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise sqlite3.DatabaseError(f"فشل فحص النسخة الاحتياطية: {check[0] if check else 'no result'}")
        dst_con.close()
        dst_con = None
        if os.path.getsize(dest) <= 0:
            raise sqlite3.DatabaseError("ملف النسخة الاحتياطية فارغ")
        # الاحتفاظ بآخر 14 نسخة كما في الإصدارات السابقة + حماية نسخ التصفير والاستعادة.
        try:
            old_backups = sorted(
                os.path.join(BACKUP_DIR, name)
                for name in os.listdir(BACKUP_DIR)
                if name.startswith("lamhah_") and os.path.isfile(os.path.join(BACKUP_DIR, name))
            )
            _prune_backups(old_backups)
        except Exception:
            log.exception("تعذر تطبيق سياسة الاحتفاظ بالنسخ الاحتياطية")
        log.info("نسخة SQLite احتياطية سليمة (%s): %s", reason, dest)
        return dest
    except Exception as exc:
        if dst_con is not None:
            dst_con.close()
        try:
            if os.path.exists(dest):
                os.remove(dest)
        except OSError:
            pass
        log.exception("تعذر إنشاء نسخة احتياطية موثوقة: %s", exc)
        return None
    finally:
        src_con.close()


def setup_database():
    con = sqlite3.connect(DB, timeout=60)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=60000")
        con.execute("PRAGMA journal_mode=WAL")
        # ---------- الجداول الأساسية (متوافقة مع V4) ----------
        con.execute("""CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER UNIQUE NOT NULL,
            username TEXT,
            full_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            phone TEXT,
            country TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS courses (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
            description TEXT DEFAULT '', created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS lessons (
            id INTEGER PRIMARY KEY AUTOINCREMENT, course_id INTEGER NOT NULL,
            title TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL)""")
        # ملفات الدرس المتعددة: يسمح للدرس الواحد باحتواء فيديوهات وصوت وصور وPDF متعددة.
        con.execute("""CREATE TABLE IF NOT EXISTS lesson_assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lesson_id INTEGER NOT NULL,
            media_type TEXT NOT NULL CHECK(media_type IN ('video','audio','voice','photo','pdf','document')),
            file_id TEXT NOT NULL,
            caption TEXT NOT NULL DEFAULT '',
            file_name TEXT NOT NULL DEFAULT '',
            mime_type TEXT NOT NULL DEFAULT '',
            position INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY(lesson_id) REFERENCES lessons(id) ON DELETE CASCADE
        )""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_lesson_assets_lesson ON lesson_assets(lesson_id, position, id)")
        con.execute("""CREATE TABLE IF NOT EXISTS enrollments (
            id INTEGER PRIMARY KEY AUTOINCREMENT, student_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL, created_at TEXT NOT NULL,
            UNIQUE(student_id, course_id))""")
        # جدولا الاختبارات والنتائج القديمة يبقيان كما هما (أرشيف V4)
        con.execute("""CREATE TABLE IF NOT EXISTS quizzes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, course_id INTEGER,
            question TEXT NOT NULL, options TEXT NOT NULL,
            correct INTEGER NOT NULL, created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS results (
            id INTEGER PRIMARY KEY AUTOINCREMENT, quiz_id INTEGER NOT NULL,
            telegram_id INTEGER NOT NULL, answer INTEGER NOT NULL,
            is_correct INTEGER NOT NULL, created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS certificates (
            id INTEGER PRIMARY KEY AUTOINCREMENT, telegram_id INTEGER NOT NULL,
            course_id INTEGER, code TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS payment_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL,
            amount REAL NOT NULL DEFAULT 0,
            proof_file_id TEXT NOT NULL,
            proof_type TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            reviewed_at TEXT,
            reviewed_by INTEGER)""")
        con.execute("""CREATE TABLE IF NOT EXISTS academy_settings (
            setting_key TEXT PRIMARY KEY, setting_value TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS payment_methods (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            method_key TEXT UNIQUE NOT NULL,
            method_name TEXT NOT NULL,
            payment_details TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL)""")
        # V12.3: الخزنة المحمية وتراخيص تنزيل الدورات
        con.execute("""CREATE TABLE IF NOT EXISTS vault_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT, admin_telegram_id INTEGER NOT NULL,
            action TEXT NOT NULL, target_type TEXT DEFAULT '', target_id INTEGER DEFAULT 0,
            details TEXT DEFAULT '', created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS course_download_policies (
            course_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1,
            price REAL NOT NULL DEFAULT 0, currency TEXT NOT NULL DEFAULT 'YER',
            duration_days INTEGER NOT NULL DEFAULT 7, download_limit INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS course_download_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT, student_id INTEGER NOT NULL,
            telegram_id INTEGER NOT NULL, course_id INTEGER NOT NULL,
            amount REAL NOT NULL, currency TEXT NOT NULL DEFAULT 'YER',
            duration_days INTEGER NOT NULL, download_limit INTEGER NOT NULL,
            payment_reference TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL, reviewed_at TEXT, reviewed_by INTEGER,
            FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE,
            FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE)""")
        con.execute("""CREATE TABLE IF NOT EXISTS course_download_licenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT, student_id INTEGER NOT NULL,
            telegram_id INTEGER NOT NULL, course_id INTEGER NOT NULL,
            starts_at TEXT NOT NULL, expires_at TEXT NOT NULL,
            download_limit INTEGER NOT NULL, downloads_used INTEGER NOT NULL DEFAULT 0,
            active INTEGER NOT NULL DEFAULT 1, request_id INTEGER,
            created_at TEXT NOT NULL,
            UNIQUE(student_id, course_id),
            FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE,
            FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE CASCADE)""")
        _add_cols(con, "course_download_requests", [("payment_proof_file_id", "TEXT DEFAULT ''"), ("payment_proof_type", "TEXT DEFAULT ''")])
        con.execute("CREATE INDEX IF NOT EXISTS idx_dlreq_status ON course_download_requests(status,created_at)")
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_dlreq_one_pending ON course_download_requests(student_id,course_id) WHERE status='pending'")
        con.execute("CREATE INDEX IF NOT EXISTS idx_dllic_student ON course_download_licenses(student_id,course_id,active)")

        # ---------- ترقيات V5 على الجداول القديمة ----------
        _add_cols(con, "students", [
            ("role", "TEXT DEFAULT 'student'"),
            ("is_banned", "INTEGER DEFAULT 0"),
            ("lang", "TEXT DEFAULT 'ar'"),
            ("ref_code", "TEXT"),
            ("referred_by", "INTEGER"),
            ("specialty", "TEXT DEFAULT ''"),
            ("bio", "TEXT DEFAULT ''"),
            # --- ترقيات V5.1: حالات الحساب والصلاحيات واتفاقية النسبة ---
            ("account_state", "TEXT DEFAULT 'active'"),
            ("ban_reason", "TEXT DEFAULT ''"),
            ("ban_until", "TEXT DEFAULT ''"),
            ("banned_by", "INTEGER DEFAULT 0"),
            ("banned_at", "TEXT DEFAULT ''"),
            ("commission_percent", "REAL"),
            ("permissions", "TEXT DEFAULT ''"),
        ])
        _add_cols(con, "courses", [
            ("price", "REAL NOT NULL DEFAULT 0"),
            ("is_published", "INTEGER NOT NULL DEFAULT 1"),
            ("cover_file_id", "TEXT"),
            ("goals", "TEXT DEFAULT ''"),
            ("level", "TEXT DEFAULT 'beginner'"),
            ("start_date", "TEXT DEFAULT ''"),
            ("end_date", "TEXT DEFAULT ''"),
            ("duration_hours", "REAL DEFAULT 0"),
            ("instructor_id", "INTEGER"),
            ("approval", "TEXT DEFAULT 'approved'"),
            ("sub_tier", "INTEGER DEFAULT 0"),
            ("cert_enabled", "INTEGER DEFAULT 1"),
            ("require_exam", "INTEGER DEFAULT 0"),
            ("pass_score", "INTEGER DEFAULT 60"),
            # --- ترقيات V5.1: مقاعد ونافذة تسجيل وأرشفة ---
            ("seats", "INTEGER DEFAULT 0"),
            ("reg_from", "TEXT DEFAULT ''"),
            ("reg_to", "TEXT DEFAULT ''"),
            ("archived", "INTEGER DEFAULT 0"),
        ])
        _add_cols(con, "lessons", [
            ("media_type", "TEXT DEFAULT 'text'"),
            ("file_id", "TEXT"),
            ("caption", "TEXT"),
            ("module_id", "INTEGER"),
            ("position", "INTEGER DEFAULT 0"),
            ("duration_min", "INTEGER DEFAULT 0"),
            ("is_published", "INTEGER DEFAULT 1"),
        ])
        _add_cols(con, "enrollments", [
            ("status", "TEXT DEFAULT 'active'"),
            ("source", "TEXT DEFAULT 'free'"),
        ])
        # V14.6.0: مواد المكتبة النصية الحقيقية — محتوى يُقرأ داخل تيليجرام مباشرة
        _add_cols(con, "library_items", [
            ("content", "TEXT DEFAULT ''"),
        ])
        _add_cols(con, "certificates", [
            ("student_name", "TEXT DEFAULT ''"),
            ("course_title", "TEXT DEFAULT ''"),
            ("grade", "REAL"),
            ("pdf_path", "TEXT"),
            # --- ترقيات V5.1: حالة الشهادة ونوعها وسجل الإلغاء/الإعادة ---
            ("status", "TEXT DEFAULT 'active'"),
            ("kind", "TEXT DEFAULT 'completion'"),
            ("revoked_at", "TEXT DEFAULT ''"),
            ("revoked_by", "INTEGER DEFAULT 0"),
            ("revoke_reason", "TEXT DEFAULT ''"),
            ("reissue_of", "INTEGER DEFAULT 0"),
        ])
        _add_cols(con, "payment_requests", [
            ("kind", "TEXT DEFAULT 'course'"),
            ("plan_id", "INTEGER DEFAULT 0"),
            ("pay_currency", "TEXT DEFAULT ''"),
            ("pay_amount", "REAL DEFAULT 0"),
            ("method_id", "INTEGER DEFAULT 0"),
            ("method_name", "TEXT DEFAULT ''"),
            ("rate", "REAL DEFAULT 0"),
            ("reject_reason", "TEXT DEFAULT ''"),
            # --- ترقيات V5.1: كوبونات الخصم والاسترداد ---
            ("coupon_code", "TEXT DEFAULT ''"),
            ("discount", "REAL DEFAULT 0"),
            ("refund_status", "TEXT DEFAULT ''"),
            ("refunded_at", "TEXT DEFAULT ''"),
            ("refunded_by", "INTEGER DEFAULT 0"),
            # --- V15.1.0: نظام وسائل الدفع الملكي — رقم هاتف المودع ---
            ("payer_phone", "TEXT DEFAULT ''"),
        ])
        _add_cols(con, "payment_methods", [
            ("currencies", "TEXT DEFAULT ''"),
            ("fee_percent", "REAL DEFAULT 0"),
            # --- V15.1.0: نظام وسائل الدفع الملكي ---
            # category: local (محلية) / international (دولية) / crypto (عامة — عملات رقمية)
            # account_holder: اسم صاحب المحفظة/الحساب — account_number: رقم الحساب أو الهاتف
            # network: الشبكة (وسترن يونيون/موني جرام للدولية، TRC20/BEP20... للعملات)
            ("category", "TEXT DEFAULT ''"),
            ("account_holder", "TEXT DEFAULT ''"),
            ("account_number", "TEXT DEFAULT ''"),
            ("network", "TEXT DEFAULT ''"),
        ])
        _add_cols(con, "subscriptions", [
            ("reminded", "INTEGER DEFAULT 0"),
        ])

        # ---------- جداول V5 الجديدة ----------
        con.execute("""CREATE TABLE IF NOT EXISTS course_modules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            position INTEGER DEFAULT 0)""")
        con.execute("""CREATE TABLE IF NOT EXISTS lesson_progress (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            lesson_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL,
            viewed_at TEXT NOT NULL,
            UNIQUE(student_id, lesson_id))""")
        con.execute("""CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            lesson_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(student_id, lesson_id))""")
        con.execute("""CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            rating INTEGER NOT NULL,
            comment TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(course_id, student_id))""")
        con.execute("""CREATE TABLE IF NOT EXISTS sub_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            tier INTEGER NOT NULL,
            price REAL DEFAULT 0,
            duration_days INTEGER DEFAULT 30,
            description TEXT DEFAULT '',
            enabled INTEGER DEFAULT 0)""")
        con.execute("""CREATE TABLE IF NOT EXISTS subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            plan_id INTEGER NOT NULL,
            tier INTEGER DEFAULT 0,
            starts_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            status TEXT DEFAULT 'active',
            reminded INTEGER DEFAULT 0)""")
        con.execute("""CREATE TABLE IF NOT EXISTS wallet_tx (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            amount REAL NOT NULL,
            currency TEXT NOT NULL,
            status TEXT NOT NULL,
            note TEXT DEFAULT '',
            ref TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS referrals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            referrer_id INTEGER NOT NULL,
            invited_telegram_id INTEGER NOT NULL,
            invited_name TEXT DEFAULT '',
            status TEXT DEFAULT 'registered',
            reward_amount REAL DEFAULT 0,
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS exams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER,
            title TEXT NOT NULL,
            duration_minutes INTEGER DEFAULT 0,
            pass_score INTEGER DEFAULT 60,
            max_attempts INTEGER DEFAULT 0,
            is_final INTEGER DEFAULT 0,
            created_by INTEGER,
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS exam_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_id INTEGER NOT NULL,
            qtype TEXT DEFAULT 'mcq',
            question TEXT NOT NULL,
            options TEXT NOT NULL,
            correct INTEGER NOT NULL,
            position INTEGER DEFAULT 0)""")
        con.execute("""CREATE TABLE IF NOT EXISTS exam_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            telegram_id INTEGER NOT NULL,
            score REAL DEFAULT 0,
            total INTEGER DEFAULT 0,
            correct_count INTEGER DEFAULT 0,
            passed INTEGER DEFAULT 0,
            answers TEXT DEFAULT '{}',
            started_at TEXT NOT NULL,
            finished_at TEXT,
            timed_out INTEGER DEFAULT 0)""")
        # V14.2.0: طلبات إعادة الاختبار — لا إعادة إلا بموافقة الإدارة أو دفع الرسوم
        con.execute("""CREATE TABLE IF NOT EXISTS exam_retake_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            exam_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            telegram_id INTEGER NOT NULL,
            status TEXT DEFAULT 'pending',
            used INTEGER DEFAULT 0,
            decided_by INTEGER,
            decided_at TEXT,
            note TEXT DEFAULT '',
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS finance_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            amount REAL NOT NULL,
            currency TEXT NOT NULL,
            ref_type TEXT DEFAULT '',
            ref_id INTEGER DEFAULT 0,
            note TEXT DEFAULT '',
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            instructions TEXT DEFAULT '',
            due_at TEXT DEFAULT '',
            created_by INTEGER,
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS assignment_subs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            assignment_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            text TEXT DEFAULT '',
            submitted_at TEXT NOT NULL,
            grade REAL,
            feedback TEXT DEFAULT '',
            graded_at TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS live_classes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            link TEXT NOT NULL,
            starts_at TEXT DEFAULT '',
            created_by INTEGER,
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS attendance_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            code TEXT NOT NULL,
            opened_by INTEGER NOT NULL,
            opened_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            active INTEGER DEFAULT 1)""")
        con.execute("""CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            UNIQUE(session_id, student_id))""")
        con.execute("""CREATE TABLE IF NOT EXISTS library_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            content TEXT DEFAULT '',
            file_id TEXT NOT NULL,
            file_type TEXT NOT NULL,
            added_by INTEGER,
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS paths (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS path_courses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL,
            position INTEGER DEFAULT 0,
            UNIQUE(path_id, course_id))""")
        con.execute("""CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            telegram_id INTEGER NOT NULL,
            subject TEXT NOT NULL,
            status TEXT DEFAULT 'open',
            created_at TEXT NOT NULL,
            updated_at TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS ticket_msgs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER NOT NULL,
            sender_telegram_id INTEGER NOT NULL,
            sender_role TEXT DEFAULT 'student',
            text TEXT NOT NULL,
            created_at TEXT NOT NULL)""")

        # ---------- جداول V5.1 الجديدة ----------
        con.execute("""CREATE TABLE IF NOT EXISTS admin_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            target TEXT DEFAULT '',
            details TEXT DEFAULT '',
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL,
            kind TEXT DEFAULT 'generic',
            text TEXT DEFAULT '',
            status TEXT DEFAULT 'sent',
            error TEXT DEFAULT '',
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS refunds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id INTEGER NOT NULL,
            telegram_id INTEGER NOT NULL,
            amount REAL NOT NULL DEFAULT 0,
            currency TEXT DEFAULT '',
            reason TEXT DEFAULT '',
            status TEXT DEFAULT 'approved',
            decided_by INTEGER,
            created_at TEXT NOT NULL,
            decided_at TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS coupons (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE NOT NULL,
            percent REAL NOT NULL DEFAULT 10,
            max_uses INTEGER DEFAULT 0,
            used_count INTEGER DEFAULT 0,
            expires_at TEXT DEFAULT '',
            active INTEGER DEFAULT 1,
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS faqs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question TEXT NOT NULL,
            answer TEXT NOT NULL DEFAULT '',
            position INTEGER DEFAULT 0,
            active INTEGER DEFAULT 1,
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS competitions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            question TEXT NOT NULL DEFAULT '',
            options TEXT NOT NULL DEFAULT '',
            correct INTEGER NOT NULL DEFAULT 0,
            prize_text TEXT DEFAULT '',
            starts_at TEXT DEFAULT '',
            ends_at TEXT DEFAULT '',
            status TEXT DEFAULT 'active',
            created_by INTEGER,
            created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS competition_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            competition_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            telegram_id INTEGER NOT NULL,
            answer INTEGER NOT NULL DEFAULT 0,
            is_correct INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            UNIQUE(competition_id, student_id))""")
        # V11.3: ملاحظات شخصية خاصة بكل طالب داخل الدرس
        # لا تظهر الملاحظات للمدربين أو بقية الطلاب.
        con.execute("""CREATE TABLE IF NOT EXISTS lesson_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            lesson_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL,
            note_text TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(student_id, lesson_id))""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_lesson_notes_student ON lesson_notes(student_id, course_id)")

        # --- ترقيات V5.1: أعمدة الاختبارات والتذاكر وتسليمات الواجبات (بعد إنشاء الجداول) ---
        _add_cols(con, "exams", [
            ("shuffle", "INTEGER DEFAULT 0"),
            ("show_answers", "INTEGER DEFAULT 1"),
            ("order_json", "TEXT DEFAULT ''"),
        ])
        _add_cols(con, "exam_attempts", [
            ("order_json", "TEXT DEFAULT ''"),
        ])
        _add_cols(con, "tickets", [
            ("category", "TEXT DEFAULT 'عام'"),
            ("assignee_id", "INTEGER DEFAULT 0"),
            ("first_reply_at", "TEXT DEFAULT ''"),
            ("closed_at", "TEXT DEFAULT ''"),
            ("reopen_count", "INTEGER DEFAULT 0"),
        ])
        _add_cols(con, "assignment_subs", [
            ("file_id", "TEXT DEFAULT ''"),
            ("file_type", "TEXT DEFAULT ''"),
        ])
        # V12.0.9: طرق سحب مكافآت الإحالة ومحادثات مباشرة بين الأعضاء والإدارة.
        con.execute("""CREATE TABLE IF NOT EXISTS referral_payout_methods (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            provider_name TEXT NOT NULL,
            account_holder TEXT NOT NULL DEFAULT '',
            account_identifier TEXT NOT NULL,
            phone_number TEXT DEFAULT '',
            extra_details TEXT DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL)""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_ref_payout_student ON referral_payout_methods(student_id,is_active)")
        con.execute("""CREATE TABLE IF NOT EXISTS academy_chat_threads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            subject TEXT DEFAULT 'محادثة الإدارة',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            last_sender_role TEXT DEFAULT 'user')""")
        con.execute("""CREATE TABLE IF NOT EXISTS academy_chat_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id INTEGER NOT NULL,
            sender_telegram_id INTEGER NOT NULL,
            sender_role TEXT NOT NULL,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL,
            read_at TEXT DEFAULT '',
            FOREIGN KEY(thread_id) REFERENCES academy_chat_threads(id) ON DELETE CASCADE)""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_academy_chat_threads_status ON academy_chat_threads(status,updated_at)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_academy_chat_messages_thread ON academy_chat_messages(thread_id,id)")
        _add_cols(con, "attendance_sessions", [("live_class_id", "INTEGER DEFAULT 0")])

        con.execute("CREATE INDEX IF NOT EXISTS idx_notifications_tg ON notifications(telegram_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_adminlog_created ON admin_log(created_at)")

        # فهارس للأداء
        con.execute("CREATE INDEX IF NOT EXISTS idx_payment_status ON payment_requests(status)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_lessons_course ON lessons(course_id)")
        _add_cols(con, "lesson_progress", [("completed_at", "TEXT DEFAULT NULL")])
        con.execute("CREATE INDEX IF NOT EXISTS idx_progress_course ON lesson_progress(course_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_progress_completed ON lesson_progress(student_id,course_id,completed_at)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_enroll_student ON enrollments(student_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_wallet_student ON wallet_tx(student_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_attempts_exam ON exam_attempts(exam_id)")
        # الفهارس الحارقة (V14.0.0): أعلى الفلاتر تكراراً في اللوحات — استجابة فورية مع النمو
        con.execute("CREATE INDEX IF NOT EXISTS idx_enroll_course_status ON enrollments(course_id,status)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_enroll_student_course ON enrollments(student_id,course_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_certs_tg_course ON certificates(telegram_id,course_id,status)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_payreq_tg_status ON payment_requests(telegram_id,status)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_payreq_refund ON payment_requests(refund_status)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_attempts_student ON exam_attempts(student_id,exam_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_retake_exam_stu ON exam_retake_requests(exam_id,student_id,status)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_students_refcode ON students(ref_code)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_students_role ON students(role)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_wallet_status_kind ON wallet_tx(status,kind)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_tickets_tg ON tickets(telegram_id,status)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_attendance_session ON attendance(session_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_modules_course ON course_modules(course_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_courses_pub ON courses(is_published,approval)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_assignments_course ON assignments(course_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_asub_assignment ON assignment_subs(assignment_id,student_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_finance_created ON finance_log(created_at)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_reviews_course ON reviews(course_id)")
        # V15.0.0 — الفهارس الناقصة المكتشفة في التدقيق الملكي (مسارات ساخنة بلا فهرس)
        # كل فهرس بشفاء ذاتي: جدول قد يُنشأ لاحقاً بترحيلات V12 — يكتمل الفهرس في الإقلاع التالي.
        for _idx_stmt in (
            "CREATE INDEX IF NOT EXISTS idx_examq_exam ON exam_questions(exam_id,position)",
            "CREATE INDEX IF NOT EXISTS idx_referrals_referrer ON referrals(referrer_id,status)",
            "CREATE INDEX IF NOT EXISTS idx_subs_student ON subscriptions(student_id,status)",
            "CREATE INDEX IF NOT EXISTS idx_notifications_created ON notifications(created_at)",
            "CREATE INDEX IF NOT EXISTS idx_v12audit_created ON v12_audit_events(created_at)",
            "CREATE INDEX IF NOT EXISTS idx_atts_sessions_course ON attendance_sessions(course_id,active)",
            "CREATE INDEX IF NOT EXISTS idx_chat_threads_student ON academy_chat_threads(student_id)",
            "CREATE INDEX IF NOT EXISTS idx_tickets_student ON tickets(student_id,status)",
            "CREATE INDEX IF NOT EXISTS idx_certs_created ON certificates(created_at)",
        ):
            try:
                con.execute(_idx_stmt)
            except Exception as _exc:
                log.warning("فهرس V15.0.0 مؤجل (جدول لم يُنشأ بعد): %s", _exc)
        # حزام أمان البدء الذري: محاولة مفتوحة واحدة فقط لكل طالب/اختبار
        try:
            con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_attempts_open ON exam_attempts(exam_id,student_id) WHERE finished_at IS NULL")
        except Exception:
            pass  # بيانات قديمة بها مكرر؟ الفهارس الأخرى تكفي والمعاملة الذرية تمنع الجديد

        # ---------- الإعدادات الافتراضية (مع الحفاظ على قيم V4) ----------
        legacy = con.execute("SELECT setting_value FROM academy_settings WHERE setting_key='currency_code'").fetchone()
        pricing = legacy["setting_value"] if legacy else "USD"
        defaults = {
            "pricing_currency": pricing,
            "reward_percent": "10",
            "reward_hold_days": "3",
            "min_withdraw": "10",
            "instructor_share": "50",
            "bot_name": DEFAULT_BOT_NAME,
            "support_handle": str(ADMIN_ID),
            "welcome_text": "أهلاً بك مجدداً يا {name} 🎓\nتقدمك محفوظ، واخترت ننتظرك من «✨📚 استكشف الدورات».",
            "attendance_cert_min": "70",
            "exam_show_answers": "1",
            "exam_retake_fee": "0",
            "retake_referral_enabled": "1",
            "retake_referral_target": "10",
        }
        for k, v in defaults.items():
            con.execute("INSERT OR IGNORE INTO academy_settings(setting_key,setting_value) VALUES(?,?)", (k, v))
        con.execute("INSERT OR IGNORE INTO academy_settings(setting_key,setting_value) VALUES('currency_code','YER')")
        con.execute("INSERT OR IGNORE INTO academy_settings(setting_key,setting_value) VALUES('currency_name','ريال يمني')")

        # وسائل الدفع الافتراضية
        stamp = now()
        for key, name in DEFAULT_METHODS:
            con.execute("""INSERT OR IGNORE INTO payment_methods
                (method_key,method_name,payment_details,enabled,updated_at) VALUES(?,?,'',0,?)""",
                       (key, name, stamp))

        # لا ننشئ باقات عضوية وهمية تلقائياً. تنشئ الإدارة باقاتها الفعلية فقط.
        # تبقى أي خطط قديمة في قاعدة البيانات دون حذف، ويمكن للإدارة تعديلها أو تعطيلها.

        # ترحيل حالة الحساب للطلاب القدامى (من عمود is_banned القديم — مرة واحدة لكل صف)
        con.execute("""UPDATE students SET account_state='banned'
            WHERE is_banned=1 AND (account_state IS NULL OR account_state='' OR account_state='active')""")

        # ترميز إحالة لكل طالب قديم بلا كود
        rows = con.execute("SELECT id FROM students WHERE ref_code IS NULL OR ref_code=''").fetchall()
        for r in rows:
            while True:
                code = "LMH" + "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=6))
                if not con.execute("SELECT 1 FROM students WHERE ref_code=?", (code,)).fetchone():
                    break
            con.execute("UPDATE students SET ref_code=? WHERE id=?", (code, r["id"]))

        # ترحيل اختبارات V4 القديمة إلى نظام الاختبارات الجديد (مرة واحدة)
        migrated = con.execute("SELECT setting_value FROM academy_settings WHERE setting_key='m5_legacy_quiz'").fetchone()
        if not migrated:
            legacy_qs = con.execute("SELECT * FROM quizzes WHERE course_id IS NOT NULL").fetchall()
            by_course = {}
            for row in legacy_qs:
                by_course.setdefault(row["course_id"], []).append(row)
            for cid, qrows in by_course.items():
                cur = con.execute("""INSERT INTO exams(course_id,title,duration_minutes,pass_score,max_attempts,is_final,created_by,created_at)
                    VALUES(?,?,0,60,0,0,NULL,?)""", (cid, "اختبار الدورة (مستورد من V4)", stamp))
                eid = cur.lastrowid
                for i, row in enumerate(qrows):
                    con.execute("""INSERT INTO exam_questions(exam_id,qtype,question,options,correct,position)
                        VALUES(?,?,?,?,?,?)""", (eid, "mcq", row["question"], row["options"], row["correct"], i))
            con.execute("INSERT INTO academy_settings(setting_key,setting_value) VALUES('m5_legacy_quiz','1')")
        con.commit()
    finally:
        con.close()

# ---------------------------------------------------------------------
# الإعدادات والعملات
# ---------------------------------------------------------------------
_SETTINGS_CACHE = {}          # key -> (expire_ts, value)
_SETTINGS_TTL = 30            # ثوانٍ — الإعدادات شبه ثابتة وقابلة للتخزين المؤقت بأمان


def get_setting(key, default=""):
    now_ts = time.time()
    hit = _SETTINGS_CACHE.get(key)
    if hit and hit[0] > now_ts:
        return hit[1]
    row = q("SELECT setting_value FROM academy_settings WHERE setting_key=?", (key,), "one")
    value = row["setting_value"] if row else default
    _SETTINGS_CACHE[key] = (now_ts + _SETTINGS_TTL, value)
    return value


def set_setting(key, value):
    q("""INSERT INTO academy_settings(setting_key,setting_value) VALUES(?,?)
         ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value""",
      (key, str(value)))
    _SETTINGS_CACHE.pop(key, None)  # إبطال فوري للكاش عند أي كتابة


def pricing_currency():
    return get_setting("pricing_currency", "USD") or "USD"


def currency_display(code):
    return f"{CURRENCIES.get(code, code)} ({code})"


def fmt_amt(v):
    try:
        v = float(v)
    except Exception:
        return str(v)
    if abs(v - round(v)) < 0.005:
        return str(int(round(v)))
    return f"{v:.2f}"


def money(value, code=None):
    code = code or pricing_currency()
    return f"{fmt_amt(value)} {CURRENCIES.get(code, code)}"


def convert(amount, src, dst):
    """التحويل عبر أسعار الصرف التي يحددها المدير. يرجع (rate|None, value|None)."""
    if src == dst:
        return 1.0, amount
    r = get_setting(f"rate_{src}_{dst}")
    if r:
        try:
            rate = float(r)
            if rate > 0:
                return rate, amount * rate
        except Exception:
            pass
    r2 = get_setting(f"rate_{dst}_{src}")
    if r2:
        try:
            rate = float(r2)
            if rate > 0:
                return round(1.0 / rate, 6), round(amount / rate, 2)
        except Exception:
            pass
    return None, None

# ---------------------------------------------------------------------
# المستخدمون والأدوار
# ---------------------------------------------------------------------
def get_student(uid):
    """صف الطالب — كاش 1.5 ثانية يمنع تكرار نفس الاستعلام عدة مرات في ضغطة
    واحدة؛ وأي كتابة على students عبر q()/tx() تفريغ الكاش تلقائياً."""
    try:
        key = int(uid)
    except (TypeError, ValueError):
        return q("SELECT * FROM students WHERE telegram_id=?", (uid,), "one")
    now_t = _time.time()
    hit = _STU_CACHE.get(key)
    if hit is not None and (now_t - hit[1]) < _STU_CACHE_TTL:
        return hit[0]
    row = q("SELECT * FROM students WHERE telegram_id=?", (key,), "one")
    if row is not None:
        _STU_CACHE[key] = (row, now_t)
    else:
        _STU_CACHE.pop(key, None)
    return row


def student_by_id(sid):
    return q("SELECT * FROM students WHERE id=?", (sid,), "one")


def role_of(uid):
    """دور الحساب — كاش 5 ثوانٍ: الضغطة الواحدة كانت تستدعيه 4-6 مرات عبر
    is_admin/can_teach/can؛ كل استدعاء كان استعلام قاعدة كاملاً."""
    try:
        key = int(uid)
    except (TypeError, ValueError):
        return "guest"
    if key == ADMIN_ID:
        return "admin"
    now_t = _time.time()
    hit = _ROLE_CACHE.get(key)
    if hit is not None and (now_t - hit[1]) < _ROLE_CACHE_TTL:
        return hit[0]
    s = get_student(key)
    role = "guest" if not s else (s["role"] or "student")
    _ROLE_CACHE[key] = (role, now_t)
    return role


def is_admin(uid):
    return role_of(uid) == "admin"


def can_teach(uid):
    return role_of(uid) in ("admin", "instructor")


def is_banned(uid):
    """فحص الحظر مع استثناء هوية المدير الأساسية وحسابات الإدارة."""
    # قد يوجد صف طالب قديم/مكرر مرتبط بنفس Telegram ID الخاص بالمدير.
    # صلاحية المدير تُحسم بالهوية، لذلك لا يجوز أن يحجبها حقل الحظر في ذلك الصف.
    try:
        if int(uid) == int(ADMIN_ID):
            return False
    except (TypeError, ValueError):
        pass
    s = get_student(uid)
    if s and (s["role"] or "").strip().lower() == "admin":
        return False
    if not s:
        return False
    st = s["account_state"] or ("banned" if s["is_banned"] else "active")
    if st == "banned":
        return True
    if st == "suspended":
        until = s["ban_until"]
        if until:
            u = parse_ts(until)
            if u and datetime.now() > u:
                q("""UPDATE students SET account_state='active', is_banned=0, ban_until='',
                     ban_reason='' WHERE id=?""", (s["id"],))
                return False
        return True
    return bool(s["is_banned"])


def ensure_ref_code(s):
    if s["ref_code"]:
        return s["ref_code"]
    while True:
        code = "LMH" + "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=6))
        if not q("SELECT 1 FROM students WHERE ref_code=?", (code,), "one"):
            break
    q("UPDATE students SET ref_code=? WHERE id=?", (code, s["id"]))
    return code


def register_student(u, name, phone, country, referred_by=None):
    """تسجيل طالب؛ هوية الإدارة محمية ولا تُنشأ لها سجلات طلاب مطلقاً."""
    if is_admin(u.id):
        raise PermissionError("حساب الإدارة لا يمكن تسجيله كطالب.")
    with tx() as con:
        con.execute("""INSERT INTO students(telegram_id,username,full_name,created_at,phone,country)
            VALUES(?,?,?,?,?,?)
            ON CONFLICT(telegram_id) DO UPDATE SET
            username=excluded.username, full_name=excluded.full_name,
            phone=excluded.phone, country=excluded.country""",
                    (u.id, u.username, name, now(), phone, country))
        row = con.execute("SELECT * FROM students WHERE telegram_id=?", (u.id,)).fetchone()
        if not row["ref_code"]:
            while True:
                code = "LMH" + "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=6))
                if not con.execute("SELECT 1 FROM students WHERE ref_code=?", (code,)).fetchone():
                    break
            con.execute("UPDATE students SET ref_code=? WHERE id=?", (code, row["id"]))
        if referred_by and not row["referred_by"] and referred_by != row["id"]:
            con.execute("UPDATE students SET referred_by=? WHERE id=?", (referred_by, row["id"]))
            con.execute("""INSERT INTO referrals(referrer_id,invited_telegram_id,invited_name,status,created_at)
                VALUES(?,?,?,?,?)""", (referred_by, u.id, name, "registered", now()))
            row = con.execute("SELECT * FROM students WHERE id=?", (row["id"],)).fetchone()
        return row

# ---------------------------------------------------------------------
# الدورات والدروس والتقدم
# ---------------------------------------------------------------------
def course_by_id(cid):
    return q("SELECT * FROM courses WHERE id=?", (cid,), "one")


def courses_published():
    return q("""SELECT * FROM courses WHERE is_published=1 AND approval='approved'
             AND COALESCE(archived,0)=0 ORDER BY id DESC LIMIT 500""", fetch="all")


def courses_all():
    return q("SELECT * FROM courses ORDER BY id DESC", fetch="all")


def modules_of(cid):
    return q("SELECT * FROM course_modules WHERE course_id=? ORDER BY position,id", (cid,), "all")


def lessons_ordered(cid, include_hidden=False):
    """دروس الدورة بالترتيب؛ افتراضياً المنشورة فقط (وجهة الطالب)."""
    if include_hidden:
        return q("""SELECT l.* FROM lessons l
            LEFT JOIN course_modules m ON m.id=l.module_id
            WHERE l.course_id=?
            ORDER BY COALESCE(m.position,9999), COALESCE(l.position,9999), l.id""", (cid,), "all")
    return q("""SELECT l.* FROM lessons l
        LEFT JOIN course_modules m ON m.id=l.module_id
        WHERE l.course_id=? AND COALESCE(l.is_published,1)=1
        ORDER BY COALESCE(m.position,9999), COALESCE(l.position,9999), l.id""", (cid,), "all")

def lesson_assets_of(lesson_id):
    """ترجع جميع مرفقات الدرس بالترتيب، مع دعم الدروس القديمة ذات المرفق الواحد."""
    rows = q("SELECT * FROM lesson_assets WHERE lesson_id=? ORDER BY position,id", (lesson_id,), "all")
    if rows:
        return rows
    legacy = q("SELECT media_type,file_id,caption FROM lessons WHERE id=?", (lesson_id,), "one")
    if legacy and legacy["file_id"]:
        mt = legacy["media_type"] or "document"
        if mt == "document":
            mt = "pdf" if (legacy["caption"] or "").lower().find(".pdf") >= 0 else "document"
        return [{"media_type": mt, "file_id": legacy["file_id"],
                 "caption": legacy["caption"] or "", "file_name": "", "mime_type": ""}]
    return []


def lessons_count(cid, include_hidden=False):
    if include_hidden:
        return q("SELECT COUNT(*) FROM lessons WHERE course_id=?", (cid,), "one")[0]
    return q("SELECT COUNT(*) FROM lessons WHERE course_id=? AND COALESCE(is_published,1)=1",
             (cid,), "one")[0]


def next_lesson_position(cid):
    row = q("SELECT COALESCE(MAX(position),0)+1 AS p FROM lessons WHERE course_id=?", (cid,), "one")
    return row["p"]


def next_module_position(cid):
    row = q("SELECT COALESCE(MAX(position),0)+1 AS p FROM course_modules WHERE course_id=?", (cid,), "one")
    return row["p"]


def is_enrolled(sid, cid):
    return bool(q("SELECT 1 FROM enrollments WHERE student_id=? AND course_id=? AND status='active'",
                  (sid, cid), "one"))


def enroll_student(sid, cid, source, con=None):
    _sql = """INSERT INTO enrollments(student_id,course_id,created_at,status,source)
        VALUES(?,?,?,?,?)
        ON CONFLICT(student_id,course_id) DO UPDATE SET
        status='active', source=excluded.source"""
    _args = (sid, cid, now(), "active", source)
    if con is not None:
        con.execute(_sql, _args)
    else:
        q(_sql, _args)


def course_progress(sid, cid):
    """يحسب الإكمال من الدروس المنشورة فعلياً في الدورة فقط، مع تجاهل سجلات التقدم اليتيمة/المكررة."""
    total_row = q("SELECT COUNT(*) AS c FROM lessons WHERE course_id=? AND COALESCE(is_published,1)=1", (cid,), "one")
    total = int(total_row["c"] or 0)
    if total <= 0:
        return 0, 0, 0
    done_row = q("""SELECT COUNT(DISTINCT l.id) AS c
                    FROM lessons l
                    JOIN lesson_progress p ON p.lesson_id=l.id AND p.course_id=l.course_id
                    WHERE l.course_id=? AND COALESCE(l.is_published,1)=1
                    AND p.student_id=? AND p.completed_at IS NOT NULL""",
                 (cid, sid), "one")
    completed = min(int(done_row["c"] or 0), total)
    return completed, total, min(100, int(completed * 100 / total))


def course_progress_bulk(sid, course_ids):
    """V14.8.0 — علاج N+1: تقدم كل دورات الطالب في استعلام واحد بدل استعلامين
    لكل دورة (كانت شاشة «دوراتي» بصاحب 15 دورة تدفع 31 رحلة شبكة متتالية).
    يعيد {course_id: (done, total, pct)} بنفس دلالات course_progress تماماً."""
    result = {}
    ids = [int(c) for c in (course_ids or [])]
    if not ids:
        return result
    marks = ",".join("?" for _ in ids)
    rows = q(f"""SELECT l.course_id AS cid, COUNT(*) AS total,
                 SUM(CASE WHEN p.completed_at IS NOT NULL THEN 1 ELSE 0 END) AS done
                 FROM lessons l
                 LEFT JOIN lesson_progress p ON p.lesson_id=l.id AND p.course_id=l.course_id AND p.student_id=?
                 WHERE l.course_id IN ({marks}) AND COALESCE(l.is_published,1)=1
                 GROUP BY l.course_id""", (sid, *ids), "all")
    for r in rows:
        total = int(r["total"] or 0)
        done = min(int(r["done"] or 0), total)
        result[int(r["cid"])] = (done, total, min(100, int(done * 100 / total)) if total else 0)
    return result


def mark_lesson_viewed(sid, lesson):
    q("""INSERT OR IGNORE INTO lesson_progress(student_id,lesson_id,course_id,viewed_at)
        VALUES(?,?,?,?)""", (sid, lesson["id"], lesson["course_id"], now()))


def mark_lesson_completed(sid, lesson):
    """تسجيل الإكمال بطلب صريح من الطالب بعد عرض محتوى الدرس."""
    mark_lesson_viewed(sid, lesson)
    q("UPDATE lesson_progress SET completed_at=COALESCE(completed_at,?) WHERE student_id=? AND lesson_id=? AND course_id=?",
      (now(), sid, lesson["id"], lesson["course_id"]))


def course_rating(cid):
    row = q("SELECT AVG(rating) AS a, COUNT(*) AS c FROM reviews WHERE course_id=?", (cid,), "one")
    avg = round(row["a"], 1) if row["a"] else 0
    return avg, row["c"]


def instructor_name(course):
    if course["instructor_id"]:
        s = student_by_id(course["instructor_id"])
        if s:
            return s["full_name"]
    return get_setting("bot_name", DEFAULT_BOT_NAME)

# ---------------------------------------------------------------------
# الاشتراكات
# ---------------------------------------------------------------------
def active_sub(sid):
    return q("""SELECT * FROM subscriptions WHERE student_id=? AND status='active'
             AND expires_at>? ORDER BY expires_at DESC LIMIT 1""", (sid, now()), "one")


def sub_covers(course, sub):
    if not sub or not course["sub_tier"]:
        return False
    return (sub["tier"] or 0) >= course["sub_tier"]


def sync_subscription_enrollments(sid, tier=None):
    """مزامنة استحقاقات الاشتراك دون المساس بالالتحاق المدفوع أو اليدوي."""
    current = q("SELECT COALESCE(MAX(tier),0) AS tier FROM subscriptions WHERE student_id=? AND status='active' AND expires_at>?",
                (sid, now()), "one")
    effective_tier = int((current or {}).get("tier", 0) or 0)
    eligible = {int(r["id"]) for r in q("SELECT id FROM courses WHERE sub_tier>0 AND sub_tier<=? AND is_published=1 AND approval='approved'", (effective_tier,), "all")}
    existing = q("SELECT course_id FROM enrollments WHERE student_id=? AND source='subscription'", (sid,), "all")
    for row in existing:
        cid = int(row["course_id"])
        if cid not in eligible:
            q("UPDATE enrollments SET status='expired' WHERE student_id=? AND course_id=? AND source='subscription'", (sid, cid))
    for cid in eligible:
        q("""INSERT INTO enrollments(student_id,course_id,created_at,status,source)
            VALUES(?,?,?,?,?) ON CONFLICT(student_id,course_id) DO UPDATE SET
            status=CASE WHEN enrollments.source='subscription' THEN 'active' ELSE enrollments.status END,
            source=enrollments.source""", (sid, cid, now(), "active", "subscription"))


def expire_subscription_enrollments(sid):
    """لا تُسقط وصولاً ما زال مستحقاً من اشتراك آخر أو شراء مستقل."""
    sync_subscription_enrollments(sid)

# ---------------------------------------------------------------------
# المحفظة والمالية
# ---------------------------------------------------------------------
def wallet_add(sid, kind, amount, status, note="", ref="", currency=None, con=None):
    """V15.0.0 — يعيد معرف الحركة (lastrowid) دائماً: كان يعيد None فتنهار
    أزرار اعتماد/رفض سحب الإحالة (wd:None) ولا يستطيع أصحاب القرار فعل أي شيء."""
    amount = round(float(amount), 2)  # M14: تقريب نقدي عند الكتابة لا عند العرض فقط
    _sql = """INSERT INTO wallet_tx(student_id,kind,amount,currency,status,note,ref,created_at)
        VALUES(?,?,?,?,?,?,?,?)"""
    _args = (sid, kind, amount, currency or pricing_currency(), status, note, ref, now())
    if con is not None:
        return con.execute(_sql, _args).lastrowid
    return q(_sql, _args)


class _CouponExhausted(Exception):
    """V15.0.0: كوبون الخصم استُنفد عند الاعتماد — تُجهض المعاملة المالية كلها."""


def wallet_summary(sid):
    """ملخص المحفظة — التوافق المزدوج (V15.0.1): كان الاستعلام يستخدم
    ROUND(SUM(amount),2) وأعمدة amount في PostgreSQL من نوع DOUBLE PRECISION،
    وPostgreSQL لا يملك round(double precision, integer) — فكان الملف الشخصي
    للطالب والمحفظة وشاشة السحب تفشل جميعها على Supabase وتعمل محلياً على SQLite.
    التقريب الآن في بايثون بنفس الدلالة السابقة تماماً ويعمل على القاعدتين."""
    cur = pricing_currency()
    pos = q("""SELECT COALESCE(SUM(amount),0) AS s FROM wallet_tx
             WHERE student_id=? AND status='available' AND kind IN ('reward','due','adjust')""",
            (sid,), "one")["s"]
    pending = q("""SELECT COALESCE(SUM(amount),0) AS s FROM wallet_tx
                 WHERE student_id=? AND status='pending' AND kind IN ('reward','due','adjust')""",
                (sid,), "one")["s"]
    held = q("""SELECT COALESCE(SUM(amount),0) AS s FROM wallet_tx
              WHERE student_id=? AND kind='withdrawal' AND status IN ('paid','requested')""",
             (sid,), "one")["s"]
    pos, pending, held = round(float(pos or 0), 2), round(float(pending or 0), 2), round(float(held or 0), 2)
    return round(pos - held, 2), round(pending, 2), cur


def finance_log(kind, amount, currency, ref_type="", ref_id=0, note="", con=None):
    _sql = """INSERT INTO finance_log(kind,amount,currency,ref_type,ref_id,note,created_at)
        VALUES(?,?,?,?,?,?,?)"""
    _args = (kind, amount, currency, ref_type, ref_id, note, now())
    if con is not None:
        con.execute(_sql, _args)
    else:
        q(_sql, _args)

# ---------------------------------------------------------------------
# أدوات مساعدة عامة
# ---------------------------------------------------------------------
def gen_unique_code(prefix):
    while True:
        code = prefix + "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=7))
        if not q("SELECT 1 FROM certificates WHERE code=?", (code,), "one"):
            return code


async def notify(bot, uid, text, kb=None, kind="generic", dedup_minutes=0):
    """إرسال إشعار مع تسجيل حالة الإرسال في قاعدة البيانات (نظام إشعارات موحد).
    البطاقات الملكية (EliteHTML) تُرسل HTML تلقائياً مع سقوط آمن لنص عادي.
    dedup_minutes: إن أعطيت، لن يُعاد إرسال نفس (النوع+النص) لنفس الطالب خلال المدة."""
    try:
        if dedup_minutes > 0:
            recent = q("""SELECT 1 FROM notifications WHERE telegram_id=? AND kind=? AND text=?
                         AND status='sent' AND created_at>?""",
                       (uid, kind, text[:300], ts_minus(minutes=dedup_minutes)), "one")
            if recent:
                return None
        pm = ParseMode.HTML if isinstance(text, EliteHTML) else None
        text, pm = _ensure_sendable(text, pm)  # حارس الرموز — يعمل على كل رسالة (V14.5.0)
        import telegram.error as _terr
        status, err = "sent", ""
        m = None
        # V15.0.0 — حظر الإغراق يُنتظر ويُعاد مرة واحدة (كان يفشل الإشعار بصمت)
        for _attempt in (1, 2):
            try:
                try:
                    m = await bot.send_message(chat_id=uid, text=text, reply_markup=kb, parse_mode=pm)
                except Exception:
                    if pm:
                        m = await bot.send_message(chat_id=uid, text=text, reply_markup=kb)
                    else:
                        raise
                break
            except _terr.RetryAfter as exc:
                if _attempt == 1:
                    await asyncio.sleep(min(float(getattr(exc, "retry_after", 3) or 3) + 0.5, 35.0))
                    continue
                status, err = "failed", f"RetryAfter {exc}"[:300]
                log.warning("تعذر الإرسال إلى %s بعد انتظار الحظر: %s", uid, exc)
            except Exception as exc:
                status, err = "failed", str(exc)[:300]
                log.warning("تعذر الإرسال إلى %s: %s", uid, exc)
                break
        try:
            q("""INSERT INTO notifications(telegram_id,kind,text,status,error,created_at)
                VALUES(?,?,?,?,?,?)""", (uid, kind, text[:300], status, err, now()))
        except Exception:
            pass
        return m
    except Exception as exc:
        log.warning("خطأ غير متوقع في notify: %s", exc)
        return None


def notify_staff_ids(key=""):
    """المدير + المشرفون الحاصلون على صلاحية محددة."""
    ids = admin_ids()
    if key:
        for r in q("SELECT telegram_id, permissions FROM students WHERE role='supervisor'", fetch="all"):
            perms = (r["permissions"] or "").split(",")
            if key in perms and r["telegram_id"] not in ids:
                ids.append(r["telegram_id"])
    return ids


async def notify_staff(bot, text, kb=None, key=""):
    for uid in notify_staff_ids(key):
        await notify(bot, uid, text, kb)


def admin_ids():
    ids = [ADMIN_ID]
    for r in q("SELECT telegram_id FROM students WHERE role='admin'", fetch="all"):
        if r["telegram_id"] not in ids:
            ids.append(r["telegram_id"])
    return ids


async def notify_admins(bot, text, kb=None):
    for uid in admin_ids():
        await notify(bot, uid, text, kb)


async def broadcast_all(bot, text, kb=None, audience="students", failed_out=None):
    """بث الإشعارات بقاعدة العزل الذهبية (V14.5.0 — لا اختلاط إشعارات أبداً):
    * audience="students" (الافتراضي): الإشعار يصل **للطلاب فقط** (role='student').
      لا يصل لحساب الإدارة ولا للمدرب ولا للمشرف ولا لحساب قيد الاعتماد —
      فمثل إشعار دورة جديدة لن يصل المدرب الذي كان طالباً أبداً.
    * audience="all": للإعلان العام الذي يرسله المدير صراحةً — **لجميع مستخدمي
      الأكاديمية بلا استثناء** (V14.7.0): طلاباً ومدربين ومشرفين وحساب الإدارة
      نفسه، فالمدير عضو في الأكاديمية ويستلم نسخته فوراً كإثبات وصول حقيقي.
      (كان يُستثنى المدير والمشرفون فتبدو النتيجة «صفر مرسل» بعد التصفير.)
    V14.8.0 — حصانة من الحظر المؤقت: عند Flood Control (RetryAfter) ينتظر البث
    المدة التي تطلبها تيليجرام ثم يعيد المحاولة مرة واحدة بدل تخطي المستلم
    بصمت، ويوثّق المعرّفات التي تعذر وصولها في failed_out إن مُمرّرت — فيصبح
    تقرير المدير صادقاً بالأسماء لا تقديرات."""
    import telegram.error as _terr
    if audience == "all":
        # V15.0.0 — «الجميع» يعني كل الحيّين: المحظورون والهويات المجهّلة مستثنون
        rows = q("SELECT DISTINCT telegram_id FROM students "
                 "WHERE telegram_id IS NOT NULL AND telegram_id > 0 "
                 "AND COALESCE(account_state,'active') NOT IN ('banned','deleted')", fetch="all")
    else:
        rows = q("SELECT DISTINCT telegram_id FROM students "
                 "WHERE role='student' AND telegram_id IS NOT NULL AND telegram_id > 0", fetch="all")
    sent = failed = 0
    pm = ParseMode.HTML if isinstance(text, EliteHTML) else None
    text, pm = _ensure_sendable(text, pm)  # حارس الرموز — على كل رسالة (V14.5.0)
    for r in rows:
        uid_t = r["telegram_id"]
        delivered = False
        for attempt in (1, 2):
            try:
                try:
                    await bot.send_message(chat_id=uid_t, text=text, reply_markup=kb, parse_mode=pm)
                except Exception:
                    if pm:
                        await bot.send_message(chat_id=uid_t, text=text, reply_markup=kb)
                    else:
                        raise
                delivered = True
                break
            except _terr.RetryAfter as exc:
                # حظر مؤقت من تيليجرام: نحترم المدة المطلوبة ونعد المحاولة مرة واحدة
                if attempt == 1:
                    await asyncio.sleep(min(float(getattr(exc, "retry_after", 3) or 3) + 0.5, 35.0))
                    continue
                log.warning("تعذر البث إلى %s بعد انتظار حظر الإغراق: %s", uid_t, exc)
            except Exception:
                break
        if delivered:
            sent += 1
            await asyncio.sleep(0.05)
        else:
            failed += 1
            if isinstance(failed_out, list):
                try:
                    failed_out.append(uid_t)
                except Exception:
                    pass
    return sent, failed


def bot_username(context):
    return (context.bot_data.get("bot_username") if context and hasattr(context, "bot_data") else None) \
        or get_setting("bot_username", "")


def clear_pseudo(context):
    """مسح كل حالات شبه المحادثة المعلقة."""
    ud = context.user_data
    keys = [k for k in list(ud.keys()) if isinstance(k, str) and k.startswith("ps:")]
    for k in keys:
        ud.pop(k, None)
    return len(keys)
# =====================================================================
#  واجهات مشتركة: بطاقات الدورات، عارض الدروس، الشهادات PDF، المساعد الذكي
# =====================================================================
TG_LIMIT = 4000

# هوية بصرية موحدة لبطاقات لمحة — متوافقة مع Telegram دون Parse Mode.
ELITE_BRAND = "👑 أكاديمية لمحة التعليمية 👑"
ELITE_RULE = "━━━━━━━━━━━━━━━━━━━━"
ELITE_THIN_RULE = "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄"
BRAND_LOGO_PATH = os.path.join(APP_ROOT, "assets", "lamhah_official_logo.jpg")


class EliteHTML(str):
    """بطاقة HTML فاخرة — نقاط الإرسال المركزية (lux_screen/send_branded_panel/swap/send_long)
    تكتشفها تلقائياً وترسلها بصيغة ParseMode.HTML دون تعديل مواضع الاستدعاء.
    V14.5.0: الدمج والقص يحافظان على الهوية — أي بطاقة تُدمج بنص آخر (+ أو [:قيص])
    تبقى بطاقة فاخرة تُرسل HTML، فلا يظهر أي رمز برمجي مهما كان تركيب الرسالة."""
    def __new__(cls, text, banner_title="", banner_subtitle=""):
        obj = super().__new__(cls, text)
        obj.banner_title = banner_title
        obj.banner_subtitle = banner_subtitle
        return obj

    def _keep(self, value):
        return EliteHTML(str(value), self.banner_title, self.banner_subtitle)

    def __add__(self, other):
        return self._keep(str.__add__(self, str(other)))

    def __radd__(self, other):
        return self._keep(str(other) + str.__str__(self))

    def __getitem__(self, item):
        return self._keep(str.__getitem__(self, item))


# إيموجي الهوية الفاخرة الرسمية (V14.1.0) — لكل سياق شارة ذهبية خاصة
ELITE_EMOJI = {
    "crown": "👑", "star": "✨", "book": "📖", "grad": "🎓", "medal": "🏅",
    "gem": "💎", "target": "🎯", "brain": "🧠", "shield": "🛡", "chart": "📊",
    "card": "💳", "trophy": "🏆", "coin": "💰", "rocket": "🚀", "pin": "📌",
    "gear": "⚙️", "lock": "🔐", "folder": "🗂", "bell": "🔔", "fire": "⚡",
}
_HTML_TAGS = ("<b>", "<i>", "<code>", "<u>", "<s>", "<a ", "<blockquote>")
# V14.3.0: تحقق صارم من وسوم السطور الخام — لا ظهور رموز برمجية أبداً ولا
# إرسال HTML مكسور يُفشل الرسالة بأكملها (الوسوم المسموحة فقط وبشكل متوازن).
_ELITE_ALLOWED_TAGS = re.compile(
    r"<(/?)(b|i|u|s|code|blockquote)(?![\w-])[^<>]*>|"
    r"<a\s+href=\"https?://[^\s\"<>]+\"[^<>]*>|</a>",
    re.IGNORECASE)


def _elite_tags_balanced(s):
    """True فقط إذا كانت كل وسوم السطر من المسموح ومتوازنة الترتيب والتكرار."""
    tokens = re.findall(r"<[a-zA-Z/][^<>]*>", s)
    if not tokens:
        return False  # لا وسوم إطلاقاً: السطر يُهرَّب (المسار الآمن الافتراضي)
    stack = []
    for tok in tokens:
        if not _ELITE_ALLOWED_TAGS.fullmatch(tok):
            return False  # وسم غير معروف أو href غير آمن = تهريب كامل
        closing = tok.startswith("</")
        name = re.match(r"</?([a-zA-Z]+)", tok).group(1).lower()
        if closing:
            if not stack or stack[-1] != name:
                return False
            stack.pop()
        else:
            stack.append(name)
    return not stack


def _elite_esc(value):
    """تهريب نص خام للعرض داخل البطاقة الملكية HTML."""
    from html import escape as _e
    return _e(str(value if value is not None else ""), quote=False)


def _elite_line(line):
    """سطر جاهز HTML يُبقى كما هو فقط إن كانت وسومه مسموحة ومتوازنة تماماً،
    وسطر خام (أو مكسور) يُهرَّب إلزامياً — فلا يظهر أي رمز برمجي للمستخدم أبداً."""
    s = str(line if line is not None else "")
    if "<" not in s:
        return _elite_esc(s)
    if _elite_tags_balanced(s):
        return s
    return _elite_esc(s)


def elite_card(title, subtitle="", facts=None, body=None, footer="",
               icon="👑", footer_icon="✨"):
    """البطاقة الملكية الموحدة (V14.1.0): إيموجي فاخرة + نص عريض + بطاقة blockquote.
    تُرجع EliteHTML فتُرسل تلقائياً بصيغة HTML في كل نقاط الإرسال المركزية.
    كل نص قادم من المستخدمين/القاعدة يُهرب إلزامياً قبل الدمج."""
    parts = [ELITE_BRAND,
             f"{icon} <b>{_elite_esc(title)}</b>"]
    if subtitle:
        parts.append(f"<i>{_elite_esc(subtitle)}</i>")
    parts.append(ELITE_RULE)
    rows = [f for f in (facts or []) if f]
    if rows:
        parts.append("")
        parts.append(f"{ELITE_EMOJI['pin']} <b>الملخص</b>")
        parts.append("<blockquote>" + "\n".join(_elite_line(r) for r in rows) + "</blockquote>")
    if body:
        items = [body] if isinstance(body, str) else body
        clean = [x for x in items if x]
        if clean:
            parts.append("")
            parts.append(f"{ELITE_EMOJI['star']} <b>إرشادات</b>")
            parts.append("\n".join(
                ("• " + _elite_line(x)) if not str(x).lstrip().startswith(("•", "✦", "✓", "—")) else _elite_line(x)
                for x in clean))
    if footer:
        parts.append("")
        parts.append(ELITE_THIN_RULE)
        parts.append(f"{footer_icon} <b>{_elite_esc(footer)}</b>")
    return EliteHTML("\n".join(parts))


def elite_stat(label, value, icon="✦"):
    """سطر حقائق فاخر: إيموجي + تسمية عريضة + قيمة — يوضع داخل بطاقة blockquote."""
    return f"{icon}  <b>{_elite_esc(label)}:</b> {_elite_esc(value)}"


def pay_lux_card(title, subtitle="", head_lines=None, facts=None, footer="",
                 icon="💳"):
    """V15.1.0 — بطاقة الدفع الملكية: أسطر الرأس العريضة (السعر/النوع/المحفظة)
    تظهر مباشرة تحت العنوان بتنسيق HTML فاخر، ثم الملخص داخل blockquote.
    تختلف عن elite_card في أن أسطر الرأس تُعرض عريضة بارزة في مقدمة البطاقة."""
    parts = [ELITE_BRAND,
             f"{icon} <b>{_elite_esc(title)}</b>"]
    if subtitle:
        parts.append(f"<i>{_elite_esc(subtitle)}</i>")
    parts.append(ELITE_RULE)
    parts.append("")
    for line in (head_lines or []):
        if line:
            parts.append(_elite_line(line))
    rows = [f for f in (facts or []) if f]
    if rows:
        parts.append("")
        parts.append(f"{ELITE_EMOJI['pin']} <b>الملخص</b>")
        parts.append("<blockquote>" + "\n".join(_elite_line(r) for r in rows) + "</blockquote>")
    if footer:
        parts.append("")
        parts.append(ELITE_THIN_RULE)
        parts.append(f"✨ <b>{_elite_esc(footer)}</b>")
    return EliteHTML("\n".join(parts))


def pay_copy_kb(m, style="primary"):
    """صفوف أزرار النسخ الملكية لوسيلة دفع: رقم الحساب واسم صاحبه بلمسة واحدة."""
    kb = []
    if m["account_number"]:
        kb.append([InlineKeyboardButton("📋 نسخ رقم الحساب", style=style,
                                        callback_data=f"pmcopy:{m['id']}")])
    if m["account_holder"]:
        kb.append([InlineKeyboardButton("👤 نسخ اسم صاحب الحساب", style=style,
                                        callback_data=f"pmcopyh:{m['id']}")])
    return kb


async def pmcopy_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """نسخ رقم الحساب بلمسة (متاح للطالب والإدارة — قراءة فقط)."""
    qry = update.callback_query
    try:
        m = q("SELECT * FROM payment_methods WHERE id=?", (int(qry.data.split(":")[1]),), "one")
        if not m or not m["account_number"]:
            await qry.answer("لم يُضف رقم الحساب لهذه الوسيلة بعد", show_alert=True)
            return
        await qry.answer(f"📋 رقم الحساب: {m['account_number']}\nانسخه الآن من النافذة", show_alert=True)
    except Exception:
        try:
            await qry.answer()
        except Exception:
            pass


async def pmcopyh_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """نسخ اسم صاحب الحساب بلمسة (متاح للطالب والإدارة — قراءة فقط)."""
    qry = update.callback_query
    try:
        m = q("SELECT * FROM payment_methods WHERE id=?", (int(qry.data.split(":")[1]),), "one")
        if not m or not m["account_holder"]:
            await qry.answer("لم يُضف اسم صاحب الحساب لهذه الوسيلة بعد", show_alert=True)
            return
        await qry.answer(f"👤 صاحب الحساب: {m['account_holder']}\nانسخه الآن من النافذة", show_alert=True)
    except Exception:
        try:
            await qry.answer()
        except Exception:
            pass


# =====================================================================
#  الانتقال الفاخر (V13.9.3): شاشة واحدة نظيفة في كل لحظة.
#  * الشعار الرسمي هو الواجهة الوحيدة في حسابات الإدارة والمدرب والطالب.
#  * عند كل تنقل: تُحذف ضغطة الزر والشاشة السابقة بأناقة ثم تظهر الشاشة
#    الجديدة مباشرة — فلا تراكم نصوص ولا فوضى في المحادثة.
# =====================================================================
_LUX_LAST = {}   # chat_id -> معرّفات شاشة التنقل الحالية (قائمة لتغطية الإرسال المقسوم)
_LUX_STALE = {}  # chat_id -> شاشات فشل حذفها — تُعاد المحاولة أنيقاً في كل انتقال لاحق


async def _lux_forget_previous(bot, chat_id):
    """حذف الشاشة السابقة بهدوء تام (بدون أي رسائل خطأ للمستخدم)،
    مع تنظيف مؤجل لأي شاشة قديمة فشل حذفها لحظياً (رسائل جماعية >48 ساعة)."""
    stale = _LUX_STALE.get(int(chat_id)) or []
    if stale:
        remaining = []
        for mid in stale:
            try:
                await bot.delete_message(chat_id=chat_id, message_id=mid)
            except Exception:
                remaining.append(mid)
        if remaining:
            _LUX_STALE[int(chat_id)] = remaining
        else:
            _LUX_STALE.pop(int(chat_id), None)
    old = _LUX_LAST.pop(int(chat_id), None) or []
    for mid in old:
        try:
            await bot.delete_message(chat_id=chat_id, message_id=mid)
        except Exception:
            # فشل الحذف لا يُبتلع ساكتاً: يُسجل للتنظيف المؤجل في الانتقال التالي
            _LUX_STALE.setdefault(int(chat_id), []).append(mid)


def _lux_track(chat_id, message_id):
    try:
        _LUX_LAST[int(chat_id)] = [int(message_id)]
    except Exception:
        pass


def _lux_track_many(chat_id, message_ids):
    try:
        _LUX_LAST[int(chat_id)] = [int(m) for m in message_ids if m]
    except Exception:
        pass


async def _lux_typing(bot, chat_id, action="typing"):
    """مؤشر نشاط قصير يعطي إحساس الاستجابة الفورية الفاخرة."""
    try:
        await bot.send_chat_action(chat_id=chat_id, action=action)
    except Exception:
        pass


_LUX_CLEANUP_SEM = asyncio.Semaphore(3)  # V15.0.0: لا إغراق مهام حذف عند إغراق الأزرار


async def _lux_cleanup_later(bot, chat_id, old_ids):
    async with _LUX_CLEANUP_SEM:
        """حذف الشاشات القديمة في الخلفية بعد إظهار الشاشة الجديدة (V14.3.0 —
        بسرعة البرق: الحذف لم يعد يسبق العرض فيؤخر استجابة الزر بثوانٍ)."""
        for mid in old_ids:
            try:
                await bot.delete_message(chat_id=chat_id, message_id=mid)
            except Exception:
                # فشل الحذف لا يُبتلع ساكتاً: يُسجل للتنظيف المؤجل في الانتقال التالي
                try:
                    _LUX_STALE.setdefault(int(chat_id), []).append(mid)
                except Exception:
                    pass


async def lux_screen(update, text, kb=None, parse_mode=None, protect_content=None):
    """الشاشة الرئيسية الفاخرة للتنقل: تعرض الجديدة فوراً ثم تحذف القديمة خلفياً.
    ثلاث محاولات متدرجة حتى لا يبقى المستخدم بلا شاشة أبداً.
    البطاقات الملكية (EliteHTML) تُرسل HTML تلقائياً مع سقوط آمن لنص عادي."""
    msg = update.effective_message
    chat_id = update.effective_chat.id
    bot = update.get_bot()
    if parse_mode is None and isinstance(text, EliteHTML):
        parse_mode = ParseMode.HTML
    # التقاط الشاشات القديمة + شاشات فاشل حذفها سابقاً — تُحذف في الخلفية بعد العرض
    old_ids = list(_LUX_LAST.pop(int(chat_id), None) or [])
    old_ids += list(_LUX_STALE.pop(int(chat_id), None) or [])
    asyncio.create_task(_lux_typing(bot, chat_id))  # مؤشر النشاط دون أي انتظار
    text, parse_mode = _ensure_sendable(text, parse_mode)  # حارس الرموز: لا وسم مكسور يُرسل أبداً
    m = None
    try:
        m = await msg.reply_text(text, reply_markup=kb, parse_mode=parse_mode, protect_content=protect_content)
    except Exception:
        pass
    if m is None and parse_mode:
        # فشل تحليل HTML؟ إعادة كنص عادي نظيف بلا وسوم — لا يفقد المستخدم الشاشة أبداً
        try:
            m = await msg.reply_text(_strip_html_tags(text), reply_markup=kb, protect_content=protect_content)
        except Exception:
            pass
    if m is None:
        # الهدف الأصلي حُذف؟ الإرسال المستقل يضمن وصول الشاشة مهما حدث
        try:
            m = await bot.send_message(chat_id=chat_id, text=_strip_html_tags(text), reply_markup=kb,
                                       protect_content=protect_content)
        except Exception:
            try:
                m = await bot.send_message(chat_id=chat_id, text=_strip_html_tags(text), reply_markup=kb,
                                           parse_mode=None, protect_content=protect_content)
            except Exception:
                log.warning("تعذر إرسال شاشة التنقل للمحادثة %s بعد ثلاث محاولات", chat_id)
                return None
    _lux_track(chat_id, m.message_id)
    if old_ids:
        asyncio.create_task(_lux_cleanup_later(bot, chat_id, old_ids))
    return m


_LOGO_FILE_ID = ""   # V14.8.0: file_id للشعار بعد أول رفع — لا رفع 211KB مع كل لوحة


async def _brand_photo():
    """يعيد مصدر الشعار الرسمي: file_id المخزّن إن وجد (إرسال فوري بلا رفع)،
    وإلا مسار الملف — وبعد أول رفع ناجح يُخزّن file_id في الإعدادات لكل اللوحات
    القادمة (بسرعة البرق: كل /start وكل لوحة كانت ترفع الشعار من الصفر)."""
    global _LOGO_FILE_ID
    if _LOGO_FILE_ID:
        return _LOGO_FILE_ID
    try:
        saved = (get_setting("logo_file_id", "") or "").strip()
        if saved:
            _LOGO_FILE_ID = saved
            return saved
    except Exception:
        pass
    return BRAND_LOGO_PATH if os.path.isfile(BRAND_LOGO_PATH) else None


def _remember_logo_file_id(m):
    """التقاط file_id من أول رسالة شعار ناجحة وتخزينه (فشل التخزين لا يعطّل شيئاً)."""
    global _LOGO_FILE_ID
    try:
        if m and getattr(m, "photo", None):
            fid = m.photo[-1].file_id
            if fid:
                _LOGO_FILE_ID = fid
                set_setting("logo_file_id", fid)
    except Exception:
        pass


async def send_branded_panel(target, caption, keyboard=None):
    """لوحات البداية: الشعار الرسمي المرفق من المالك يُرسل كما هو تماماً دون أي
    تغيير أو إعادة رسم، والنص البطاقي تحته (البطاقات الملكية تُرسل HTML تلقائياً).
    كل لوحة جديدة تستبدل اللوحة السابقة بأناقة — الشعار هو التصميم الوحيد المسموح.
    (V14.3.0: اللوحة الجديدة تُعرض فوراً والحذف يجري في الخلفية — بسرعة البرق)."""
    text = str(caption or "")
    cap_pm = ParseMode.HTML if isinstance(caption, EliteHTML) else None
    text, cap_pm = _ensure_sendable(text, cap_pm)  # حارس الرموز
    chat_id = getattr(target, "chat_id", None)
    bot = target.get_bot() if hasattr(target, "get_bot") else None
    old_ids = []
    if chat_id and bot:
        old_ids = list(_LUX_LAST.pop(int(chat_id), None) or [])
        old_ids += list(_LUX_STALE.pop(int(chat_id), None) or [])
        asyncio.create_task(_lux_typing(bot, chat_id, "upload_photo"))
    photo = await _brand_photo()
    if photo:
        try:
            if len(text) <= 1000:
                m = await target.reply_photo(photo=photo, caption=text,
                                             parse_mode=cap_pm,
                                             reply_markup=keyboard)
                _remember_logo_file_id(m)
                if chat_id:
                    _lux_track(chat_id, m.message_id)
                    if old_ids:
                        asyncio.create_task(_lux_cleanup_later(bot, chat_id, old_ids))
                return m
            # نص طويل: الشعار ثم النص — كلاهما متتبع، فلا يبقى شعار يتيم متراكم
            photo_msg = await target.reply_photo(photo=photo)
            _remember_logo_file_id(photo_msg)
            m = await target.reply_text(text, reply_markup=keyboard, parse_mode=cap_pm)
            if chat_id:
                _lux_track_many(chat_id, [photo_msg.message_id, m.message_id])
                if old_ids:
                    asyncio.create_task(_lux_cleanup_later(bot, chat_id, old_ids))
            return m
        except Exception as exc:
            log.warning("تعذر إظهار لوحة لمحة المصورة: %s", exc)
    m = await target.reply_text(text, reply_markup=keyboard, parse_mode=cap_pm)
    if chat_id:
        _lux_track(chat_id, m.message_id)
        if old_ids and bot:
            asyncio.create_task(_lux_cleanup_later(bot, chat_id, old_ids))
    return m


async def send_menu_dashboard(target, caption, keyboard=None, role="student"):
    """القائمة الرئيسية لكل الأدوار (إدارة/مدرب/طالب/مشرف): الشعار الرسمي الرسمي
    كما هو — لا لوحات مرسومة ولا أي تصميم بديل إطلاقاً (قرار الهوية V13.9.3)."""
    return await send_branded_panel(target, caption, keyboard)


def _strip_html_tags(text):
    """نزع كل الوسوم الشبيهة بالوسوم لعرض آمن كنص عادي (سقوط احتياطي شامل).
    تغطي الوسوم المعروفة وأي وسم آخر (<div> و<script> وغيرها) — فلا يظهر
    للمستخدم أي رمز برمجي مهما كان مصدر النص."""
    import re as _re
    return _re.sub(r"</?[a-zA-Z][^<>]*>", "", str(text))


def _html_wellformed(text):
    """True فقط إذا كان كل '<' في النص وسمَه مسموحَه متوازن الترتيب والتكرار.
    أي '<' خام (مثل: 5 < 10) أو وسم غير معروف أو غير متوازن = غير قابل للإرسال HTML."""
    s = str(text)
    if "<" not in s:
        return True
    tokens = {}
    for m in re.finditer(r"<[a-zA-Z/][^<>]*>", s):
        tokens[m.start()] = m
    i = 0
    while i < len(s):
        if s[i] == "<":
            m = tokens.get(i)
            if not m:
                return False  # '<' خام خارج أي وسم معروف
            i = m.end()
        else:
            i += 1
    stack = []
    for m in tokens.values():
        tok = m.group(0)
        if not _ELITE_ALLOWED_TAGS.fullmatch(tok):
            return False
        closing = tok.startswith("</")
        name = re.match(r"</?([a-zA-Z]+)", tok).group(1).lower()
        if closing:
            if not stack or stack[-1] != name:
                return False
            stack.pop()
        else:
            stack.append(name)
    return not stack


def _ensure_sendable(text, parse_mode=None):
    """حارس الإرسال الشامل (V14.5.0 — عدم ظهور أي رمز برمجي أبداً، في كل رسالة).
    يعيد (نص، parse_mode):
      * بطاقة EliteHTML: تُرسل HTML كما هي.
      * نص عادي يحتوي وسوم فاخرة متوازنة (نتيجة دمج بطاقة بنص مثلاً): يُرسل HTML
        تلقائياً — فتظهر البطاقة فاخرة بدل أن تظهر وسومها نصاً خاماً.
      * أي نص مكسور (وسم غير معروف، وسوم غير متوازنة، أو '<' خام): يُنزَع منه كل
        الوسوم ويُرسل نصاً عاديَّاً نظيفاً — فلا يفشل الإرسال ولا يظهر أي رمز."""
    s = str(text)
    if isinstance(text, EliteHTML):
        return text, parse_mode or ParseMode.HTML
    if "<" not in s:
        return text, parse_mode
    if parse_mode:
        if _html_wellformed(s):
            return text, parse_mode
        log.warning("HTML غير متوازن أُنزلت وسومه قبل الإرسال: %s", s[:120])
        return _strip_html_tags(text), None
    # نص عادي بدون parse_mode: وسوم متوازنة؟ اعرضها فاخرة. مكسورة؟ نزعها كلياً.
    if _html_wellformed(s):
        return text, ParseMode.HTML
    if re.search(r"</?[a-zA-Z][^<>]*>", s):
        log.warning("وسوم خام أُنزعت قبل الإرسال: %s", s[:120])
        return _strip_html_tags(text), None
    return text, None


async def send_long(target, chat_id, text, kb=None):
    """إرسال نص طويل مقسّماً على عدة رسائل (حد تيليجرام 4096).
    البطاقات الملكية (EliteHTML) تُرسل HTML؛ وعند طولها الزائد أو فشل التحليل
    تُقسَّم نصاً نظيفاً بلا وسوم حتى لا يفقد المستخدم أي جزء."""
    text, _pm_long = _ensure_sendable(text, ParseMode.HTML if isinstance(text, EliteHTML) else None)
    if isinstance(text, EliteHTML):
        if hasattr(target, "reply_photo"):
            return await send_branded_panel(target, text, kb)
        if len(text) <= TG_LIMIT:
            try:
                return await target.send_message(chat_id=chat_id, text=str(text),
                                                 parse_mode=ParseMode.HTML, reply_markup=kb)
            except Exception as exc:
                log.warning("HTML send_long failed (%s) — سقوط لنص عادي مقسم", exc)
        # نص طويل جداً أو HTML مكسور: تقسيم نظيف بلا وسوم
        text = _strip_html_tags(text)
    text = text or ""
    chunks = [text[i:i + TG_LIMIT] for i in range(0, len(text), TG_LIMIT)] or [""]
    last = None
    for i, ch in enumerate(chunks):
        markup = kb if i == len(chunks) - 1 else None
        if hasattr(target, "reply_text"):
            last = await target.reply_text(ch, reply_markup=markup)
        else:
            last = await target.send_message(chat_id=chat_id, text=ch, reply_markup=markup)
    return last


async def swap(q_cb, text, kb=None, parse_mode=None):
    """تبديل شاشة القوائم: إرسال الجديدة فوراً ثم حذف القديمة خلفياً (V14.3.0).
    عند فشل الإرسال تبقى الشاشة القديمة بدل أن يفقد المستخدم كل شيء."""
    if parse_mode is None and isinstance(text, EliteHTML):
        parse_mode = ParseMode.HTML  # البطاقات الفاخرة تُرسل HTML تلقائياً
    text, parse_mode = _ensure_sendable(text, parse_mode)  # حارس الرموز: لا وسم مكسور يُرسل أبداً
    old_msg = q_cb.message
    delivered = None
    try:
        delivered = await old_msg.reply_text(text, reply_markup=kb, parse_mode=parse_mode)
    except Exception as exc:
        # فشل تحليل HTML؟ نعيد الإرسال كنص عادي نظيف بلا وسوم — لا رموز برمجية أبداً.
        if parse_mode:
            log.warning("HTML swap failed (%s) — fallback إلى نص عادي", exc)
            try:
                delivered = await old_msg.reply_text(_strip_html_tags(text), reply_markup=kb)
            except Exception as exc2:
                log.warning("swap failed: %s", exc2)
        else:
            log.warning("swap failed: %s", exc)
    if delivered is not None:
        asyncio.create_task(_delete_quiet(old_msg))
    return delivered


async def _delete_quiet(msg):
    """حذف رسالة بهدوء تام في الخلفية (بعد وصول الشاشة الجديدة)."""
    try:
        await msg.delete()
    except Exception:
        pass


async def elite_reply(target, text, kb=None, reply_markup=None):
    """إرسال البطاقة الملكية عبر reply_text بأمان تام (V14.2.1 — العلاج الجذري
    لظهور «الرموز النصية البرمجية» عند الضغط على إضافة درس وأي شاشة فاخرة أخرى):
    1) يحاول الإرسال بصيغة HTML (البطاقة تظهر فاخرة كاملة: عريض + بطاقة).
    2) عند أي فشل تحليل يعيد الإرسال نصاً نظيفاً بلا وسوم — فلا يظهر المستخدم
       أي وسم برمجي إطلاقاً ولا يفقد الرسالة أبداً.
    kb/reply_markup: كلا الاسمين مقبولان للوحة المفاتيح."""
    kb = kb if kb is not None else reply_markup
    pm = ParseMode.HTML if isinstance(text, EliteHTML) else None
    text, pm = _ensure_sendable(text, pm)  # حارس الرموز: لا وسم مكسور يُرسل أبداً
    if pm:
        try:
            return await target.reply_text(text, reply_markup=kb, parse_mode=pm)
        except Exception as exc:
            log.warning("elite_reply HTML failed (%s) — سقوط لنص نظيف بلا وسوم", exc)
            try:
                return await target.reply_text(_strip_html_tags(text), reply_markup=kb)
            except Exception:
                return None
    return await target.reply_text(text, reply_markup=kb)


async def course_card_send(bot, chat_id, course, kb, progress_line=None, html_text=None):
    """إرسال بطاقة الدورة مع الغلاف إن وجد (يدعم HTML للبطاقة الفاخرة)."""
    text = html_text or course_card_text(course, progress_line=progress_line)
    pm = ParseMode.HTML if (html_text or isinstance(text, EliteHTML)) else None
    text, pm = _ensure_sendable(text, pm)  # حارس الرموز
    if course["cover_file_id"]:
        try:
            await bot.send_photo(chat_id=chat_id, photo=course["cover_file_id"],
                                 caption=text[:1000], reply_markup=kb,
                                 parse_mode=pm)
            return
        except Exception:
            pass
    await bot.send_message(chat_id=chat_id, text=text, reply_markup=kb,
                           parse_mode=pm)


def course_card_text(course, progress_line=None):
    """بطاقة دورة ملكية فاخرة (إيموجي + عريض + بطاقة)، مناسبة للرسائل ولتعليق الغلاف."""
    cid = course["id"]
    avg, cnt = course_rating(cid)
    nles = lessons_count(cid)
    nstu = q("SELECT COUNT(*) AS c FROM enrollments WHERE course_id=? AND status='active'", (cid,), "one")["c"]
    price = "مجانية" if not course["price"] else money(course["price"])
    facts = [
        elite_stat("المستوى", LEVELS.get(course['level'] or 'beginner', 'مبتدئ'), "🎯"),
        elite_stat("المحتوى", f"{nles} درس", "📖"),
        elite_stat("المدة", f"{fmt_amt(course['duration_hours'])} ساعة" if course["duration_hours"] else "مرنة", "⏱"),
        elite_stat("المدرب", instructor_name(course), "🧑‍🏫"),
        elite_stat("الاستثمار", price, "💎"),
        elite_stat("المتعلمون", f"{nstu} مسجل", "🎓"),
    ]
    seats_left = course_seats_left(course)
    if seats_left is not None:
        facts.append(elite_stat("المقاعد المتاحة", seats_left, "◈"))
    reg_state = course_registration_state(course)
    if reg_state:
        facts.append(elite_stat("التسجيل", reg_state, "🗓"))
    if cnt:
        facts.append(elite_stat("التقييم", f"{avg} / 5 · {cnt} تقييم", "⭐"))
    if course["sub_tier"]:
        facts.append(elite_stat("العضوية", TIERS.get(course['sub_tier'], ''), "👑"))
    body = []
    if course["description"]:
        body.extend(["✦ نبذة البرنامج", course["description"][:700]])
    if course["goals"]:
        goals = [f"• {g.strip()}" for g in course["goals"].splitlines() if g.strip()]
        if goals:
            body.extend(["", "✦ مخرجات التعلم", *goals[:5]])
    if progress_line:
        body.extend(["", progress_line])
    return elite_card(course['title'], "برنامج تعليمي احترافي", facts, body,
                      "تعلم بتميّز • اصنع مستقبلك مع لمحة", icon="🎓", footer_icon="✨")


def student_course_kb(course, enrolled, student_id=None):
    """أزرار بطاقة الدورة الملكية — إيموجي فاخرة + نصوص قليلة + بوابة الواجبات."""
    cid = course["id"]
    rows = []
    if enrolled:
        done, total, pct = course_progress(student_id, cid) if student_id else (0, lessons_count(cid), 0)
        rows.append([InlineKeyboardButton("▶️ متابعة الدروس", style="success", callback_data=f"les:{cid}:auto"),
                     InlineKeyboardButton("🗂 محتوى الدورة", style="primary", callback_data=f"mods:{cid}")])
        if total > 0 and done >= total:
            req = q("SELECT * FROM certificate_requests WHERE student_id=? AND course_id=? AND status='pending' ORDER BY id DESC LIMIT 1",
                    (student_id, cid), "one") if student_id else None
            cert = q("SELECT * FROM certificates WHERE telegram_id=? AND course_id=? AND kind='completion' AND status='active' ORDER BY id DESC LIMIT 1",
                     (q("SELECT telegram_id FROM students WHERE id=?", (student_id,), "one")["telegram_id"], cid), "one") if student_id else None
            rows.append([InlineKeyboardButton("🏅 الشهادة صادرة · عرض شهاداتي", style="primary", callback_data="certlist")]) if cert else None
            if not cert and req:
                rows.append([InlineKeyboardButton("⏳ طلب الشهادة قيد المراجعة", style="primary", callback_data="noop")])
            elif not cert and int(course["cert_enabled"] or 0):
                rows.append([InlineKeyboardButton("🏅 طلب إصدار الشهادة", style="primary", callback_data=f"certreq:{cid}")])
            rows.append([InlineKeyboardButton("🏆 الدورة مكتملة · 100%", style="primary", callback_data=f"mods:{cid}")])
        rows.append([InlineKeyboardButton("📋 واجبات الدورة", style="primary", callback_data=f"asgl:{cid}"),
                     InlineKeyboardButton("📥 ترخيص تنزيل الدورة", style="primary", callback_data=f"dlreq:{cid}")])
    else:
        rows.append([InlineKeyboardButton("🚀 الالتحاق بالدورة", style="success", callback_data=f"enr:{cid}")])
    rows.append([InlineKeyboardButton("🎥 الفصول المباشرة", style="primary", callback_data=f"liv:{cid}")])
    rows.append([InlineKeyboardButton("🔗 شاركها مع صديق", style="primary", callback_data=f"sharec:{cid}"),
                 InlineKeyboardButton("⭐ تقييم الدورة", style="primary", callback_data=f"rev:{cid}"),
                 InlineKeyboardButton("🔄 تحديث", style="primary", callback_data=f"crs:{cid}")])
    return InlineKeyboardMarkup(rows)


async def send_lesson_msg(bot, chat_id, lesson, kb=None, idx=None, total=None, sid=None):
    """واجهة قاعة تعلم فاخرة (HTML): بطاقة الدرس، ثم المحتوى والمرفقات بترتيبها."""
    course = course_by_id(lesson["course_id"])
    module = q("SELECT title FROM course_modules WHERE id=?", (lesson["module_id"],), "one") if lesson["module_id"] else None
    assets = lesson_assets_of(lesson["id"])
    body = (lesson["content"] or "").strip()
    sequence = f"الدرس {idx + 1} من {total}" if idx is not None and total else "درس تعليمي"
    pct = 0
    if sid and total:
        viewed, _, pct = course_progress(sid, lesson["course_id"])
    asset_types = {"video":"فيديو", "audio":"صوت", "voice":"صوت", "photo":"صور", "pdf":"PDF", "document":"ملفات"}
    kinds = []
    for a in assets:
        label = asset_types.get(a["media_type"], "ملفات")
        if label not in kinds:
            kinds.append(label)
    ctx = {
        "course_title": course["title"] if course else "أكاديمية لمحة",
        "module_title": module["title"] if module else "محتوى عام",
        "sequence": sequence,
        "assets_label": f"{len(assets)} · {'، '.join(kinds) if kinds else 'لا توجد'}",
        "pct": pct if sid and total else None,
        "duration": f"{lesson['duration_min']} دقيقة" if lesson["duration_min"] else "",
        "description": body.splitlines()[0][:160] if body else "",
    }
    intro = ui.lesson_player_html(lesson, ctx)
    # أرسل بطاقة الدرس أولاً دون أزرار؛ تظهر أدوات التنقل بعد النص والمرفقات.
    await bot.send_message(chat_id=chat_id, text=intro, parse_mode=ParseMode.HTML)
    if body:
        await send_long(bot, chat_id, body)
    elif not assets:
        await bot.send_message(chat_id, "المحتوى لم يُضف بعد. يمكنك العودة لاحقاً بعد تحديث الدرس.")
    total_assets = len(assets)
    for i, asset in enumerate(assets, start=1):
        mt, fid = asset["media_type"], asset["file_id"]
        cap = (f"✦ أكاديمية لمحة التعليمية  •  مكتبة الدرس\n{lesson['title']}\n"
               f"المرفق {i} من {total_assets}" +
               ("\n\n" + (asset["caption"] or "") if asset["caption"] else ""))[:1000]
        try:
            if mt == "video":
                await bot.send_video(chat_id, fid, caption=cap)
            elif mt in {"audio", "voice"}:
                await (bot.send_voice(chat_id, fid, caption=cap) if mt == "voice" else bot.send_audio(chat_id, fid, caption=cap))
            elif mt == "photo":
                await bot.send_photo(chat_id, fid, caption=cap)
            else:
                await bot.send_document(chat_id, fid, caption=cap)
        except Exception as exc:
            log.warning("تعذر إرسال مرفق %s للدرس %s: %s", i, lesson["id"], exc)
            await bot.send_message(chat_id, f"⚠️ تعذر إرسال المرفق {i} من درس «{lesson['title']}». حاول فتحه مجدداً أو تواصل مع المدرب.")
        await asyncio.sleep(0.12)
    if assets:
        await bot.send_message(chat_id, f"اكتملت مرفقات الدرس ({total_assets}). أدوات الدرس بالأسفل.")
    if kb:
        await bot.send_message(chat_id, "إجراءات الدرس والتنقل", reply_markup=kb)

# =====================================================================
#  الشهادات: إصدار + PDF فاخر + QR + تحقق عام
# =====================================================================
def find_arabic_font():
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [
        os.path.join(here, "fonts", "Amiri-Regular.ttf"),
        os.path.join(os.getcwd(), "fonts", "Amiri-Regular.ttf"),
        os.path.join(os.path.dirname(here), "fonts", "Amiri-Regular.ttf"),
        "/home/z/my-project/download/fonts/Amiri-Regular.ttf",
        "/usr/share/fonts/truetype/amiri/Amiri-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "/usr/share/fonts/truetype/kacst/Amiri-Regular.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for p in cands:
        if os.path.exists(p):
            return p
    return None


def _arabic_display_fallback(value):
    """Arabic shaping + basic RTL visual ordering without external bidi packages."""
    import unicodedata
    text = str(value or "")
    forms = getattr(_arabic_display_fallback, "_forms", None)
    if forms is None:
        forms = {}
        for cp in list(range(0xFB50, 0xFE00)) + list(range(0xFE70, 0xFF00)):
            ch = chr(cp)
            dec = unicodedata.decomposition(ch).split()
            if len(dec) == 2 and dec[0].startswith("<"):
                tag = dec[0].strip("<>")
                try:
                    base = chr(int(dec[1], 16))
                except Exception:
                    continue
                if "ARABIC" in unicodedata.name(base, ""):
                    forms.setdefault(base, {})[tag] = ch
        _arabic_display_fallback._forms = forms
    shaped = []
    chars = list(text)
    for i, ch in enumerate(chars):
        fm = forms.get(ch)
        if not fm:
            shaped.append(ch)
            continue
        prev = forms.get(chars[i-1], {}) if i else {}
        nxt = forms.get(chars[i+1], {}) if i+1 < len(chars) else {}
        joins_prev = bool(prev.get("initial") or prev.get("medial")) and bool(fm.get("final") or fm.get("medial"))
        joins_next = bool(fm.get("initial") or fm.get("medial")) and bool(nxt.get("final") or nxt.get("medial"))
        form = "medial" if joins_prev and joins_next else "final" if joins_prev else "initial" if joins_next else "isolated"
        shaped.append(fm.get(form) or fm.get("isolated") or ch)
    visual = "".join(shaped)[::-1]
    # Restore left-to-right runs (numbers, certificate codes, Latin words).
    import re
    visual = re.sub(r"[A-Za-z0-9@._:/+-]+", lambda m: m.group(0)[::-1], visual)
    return visual


def _certificate_arabic(value):
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(str(value)))
    except Exception:
        return _arabic_display_fallback(value)


def build_certificate_pdf(student_name, course_title, code, grade, bot_user, bot_name=None,
                          kind="completion"):
    """إنشاء شهادة A4 أفقية بطابع مؤسسي فاخر، عربية سليمة وقابلة للطباعة."""
    try:
        from reportlab.pdfgen import canvas
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.utils import ImageReader
        from reportlab.lib.colors import HexColor
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        try:
            import qrcode
        except Exception:
            qrcode = None
    except Exception as exc:
        log.warning("مكتبات الشهادات غير مثبتة: %s", exc)
        return None
    font_path = find_arabic_font()
    if not font_path:
        log.warning("لا يوجد خط عربي لشهادات PDF — ضع Amiri-Regular.ttf في مجلد fonts")
        return None
    try:
        os.makedirs(CERT_DIR, exist_ok=True)
        path = os.path.join(CERT_DIR, f"cert_{code}.pdf")
        W, H = landscape(A4)
        A = lambda value: _certificate_arabic(str(value or ""))
        navy = HexColor("#101D36")
        navy2 = HexColor("#1D3154")
        gold = HexColor("#B99145")
        pale_gold = HexColor("#E8D6A8")
        ivory = HexColor("#FBF8F0")
        ink = HexColor("#26344A")
        muted = HexColor("#68758A")
        c = canvas.Canvas(path, pagesize=landscape(A4), pageCompression=1)
        pdfmetrics.registerFont(TTFont("ArF", font_path))
        c.setTitle(f"شهادة {student_name} - {course_title}")
        c.setAuthor(bot_name or get_setting("bot_name", DEFAULT_BOT_NAME))

        # ورق عاجي وإطار مزدوج مع زوايا زخرفية دقيقة.
        c.setFillColor(ivory); c.rect(0, 0, W, H, fill=1, stroke=0)
        c.setFillColor(navy); c.rect(0, H-13, W, 13, fill=1, stroke=0)
        c.rect(0, 0, W, 13, fill=1, stroke=0)
        c.setStrokeColor(navy); c.setLineWidth(3.2); c.rect(22, 22, W-44, H-44, fill=0, stroke=1)
        c.setStrokeColor(gold); c.setLineWidth(1.1); c.rect(31, 31, W-62, H-62, fill=0, stroke=1)
        c.setStrokeColor(pale_gold); c.setLineWidth(0.65); c.rect(39, 39, W-78, H-78, fill=0, stroke=1)
        # زوايا هندسية بسيطة تحافظ على الطابع الرسمي.
        for x, sx in ((48, 1), (W-48, -1)):
            for y, sy in ((48, 1), (H-48, -1)):
                c.setStrokeColor(gold); c.setLineWidth(1.25)
                c.line(x, y, x+22*sx, y); c.line(x, y, x, y+22*sy)
                c.circle(x+7*sx, y+7*sy, 2.1, stroke=1, fill=0)

        # الشعار الرسمي المرفق من المستخدم — يُستخدم كما هو دون إعادة رسمه.
        cx = W/2
        logo_path = BRAND_LOGO_PATH
        if os.path.isfile(logo_path):
            try:
                c.setFillColor(navy); c.roundRect(cx-34, H-111, 68, 68, 8, fill=1, stroke=0)
                c.setStrokeColor(gold); c.setLineWidth(1.2)
                c.roundRect(cx-34, H-111, 68, 68, 8, fill=0, stroke=1)
                c.drawImage(ImageReader(logo_path), cx-30, H-107, width=60, height=60,
                            preserveAspectRatio=True, mask="auto")
            except Exception as logo_exc:
                log.warning("تعذر إدراج الشعار الرسمي في الشهادة: %s", logo_exc)
                c.setFillColor(navy); c.circle(cx, H-77, 25, fill=1, stroke=0)
                c.setFillColor(pale_gold); c.setFont("ArF", 18); c.drawCentredString(cx, H-84, A("ل"))
        else:
            c.setFillColor(navy); c.circle(cx, H-77, 25, fill=1, stroke=0)
            c.setFillColor(pale_gold); c.setFont("ArF", 18); c.drawCentredString(cx, H-84, A("ل"))
        c.setFillColor(navy); c.setFont("ArF", 18)
        c.drawCentredString(W/2, H-132, A(bot_name or get_setting("bot_name", DEFAULT_BOT_NAME)))
        c.setFillColor(gold); c.setFont("ArF", 8.5)
        c.drawCentredString(W/2, H-148, A("أكاديمية لمحة التعليمية"))
        c.setStrokeColor(pale_gold); c.setLineWidth(0.8)
        c.line(W/2-118, H-158, W/2+118, H-158)

        title = "شهادة حضور" if kind == "attendance" else "شهادة إتمام دورة تدريبية"
        c.setFillColor(navy); c.setFont("ArF", 28)
        c.drawCentredString(W/2, H-198, A(title))
        c.setFillColor(muted); c.setFont("ArF", 14)
        c.drawCentredString(W/2, H-225, A("تُمنح هذه الشهادة بكل فخر وتقدير إلى"))

        # اسم المستفيد بخط بارز مع خط ذهبي تحته.
        name = str(student_name or "")
        name_size = 31 if len(name) < 24 else (27 if len(name) < 34 else 23)
        c.setFillColor(gold); c.setFont("ArF", name_size)
        c.drawCentredString(W/2, H-267, A(name))
        c.setStrokeColor(gold); c.setLineWidth(1.35)
        c.line(W/2-150, H-288, W/2+150, H-288)

        statement = "وذلك لاجتيازه متطلبات البرنامج التدريبي بنجاح" if kind != "attendance" else "وذلك لمشاركته وحضوره البرنامج التدريبي"
        c.setFillColor(ink); c.setFont("ArF", 14)
        c.drawCentredString(W/2, H-316, A(statement))
        course = str(course_title or "")
        course_size = 23 if len(course) < 34 else (19 if len(course) < 48 else 16)
        c.setFillColor(navy2); c.setFont("ArF", course_size)
        c.drawCentredString(W/2, H-350, A(course))
        if grade is not None:
            try:
                gv=float(grade)
                grade_label = "ممتاز" if gv >= 90 else "جيد جداً" if gv >= 80 else "جيد" if gv >= 70 else "مقبول"
                grade_text = f"التقدير: {grade_label}  ·  الدرجة: {fmt_amt(grade)}٪"
                c.setFillColor(muted); c.setFont("ArF", 12)
                c.drawCentredString(W/2, H-375, A(grade_text))
            except Exception:
                pass

        # فاصل سفلي ومعلومات التوثيق.
        c.setStrokeColor(pale_gold); c.setLineWidth(0.8)
        c.line(76, 105, W-76, 105)
        c.setFillColor(muted); c.setFont("ArF", 10)
        c.drawCentredString(W/2, 86, A(f"تاريخ الإصدار: {today()}"))
        c.setFillColor(navy); c.setFont("Helvetica-Bold", 11)
        c.drawCentredString(W/2, 66, str(code))
        c.setFillColor(muted); c.setFont("ArF", 8.5)
        c.drawCentredString(W/2, 51, A("وثيقة قابلة للتحقق عبر بوت الأكاديمية باستخدام رقم الشهادة"))

        # رمز QR للتحقق، مع احتفاظ الشهادة بمعلوماتها النصية عند تعذر QR.
        if qrcode:
            try:
                url = f"https://t.me/{bot_user}?start=verify_{code}"
                qr = qrcode.QRCode(version=3, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=4, border=2)
                qr.add_data(url); qr.make(fit=True)
                img = qr.make_image(fill_color="#101D36", back_color="#FBF8F0")
                buf=io.BytesIO(); img.save(buf, format="PNG"); buf.seek(0)
                c.drawImage(ImageReader(buf), 52, 48, width=48, height=48, preserveAspectRatio=True, mask="auto")
            except Exception as exc:
                log.warning("تعذر توليد QR: %s", exc)

        # ختم وتوقيع الإدارة.
        sx, sy = W-111, 76
        c.setStrokeColor(gold); c.setLineWidth(1.4); c.circle(sx, sy, 28, fill=0, stroke=1)
        c.setStrokeColor(pale_gold); c.circle(sx, sy, 23, fill=0, stroke=1)
        c.setFillColor(navy); c.setFont("ArF", 8)
        c.drawCentredString(sx, sy-3, A("معتمدة"))
        c.setFillColor(ink); c.setFont("ArF", 9)
        c.drawRightString(W-72, 48, A(get_setting("cert_sign", "الإدارة العامة للأكاديمية")))
        org = get_setting("cert_org", "")
        if org:
            c.setFillColor(muted); c.setFont("ArF", 8)
            c.drawString(112, 48, A(org))
        c.save()
        return path
    except Exception as exc:
        log.warning("فشل توليد شهادة PDF: %s", exc)
        return None


def issue_certificate(sid, cid, grade=None, force=False, kind="completion"):
    """إصدار شهادة (سجل + PDF لاحقاً) — يرجع صف الشهادة أو None.
    kind: completion (إتمام) أو attendance (حضور). تُمنع الشهادة المكررة لنفس الإنجاز."""
    s = student_by_id(sid)
    course = course_by_id(cid)
    if not s or not course:
        return None
    existing = q("""SELECT * FROM certificates WHERE telegram_id=? AND course_id=? AND kind=?""",
                 (s["telegram_id"], cid, kind), "one")
    if existing:
        return existing
    if not force:
        # V15.0.0 — شهادة الحضور معفاة من بوابة إتمام الدروس 100%: كانت تُحتجز
        # إلى الأبد لحاضري 90% بتقدم دروس 60% — وهي شهادة حضور لا إتمام.
        if kind != "attendance":
            viewed, total, pct = course_progress(sid, cid)
            if pct < 100:
                return None
            if course["require_exam"]:
                best = q("""SELECT MAX(a.score) AS sc FROM exam_attempts a
                         JOIN exams e ON e.id=a.exam_id
                         WHERE e.course_id=? AND e.is_final=1 AND a.student_id=? AND a.passed=1
                         AND a.finished_at IS NOT NULL""", (cid, sid), "one")
                if not best["sc"]:
                    return None
                grade = grade if grade is not None else best["sc"]
    code = gen_unique_code("LMHA-")
    qid = q("""INSERT INTO certificates(telegram_id,course_id,code,created_at,student_name,course_title,grade,kind,status)
        VALUES(?,?,?,?,?,?,?,?,'active')""",
            (s["telegram_id"], cid, code, now(), s["full_name"], course["title"], grade, kind))
    return q("SELECT * FROM certificates WHERE id=?", (qid,), "one")


def _v12_audit(actor_id, action, entity_type="", entity_id=None, result="success"):
    try:
        q("""INSERT INTO v12_audit_events(actor_telegram_id,action,entity_type,entity_id,result,created_at)
             VALUES(?,?,?,?,?,?)""", (int(actor_id or 0), str(action)[:80], str(entity_type)[:40],
                                      entity_id, result, now()))
    except Exception as exc:
        log.warning("تعذر تسجيل حدث V12: %s", exc)


def _certificate_eligibility(sid, cid):
    student = student_by_id(sid)
    course = course_by_id(cid)
    if not student or not course or not int(course["cert_enabled"] or 0):
        return None, None, None
    viewed, total, pct = course_progress(sid, cid)
    if pct < 100:
        return None, None, None
    grade = None
    if course["require_exam"]:
        best = q("""SELECT MAX(a.score) AS sc FROM exam_attempts a
                     JOIN exams e ON e.id=a.exam_id
                     WHERE e.course_id=? AND e.is_final=1 AND a.student_id=?
                     AND a.passed=1 AND a.finished_at IS NOT NULL""", (cid, sid), "one")
        if not best or best["sc"] is None:
            return None, None, None
        grade = best["sc"]
    return student, course, grade


def _issue_certificate_from_request(request_id, reviewer_id=0):
    """إصدار ذري مرتبط بطلب موافق عليه؛ يمنع النقر المكرر من إنشاء شهادتين."""
    with tx() as con:
        req = con.execute("SELECT * FROM certificate_requests WHERE id=?", (request_id,)).fetchone()
        if not req or req["status"] != "pending":
            return None, "not_pending"
        student = con.execute("SELECT * FROM students WHERE id=?", (req["student_id"],)).fetchone()
        course = con.execute("SELECT * FROM courses WHERE id=?", (req["course_id"],)).fetchone()
        if not student or not course:
            return None, "missing_source"
        cert = con.execute("""SELECT * FROM certificates WHERE telegram_id=? AND course_id=? AND kind='completion'
                              AND status='active' ORDER BY id DESC LIMIT 1""",
                           (student["telegram_id"], course["id"])).fetchone()
        if not cert:
            code = "LMHA-" + "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=7))
            cur = con.execute("""INSERT INTO certificates(telegram_id,course_id,code,created_at,student_name,
                             course_title,grade,kind,status) VALUES(?,?,?,?,?,?,?,'completion','active')""",
                              (student["telegram_id"], course["id"], code, now(), student["full_name"],
                               course["title"], req["grade"]))
            cert = con.execute("SELECT * FROM certificates WHERE id=?", (cur.lastrowid,)).fetchone()
        con.execute("""UPDATE certificate_requests SET status='issued', reviewed_at=?, reviewed_by=?, certificate_id=?
                       WHERE id=? AND status='pending'""",
                    (now(), int(reviewer_id or 0), cert["id"], request_id))
    _v12_audit(reviewer_id, "certificate_request_approved", "certificate_request", request_id)
    return dict(cert), "issued"


def _valid_certificate_pdf(path):
    """Strictly validate the certificate PDF before caching or sending it."""
    if not path or not os.path.isfile(path):
        return False
    try:
        if os.path.getsize(path) < 800:
            return False
        with open(path, "rb") as handle:
            return handle.read(5) == b"%PDF-"
    except (OSError, ValueError):
        return False


async def _deliver_v12_certificate(bot, student, cert, bot_user):
    # أعد بناء PDF دائماً لضمان استخدام أحدث قالب وعدم إعادة إرسال تصميم قديم مخزّن.
    # V14.8.0: توليد PDF خارج حلقة الأحداث — كان يجمد الأكاديمية كلها ثوانٍ
    # (خاصة مع الاعتماد الأوتوماتيكي لحظة إنهاء امتحان الطالب).
    _kind = (cert.get("kind") if isinstance(cert, dict) else cert["kind"]) or "completion"
    path = await asyncio.to_thread(
        build_certificate_pdf, cert["student_name"], cert["course_title"],
        cert["code"], cert["grade"], bot_user, kind=_kind)
    if path and _valid_certificate_pdf(path):
        q("UPDATE certificates SET pdf_path=? WHERE id=?", (path, cert["id"]))
    else:
        path = None
    msg = (f"🏆 مبروك {student['full_name']}!\nتم اعتماد طلب شهادة إتمام دورة «{cert['course_title']}»."
           f"\n\n🔑 رقم الشهادة: {cert['code']}\nيمكن التحقق منها عبر /verify")
    try:
        if not path or not os.path.isfile(path) or os.path.getsize(path) < 800:
            raise RuntimeError("لم يتم إنشاء ملف PDF صالح للشهادة")
        with open(path, "rb") as f:
            header = f.read(5)
            f.seek(0)
            if header != b"%PDF-":
                raise RuntimeError("ملف الشهادة ليس PDF صالحاً")
            await bot.send_document(student["telegram_id"], f, caption=msg,
                                    filename=f"LAMHAH_Certificate_{cert['code']}.pdf", protect_content=False)
    except Exception as exc:
        log.exception("تعذر تجهيز أو إرسال شهادة V12: %s", exc)
        await notify_admins(bot, f"⚠️ تعذر إرسال ملف شهادة {cert['code']} للطالب {student['full_name']}.\nالتفاصيل: {str(exc)[:250]}")
        await notify(bot, student["telegram_id"], msg + "\nحدث عارض تقني أثناء إرسال الملف؛ تم تنبيه الإدارة لمتابعته.")


async def maybe_issue_certificate(bot, sid, cid, bot_user):
    """إنشاء طلب شهادة بعد تحقق الإكمال؛ لا يصدر تلقائياً إلا بإعداد صريح."""
    student, course, grade = _certificate_eligibility(sid, cid)
    if not student:
        return
    existing = q("SELECT * FROM certificates WHERE telegram_id=? AND course_id=? AND kind='completion' AND status='active'",
                 (student["telegram_id"], cid), "one")
    if existing:
        return
    pending = q("SELECT * FROM certificate_requests WHERE student_id=? AND course_id=? AND status='pending'",
                (sid, cid), "one")
    if pending:
        return
    with tx() as con:
        cur = con.execute("""INSERT OR IGNORE INTO certificate_requests(student_id,course_id,instructor_id,course_title_snapshot,
                         grade,completed_at,status,requested_at) VALUES(?,?,?,?,?,?,'pending',?)""",
                          (sid, cid, course["instructor_id"], course["title"], grade, now(), now()))
        request_row = con.execute("SELECT id FROM certificate_requests WHERE student_id=? AND course_id=? AND status='pending'",
                                  (sid, cid)).fetchone()
        if not request_row or cur.rowcount == 0:
            return
        req_id = request_row["id"]
    auto = get_setting("v12_auto_approve_certificates", "0") == "1"
    if auto:
        cert, state = _issue_certificate_from_request(req_id, ADMIN_ID)
        if cert:
            await _deliver_v12_certificate(bot, student, cert, bot_user)
        return
    _v12_audit(student["telegram_id"], "certificate_requested", "certificate_request", req_id)
    await notify(bot, student["telegram_id"],
                 f"🎓 اكتملت متطلبات دورة «{course['title']}» بنجاح.\nتم إرسال طلب شهادتك إلى الإدارة للمراجعة، وسنبلغك بالقرار.")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ اعتماد وإصدار", style="success", callback_data=f"v12cert:{req_id}:ok"),
                                InlineKeyboardButton("❌ رفض الطلب", style="danger", callback_data=f"v12cert:{req_id}:no")]])
    await notify_staff(bot, f"🎓 طلب شهادة جديد #{req_id}\nالطالب: {student['full_name']}\nالدورة: {course['title']}\nالمدرب: {student_by_id(course['instructor_id'])['full_name'] if course['instructor_id'] and student_by_id(course['instructor_id']) else '—'}",
                       kb, key="certs")

# =====================================================================
#  مساعد لمحة الذكي (واجهة اختيارية للذكاء الاصطناعي + بحث محلي دائماً)
# =====================================================================
def _catalog_text():
    lines = []
    for c in courses_published()[:30]:
        price = "مجانية" if not c["price"] else money(c["price"])
        lines.append(f"- {c['title']} ({price}) — {LEVELS.get(c['level'] or 'beginner', '')}")
    return "\n".join(lines) or "لا توجد دورات منشورة بعد."


def _offline_answer(question):
    raw_tokens = [t for t in re.split(r"[\s،,.؟?!:;]+", question or "") if len(t) >= 3]
    tokens = []
    for t in raw_tokens:
        tokens.append(t)
        if t.startswith("ال") and len(t) >= 5:
            tokens.append(t[2:])  # «الدورة» تطابق «دورة»
        if t.endswith("ة") and len(t) >= 4:
            tokens.append(t[:-1])
    tokens = list(dict.fromkeys(tokens))[:8]
    found_c, found_l = [], []
    for t in tokens[:6]:
        like = f"%{t}%"
        found_c += q("""SELECT * FROM courses WHERE is_published=1 AND approval='approved'
                     AND (title LIKE ? OR description LIKE ? OR goals LIKE ?) LIMIT 4""",
                     (like, like, like), "all")
        found_l += q("""SELECT l.*, c.title AS ctitle FROM lessons l JOIN courses c ON c.id=l.course_id
                     WHERE l.title LIKE ? OR l.content LIKE ? LIMIT 4""", (like, like), "all")

    def uniq(rows, k):
        seen, out = set(), []
        for r in rows:
            if r[k] not in seen:
                seen.add(r[k])
                out.append(r)
        return out

    found_c, found_l = uniq(found_c, "id"), uniq(found_l, "id")
    parts = ["🔎 مساعد لمحة المحلي: هذه نتائج بحث بالكلمات المفتاحية داخل محتوى الأكاديمية (ليس رداً مولداً بالذكاء الاصطناعي):"]
    if found_c:
        parts.append("\n📚 دورات ذات صلة:")
        for c in found_c[:5]:
            price = "مجانية" if not c["price"] else money(c["price"])
            parts.append(f"• {c['title']} — {price}")
    if found_l:
        parts.append("\n📖 دروس ذات صلة:")
        for l in found_l[:5]:
            snippet = (l["content"] or "")[:160].replace("\n", " ")
            parts.append(f"• [{l['ctitle']}] {l['title']}: {snippet}…")
    if not (found_c or found_l):
        parts.append("\nلم أعثر على مطابقة مباشرة. جرّب كلمات أخرى، أو تصفح «✨📚 استكشف الدورات» من القائمة.")
    support = get_setting("support_handle", str(ADMIN_ID))
    parts.append(f"\nلمزيد من المساعدة: ☎️ الدعم الفني المباشر في القائمة، أو تواصل مع الإدارة: @{support if not support.isdigit() else support}")
    return "\n".join(parts)


def ai_answer(question):
    question = (question or "").strip()
    if not question:
        return "اكتب سؤالك وسأساعدك 🤖"
    if AI_BASE and AI_KEY:
        payload = {
            "model": AI_MODEL or "gpt-4o-mini",
            "temperature": 0.4,
            "messages": [
                {"role": "system", "content":
                    "أنت «مساعد لمحة» الذكي داخل أكاديمية لمحة على تيليجرام. "
                    "أجب بالعربية بإيجاز ووضوح عن أسئلة الطلاب المتعلقة بالدورات والمقررات والتعلم فقط. "
                    "إن كان السؤال خارج النطاق فوجّهه بلطف لقوائم الأكاديمية. "
                    "قائمة الدورات الحالية:\n" + _catalog_text()},
                {"role": "user", "content": question[:3500]},
            ],
        }
        try:
            req = urllib.request.Request(
                AI_BASE + "/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Authorization": f"Bearer {AI_KEY}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=40) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
            if content:
                return content.strip()
        except Exception as exc:
            log.warning("مساعد الذكاء الاصطناعي غير متاح، سأستخدم البحث المحلي: %s", exc)
    return _offline_answer(question)
# =====================================================================
#  أوامر عامة + تجربة الطالب الكاملة
# =====================================================================

# ------------------------- أوامر عامة -------------------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _start_core(update, context, from_conversation=False)


async def cmd_start_reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """يُستخدم كـ fallback داخل المحادثات: إعادة ضبط كاملة ثم القائمة."""
    clear_pseudo(context)
    context.user_data.pop("payment_course", None)
    context.user_data.pop("payment_plan", None)
    await _start_core(update, context, from_conversation=True)
    return ConversationHandler.END


async def _start_core(update, context, from_conversation=False):
    u = update.effective_user
    args = getattr(context, "args", None) or []
    # روابط الإحالة والتحقق العميقة
    for a in args:
        if a.startswith("ref_"):
            code = a[4:]
            ref = q("SELECT * FROM students WHERE ref_code=?", (code,), "one")
            s = get_student(u.id)
            if ref and not s:
                context.user_data["pending_ref"] = ref["id"]
            elif ref and s and not s["referred_by"] and ref["id"] != s["id"]:
                pass  # الإحالة للمسجلين جدد فقط (ضد التلاعب)
        elif a.startswith("verify_"):
            await _verify_and_reply(update, a[7:])
    name = get_setting("bot_name", DEFAULT_BOT_NAME)
    if is_admin(u.id):
        clear_pseudo(context)
        await admin_panel_msg(update, context)
        return
    s = get_student(u.id)
    if s and is_banned(u.id):
        await update.message.reply_text("⛔ حسابك موقوف حالياً. تواصل مع الدعم الفني.")
        return
    r = role_of(u.id)
    if r == "instructor":
        n_pending = q("SELECT COUNT(*) AS c FROM courses WHERE approval='pending' AND instructor_id=?", (s["id"],), "one")["c"] if s else 0
        await send_menu_dashboard(
            update.message,
            EliteHTML(f"🧑‍🏫 أهلاً بك يا <b>{_elite_esc(s['full_name'])}</b> — لوحة المدرب الملكية\n"
                      f"⏳ دوراتك قيد المراجعة: <b>{n_pending}</b>"),
            INSTRUCTOR_KB, "instructor")
        return
    if r == "supervisor":
        await send_menu_dashboard(
            update.message,
            elite_card("مساحة الإشراف", "أهلاً بك في مساحة المشرف الفاخرة",
                       [elite_stat("الصلاحيات", "الأقسام المصرح بها فقط", "🛡")],
                       ["✦ تظهر هنا أدوات الإشراف الممنوحة لحسابك فقط."],
                       "أكاديمية لمحة التعليمية", icon="🛡"),
            _menu_keyboard_for(u.id, s), "supervisor")
        return
    if s:
        # رسالة ترحيب ذكية قابلة للتخصيص من إعدادات الأكاديمية
        tpl = get_setting("welcome_text", "") or f"أهلاً بك مجدداً يا {{name}} 🎓"
        msg = tpl.replace("{name}", s["full_name"]).replace("{academy}", name).replace("{date}", today())
    else:
        msg = EliteHTML(f"🎓 أهلاً بك في <b>{_elite_esc(name)}</b>!\n\n"
                        "✨ منصة تعليمية متكاملة: دورات ودروس واختبارات وشهادات معتمدة.\n"
                        "للانضمام اضغط «✍️ التسجيل والانضمام» 👇")
        await send_branded_panel(update.message, msg, REGISTER_KB)
        return
    await send_menu_dashboard(update.message, msg, _menu_keyboard_for(u.id, s), "student")


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    clear_pseudo(context)
    context.user_data.pop("payment_course", None)
    context.user_data.pop("payment_plan", None)
    u = update.effective_user
    kb = _menu_keyboard_for(u.id, None if is_admin(u.id) else get_student(u.id))
    await update.message.reply_text("تم إلغاء العملية.", reply_markup=kb)
    return ConversationHandler.END


async def conv_cancel_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await cmd_cancel(update, context)
    return ConversationHandler.END


async def cmd_lang(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if is_admin(update.effective_user.id):
        await update.message.reply_text("🌐 لغة حساب الإدارة تُدار من إعدادات الإدارة.", reply_markup=ADMIN_KB)
        return
    s = get_student(update.effective_user.id)
    if not s:
        await update.message.reply_text("📝 سجّل أولاً لتغيير اللغة.", reply_markup=REGISTER_KB)
        return
    new_lang = "en" if (s["lang"] or "ar") == "ar" else "ar"
    q("UPDATE students SET lang=? WHERE id=?", (new_lang, s["id"]))
    msg = "🌐 تم تغيير اللغة إلى العربية." if new_lang == "ar" else "🌐 Language switched to English."
    await update.message.reply_text(msg, reply_markup=_menu_keyboard_for(update.effective_user.id, get_student(update.effective_user.id)))


def _verify_result_text(code):
    """بناء نص نتيجة التحقق (صحيح/ملغاة/غير موجودة) — يُستعمل بالأمر والرمز المجرد معاً."""
    code = (code or "").strip().upper()
    row = q("SELECT * FROM certificates WHERE code=?", (code,), "one")
    if not row:
        return None
    status = (row["status"] or "active")
    kind = row["kind"] or "completion"
    if status == "revoked":
        head = "⛔ هذه الشهادة ملغاة وغير معتمدة حالياً"
    elif status == "suspended":
        head = "⏸ هذه الشهادة موقوفة مؤقتاً ولا يمكن اعتمادها حالياً"
    elif status == "replaced":
        head = "♻️ هذه الشهادة أُعيد إصدارها برقم جديد (هذا الرقم لم يعد سارياً)"
    else:
        head = "✅ شهادة صحيحة وموثقة"
    lines = [head, "",
             f"🏷 النوع: {'شهادة حضور' if kind == 'attendance' else 'شهادة إتمام دورة'}",
             f"🏆 الرقم: {row['code']}",
             f"👤 الطالب: {row['student_name'] or '—'}",
             f"🎓 الدورة: {row['course_title'] or '—'}",
             f"📅 تاريخ الإصدار: {row['created_at']}"]
    if row["grade"] is not None:
        try:
            gv = float(row["grade"])
            gl = (" — تقدير ممتاز" if gv >= 90 else " — تقدير جيد جداً" if gv >= 80
                  else " — تقدير جيد" if gv >= 70 else " — تقدير مقبول")
        except Exception:
            gl = ""
        lines.append(f"📊 الدرجة: {fmt_amt(row['grade'])}%{gl}")
    if status == "revoked":
        lines.append(f"\nسبب الإلغاء: {row['revoke_reason'] or '—'}")
    return "\n".join(lines)


async def _verify_and_reply(update, code):
    text = _verify_result_text(code)
    if text:
        await update.message.reply_text(text)
    else:
        await update.message.reply_text("❌ لا توجد شهادة مسجلة بهذا الرقم. تأكد من الكود وحاول مجدداً.")


async def cmd_verify(update: Update, context: ContextTypes.DEFAULT_TYPE):
    code = " ".join(context.args or []).strip()
    if not code:
        await update.message.reply_text("استخدم: /verify LMHA-XXXXXXX")
        return
    await _verify_and_reply(update, code)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "ℹ️ أوامر أكاديمية لمحة:\n"
        "/start — القائمة الرئيسية وإعادة الضبط\n"
        "/register — التسجيل\n"
        "/lang — عربي/English\n"
        "/verify LMHA-XXXXXXX — التحقق من شهادة (متاح للجميع)\n"
        "/myid — معرفك الرقمي\n"
        "/cancel — إلغاء العملية الجارية\n"
        "أزرار القائمة تعطيك كل شيء: الدورات، الاختبارات، المحفظة، الإحالات…")


async def cmd_myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"🆔 معرفك: {update.effective_user.id}")


async def cmd_backup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    # V14.8.0 — صدق كامل: النسخ خارج حلقة الأحداث، والفشل يُعلن بسببه الحقيقي
    # بدل رسالة نجاح كاذبة كانت تخدع المالك بوجود نسخة غير موجودة.
    path = await asyncio.to_thread(backup_db, "manual")
    if path and os.path.getsize(path) < 45 * 1024 * 1024:
        await update.message.reply_document(open(path, "rb"), caption="💾 نسخة احتياطية كاملة")
    elif path:
        await update.message.reply_text(
            "💾 تم إنشاء النسخة في مجلد backups على السيرفر.\n"
            f"📦 الملف: {os.path.basename(path)}\nحجمه يتجاوز حد الإرسال المباشر في تيليجرام.")
    else:
        await update.message.reply_text(elite_card(
            "⛔ فشل إنشاء النسخة الاحتياطية", "لم تُنشأ أي نسخة — لا شيء حُفظ",
            [elite_stat("السبب التقني", (BACKUP_LAST_ERROR or "غير معروف")[:180], "🧯")],
            ["✦ أعد المحاولة بعد لحظات؛ وإن تكرر فافحص اتصال قاعدة البيانات من «🖥 مركز تشغيل الأكاديمية».",
             "✦ لن تُنقل بياناتك — الفشل يعني ببساطة أن العملية لم تكتمل."],
            "أكاديمية لمحة التعليمية • النسخ الاحتياطي", icon="🛡"), parse_mode=ParseMode.HTML)


def need_student(update):
    s = get_student(update.effective_user.id)
    if not s:
        raise NeedRegister()
    return s


class NeedRegister(Exception):
    pass


async def guest_or_banned_reply(update):
    u = update.effective_user
    if is_admin(u.id):
        msg = "👑 هذا حساب إدارة، وواجهة الطالب غير متاحة لحسابات الإدارة."
        if getattr(update, "message", None):
            await update.message.reply_text(msg, reply_markup=ADMIN_KB)
        elif getattr(update, "callback_query", None):
            await update.callback_query.answer(msg, show_alert=True)
        return True
    if is_banned(u.id):
        # V15.0.0 — يستخدم effective_message: كان يفترض update.message فينهار على تحديثات الأزرار
        msg = "⛔ حسابك موقوف. تواصل مع الدعم الفني."
        em = update.effective_message
        if em is not None:
            try:
                await em.reply_text(msg)
            except Exception:
                pass
        elif getattr(update, "callback_query", None):
            try:
                await update.callback_query.answer(msg, show_alert=True)
            except Exception:
                pass
        return True
    if not get_student(u.id):
        msg = "📝 سجّل أولاً من زر «✍️ التسجيل والانضمام»."
        em = update.effective_message
        if em is not None:
            await em.reply_text(msg, reply_markup=REGISTER_KB)
        else:
            try:
                await update.callback_query.answer(msg, show_alert=True)
            except Exception:
                pass
        return True
    return False

# ------------------------- التسجيل -------------------------
async def register_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    clear_pseudo(context)
    if is_admin(update.effective_user.id):
        await update.effective_message.reply_text(
            "👑 هذا حساب إدارة، ولا يمكن تسجيله أو فتح واجهة طالب به.",
            reply_markup=ADMIN_KB if ((dict(get_student(update.effective_user.id)) or {}).get("lang", "ar") if get_student(update.effective_user.id) else "ar") == "ar" else ADMIN_KB_EN)
        return ConversationHandler.END
    s = get_student(update.effective_user.id)
    if s:
        await account_view(update, context)
        return ConversationHandler.END
    await update.message.reply_text("اكتب اسمك الكامل:", reply_markup=ReplyKeyboardRemove())
    return NAME


async def save_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if is_admin(update.effective_user.id):
        clear_pseudo(context)
        await update.message.reply_text("⛔ لا يمكن تسجيل حساب الإدارة كطالب.", reply_markup=ADMIN_KB)
        return ConversationHandler.END
    name = (update.message.text or "").strip()
    if name in CANCEL_WORDS:
        clear_pseudo(context)
        await update.message.reply_text("أُلغي التسجيل — لم يُحفظ شيء.",
                                        reply_markup=REGISTER_KB)
        return ConversationHandler.END
    if len(name) < 2:
        await update.message.reply_text("اكتب اسماً صحيحاً (حرفان على الأقل):")
        return NAME
    context.user_data["reg_name"] = name
    await update.message.reply_text("اكتب رقم هاتفك مع مفتاح الدولة (مثال: +9677xxxxxxx):")
    return PHONE


async def save_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if is_admin(update.effective_user.id):
        clear_pseudo(context)
        await update.message.reply_text("⛔ لا يمكن تسجيل حساب الإدارة كطالب.", reply_markup=ADMIN_KB)
        return ConversationHandler.END
    phone = (update.message.text or "").strip()
    if len(re.sub(r"\D", "", phone)) < 7:
        await update.message.reply_text("رقم الهاتف غير مكتمل، حاول مجدداً:")
        return PHONE
    context.user_data["reg_phone"] = phone
    await update.message.reply_text("اختر دولتك:", reply_markup=COUNTRY_KEYBOARD)
    return COUNTRY


async def save_country(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if is_admin(update.effective_user.id):
        clear_pseudo(context)
        await update.message.reply_text("⛔ لا يمكن تسجيل حساب الإدارة كطالب.", reply_markup=ADMIN_KB)
        return ConversationHandler.END
    country = (update.message.text or "").strip()
    ud = context.user_data
    if country == "🌍 دولة أخرى" and not ud.get("other_country"):
        ud["other_country"] = True
        await update.message.reply_text("اكتب اسم دولتك:")
        return COUNTRY
    if not ud.get("other_country") and not any(country in row for row in COUNTRIES):
        await update.message.reply_text("اختر دولة من الأزرار.")
        return COUNTRY
    ud.pop("other_country", None)
    u = update.effective_user
    referred = ud.pop("pending_ref", None)
    row = register_student(u, ud.pop("reg_name"), ud.pop("reg_phone"), country, referred)
    if referred:
        ref = student_by_id(referred)
        if ref:
            await notify(context.bot, ref["telegram_id"],
                         f"🎉 صديق جديد انضم عبر رابطك: {row['full_name']}\n"
                         "ستحصل على مكافأة عند شرائه أي دورة مدفوعة!")
    await update.message.reply_text(
        "✅ اكتمل تسجيلك في أكاديمية لمحة!\n\n"
        "• تصفح «✨📚 استكشف الدورات» للبدء\n"
        "• رابط الإحالة الخاص بك في «🎁 دعوة صديق»",
        reply_markup=_menu_keyboard_for(u.id, row))
    return ConversationHandler.END

# ------------------------- قوائم الطالب -------------------------
def _course_ctx(course):
    """حساب معلومات البطاقة من قاعدة البيانات الفعلية (لا بيانات مفترضة)."""
    avg, cnt = course_rating(course["id"])
    instructor = instructor_name(course)
    student_row = student_by_id(course["instructor_id"]) if course["instructor_id"] else None
    n_active = q("SELECT COUNT(*) AS c FROM enrollments WHERE course_id=? AND status='active'",
                 (course["id"],), "one")["c"]
    return {
        "instructor": instructor,
        "instructor_bio": (student_row["bio"] or "") if student_row else "",
        "lessons_n": lessons_count(course["id"]),
        "modules_n": len(modules_of(course["id"])),
        "duration": f"{fmt_amt(course['duration_hours'])} ساعة" if course["duration_hours"] else "مرنة",
        "price": "مجانية" if not course["price"] else money(course["price"]),
        "students": f"{n_active} مسجل",
        "seats": (f"{course_seats_left(course)} متبقي" if course_seats_left(course) is not None else ""),
        "reg_state": course_registration_state(course) or "",
        "rating": f"{avg} / 5 · {cnt} تقييم" if cnt else "",
        "tier": TIERS.get(course["sub_tier"], "") if course["sub_tier"] else "",
    }


def elite_empty(icon, title, subtitle, lines):
    """V15.0.0 — الحالة الفارغة الملكية الموحدة: بطاقة أنيقة موجِّهة بدل سطرين جافين."""
    return elite_card(title, subtitle, [elite_stat("الحالة", "يُجهَّز الآن", icon)], list(lines or []),
                      "أكاديمية لمحة التعليمية", icon=icon)


async def libopen_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """V15.0.0 — عودة أنيقة إلى المكتبة من زر شفاف داخل أي مادة."""
    qry = update.callback_query
    await qry.answer()
    await library_view(make_eff_update(qry), context)


async def search_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """🔍 V15.0.0 — البحث الشامل (اقتراح المالك): كلمة واحدة تمسح الدورات
    والمكتبة واختبارات دوراتك — بدل التنقل بين ستة أقسام."""
    if await guest_or_banned_reply(update):
        return
    context.user_data["ps:search"] = {"stage": 1}
    await update.message.reply_text(elite_card(
        "البحث الشامل", "كلمة واحدة تفتح لك كل الأكاديمية",
        [elite_stat("نطاق البحث", "دورات · مكتبة · اختبارات دوراتك", "🔍")],
        ["✦ أرسل كلمة أو جزءاً من العنوان الآن (أو «إلغاء»)."],
        "أكاديمية لمحة التعليمية • البحث", icon="🔍"), parse_mode=ParseMode.HTML)


async def ps_search(update, context, payload):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:search", None)
    if text in CANCEL_WORDS:
        await update.message.reply_text("أُلغي البحث.",
                                        reply_markup=_menu_keyboard_for(update.effective_user.id, get_student(update.effective_user.id)))
        return
    if len(text) < 2:
        await update.message.reply_text("اكتب كلمة من حرفين على الأقل، أو «إلغاء».")
        return
    s = get_student(update.effective_user.id)
    pat = f"%{_like_escape(text)}%"
    courses = q("""SELECT id,title,price FROM courses WHERE is_published=1 AND approval='approved'
                AND COALESCE(archived,0)=0 AND title LIKE ? ORDER BY id DESC LIMIT 8""", (pat,), "all")
    library = q("SELECT id,title FROM library_items WHERE title LIKE ? ORDER BY id DESC LIMIT 6",
                (pat,), "all")
    exams = []
    if s:
        exams = q("""SELECT e.id, e.title FROM exams e
                  JOIN enrollments en ON en.course_id=e.course_id AND en.student_id=? AND en.status='active'
                  WHERE e.title LIKE ? ORDER BY e.id DESC LIMIT 6""", (s["id"], pat), "all")
    kb = []
    lines = [f"🔍 نتائج البحث عن «{text}»", ""]
    if courses:
        lines.append("🎓 الدورات المطابقة:")
        for c in courses:
            tag = "مجانية" if not c["price"] else money(c["price"])
            lines.append(f"• {c['title']} · {tag}")
            kb.append([InlineKeyboardButton(f"🎓 {c['title'][:32]}", style="primary", callback_data=f"crs:{c['id']}")])
    if library:
        lines.append("📖 من المكتبة الرقمية:")
        for li in library:
            lines.append(f"• {li['title']}")
            kb.append([InlineKeyboardButton(f"📖 {li['title'][:32]}", style="primary", callback_data=f"libi:{li['id']}")])
    if exams:
        lines.append("🧠 اختبارات دوراتك:")
        for e in exams:
            lines.append(f"• {e['title']}")
            kb.append([InlineKeyboardButton(f"🧠 {e['title'][:32]}", style="primary", callback_data=f"exi:{e['id']}")])
    if not kb:
        await update.message.reply_text(elite_card(
            "لا نتائج مطابقة", f"لا شيء يطابق «{text}» حالياً",
            [elite_stat("النتيجة", "0", "🔍")],
            ["✦ جرّب كلمة أقصر أو جزءاً من العنوان.",
             "✦ وإن كنت تبحث عن محتوى غير متوفر فاطلبه من الدعم الفني وسنوفره بإذن الله."],
            "أكاديمية لمحة التعليمية • البحث", icon="🔍"), parse_mode=ParseMode.HTML)
        return
    kb.append([InlineKeyboardButton("🔁 بحث جديد — اضغط 🔍 من القائمة", style="success", callback_data="noop")])
    await update.message.reply_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(kb))


async def topsrefresh_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """V15.0.0 — تحديث لوحة الشرف من زر شفاف."""
    qry = update.callback_query
    await qry.answer("🔄 حُدِّثت اللوحة", show_alert=False)
    await tops_view(make_eff_update(qry), context)


def _course_button_tag(c):
    """زر كتالوج نظيف فاخر: الاسم + السعر بلا أي إيموجي."""
    tag = "مجانية" if not c["price"] else money(c["price"])
    return f"{c['title'][:26]} · {tag}"


CATALOG_PAGE_SIZE = 8


async def student_courses_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await guest_or_banned_reply(update):
        return
    await _render_catalog(update, page=1)


async def catalog_page_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ترقيم كتالوج الدورات: cat:<page> — استجابة فورية بلا حمولة زائدة.
    (V14.3.0: كان يمرَّر CallbackQuery الخام إلى lux_screen فتنهار أزرار
    «التالي/السابق» بصمت — نمرر التحديث الكامل الذي يفهمه lux_screen)."""
    qry = update.callback_query
    try:
        await qry.answer()
    except Exception:
        pass
    try:
        page = max(1, int(qry.data.split(":", 1)[1]))
    except Exception:
        page = 1
    await _render_catalog(update, page=page)


async def _render_catalog(update, page=1):
    """بناء كتالوج الدورات المُرقّم — ثمانية برامج في الصفحة الواحدة."""
    rows = courses_published()
    if not rows:
        await update.message.reply_text("لا توجد دورات متاحة حالياً، تابعنا قريباً.",
                                        reply_markup=_menu_keyboard_for(update.effective_user.id, get_student(update.effective_user.id)))
        return
    pages = max(1, (len(rows) + CATALOG_PAGE_SIZE - 1) // CATALOG_PAGE_SIZE)
    page = min(max(1, page), pages)
    chunk = rows[(page - 1) * CATALOG_PAGE_SIZE: page * CATALOG_PAGE_SIZE]
    kb = []
    for i in range(0, len(chunk), 2):
        line = []
        for c in chunk[i:i + 2]:
            line.append(InlineKeyboardButton(_course_button_tag(c), callback_data=f"crs:{c['id']}"))
        kb.append(line)
    nav = []
    if page > 1:
        nav.append(InlineKeyboardButton("السابق", style="primary", callback_data=f"cat:{page - 1}"))
    if page < pages:
        nav.append(InlineKeyboardButton("التالي", style="primary", callback_data=f"cat:{page + 1}"))
    if nav:
        kb.append(nav)
    await lux_screen(update, ui.courses_catalog_html(len(rows), page=page, pages=pages),
                     kb=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)


def _course_card_sync(cid, uid):
    """V15.0.0 — بناء بطاقة الدورة كاملة خارج حلقة الأحداث: كانت 13-15 استعلاماً
    متتالياً تجمد الجميع ~ثانية مع كل ضغطة. الآن رحلة واحدة في خيط عامل."""
    course = course_by_id(cid)
    if not course or not (course["is_published"] and course["approval"] == "approved"):
        return None
    s = get_student(uid)
    enrolled = bool(s and is_enrolled(s["id"], cid))
    progress_html = ""
    if enrolled:
        viewed, total, pct = course_progress(s["id"], cid)
        progress_html = ui.course_progress_html(viewed, total, pct)
    html = ui.course_card_html(course, _course_ctx(course), progress_html=progress_html)
    kb = student_course_kb(course, enrolled, s["id"] if enrolled and s else None)
    return html, kb


async def course_card_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    try:
        await qry.answer()
    except Exception:
        pass
    uid = qry.from_user.id
    if is_banned(uid):
        await qry.answer("حسابك موقوف", show_alert=True)
        return
    cid = int(qry.data.split(":")[1])
    data = await asyncio.to_thread(_course_card_sync, cid, uid)
    if not data:
        await qry.answer("الدورة غير متاحة", show_alert=True)
        return
    html, kb = data
    await swap(qry, html, kb, parse_mode=ParseMode.HTML)


async def sharec_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """🔗 مشاركة الدورة مع صديق (V14.8.0 — من طلب المالك): بطاقة ملكية قابلة
    لإعادة التوجيه تحمل رابط إحالة الطالب — صديقه ينضم فتُسجّل إحالته تلقائياً."""
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    if not s:
        await qry.answer("يلزم حساب طالب أولاً", show_alert=True)
        return
    cid = int(qry.data.split(":")[1])
    course = course_by_id(cid)
    if not course or not (course["is_published"] and course["approval"] == "approved"):
        await qry.answer("الدورة غير متاحة للمشاركة", show_alert=True)
        return
    bu = bot_username(context)
    code = ensure_ref_code(s)
    link = f"https://t.me/{bu}?start=ref_{code}" if bu else f"ابحث عن البوت في تيليجرام وادخل بالكود: {code}"
    price = "مجانية" if not course["price"] else money(course["price"])
    desc = (course["description"] or "").strip()[:280]
    card = EliteHTML(
        ELITE_BRAND + "\n" + ELITE_RULE + "\n"
        "🎓 <b>" + _elite_esc(course["title"]) + "</b>\n"
        "<i>برنامج تعليمي معتمد من أكاديمية لمحة التعليمية</i>\n"
        + (f"<blockquote expandable>{_elite_esc(desc)}</blockquote>\n" if desc else "")
        + f"🎯 المستوى: <b>{_elite_esc(LEVELS.get(course['level'] or 'beginner', 'مبتدئ'))}</b>\n"
        + f"💎 الاستثمار: <b>{_elite_esc(price)}</b>\n"
        + ELITE_THIN_RULE + "\n"
        + "👑 <b>انضم الآن عبر هذا الرابط:</b>\n"
        + f"<code>{_elite_esc(link)}</code>\n\n"
        + "✨ انسخها أو أعد توجيهها لصديق — يبدأ رحلته وتُسجّل إحالتك لك تلقائياً.")
    try:
        await context.bot.send_message(qry.message.chat_id, card, parse_mode=ParseMode.HTML, protect_content=False)
        await qry.answer("بطاقة المشاركة جاهزة أسفل الشاشة ✨ أرسلها لصديقك", show_alert=False)
    except Exception:
        await qry.answer("تعذر تجهيز بطاقة المشاركة الآن", show_alert=True)


async def certificate_request_student_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    s = get_student(qry.from_user.id)
    try:
        cid = int((qry.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await swap(qry, elite_card("تعذر تنفيذ الطلب", "زر غير صالح أو منتهي الصلاحية.", [], [], "أكاديمية لمحة التعليمية • الشهادات"))
        return
    course = course_by_id(cid)
    if not s or not course or not is_enrolled(s["id"], cid):
        await swap(qry, elite_card("تعذر إصدار الشهادة", "تأكد من تسجيلك في الدورة بالحساب نفسه.", [], [], "أكاديمية لمحة التعليمية • الشهادات"))
        return
    done, total, pct = course_progress(s["id"], cid)
    if total <= 0 or done < total or pct < 100:
        await swap(qry, elite_card("الدورة لم تكتمل بعد", "أكمل جميع الدروس المطلوبة أولاً.",
            [elite_stat("التقدم", f"{pct}%", "◷"), elite_stat("الدروس المكتملة", f"{done}/{total}", "▤")], [], "أكاديمية لمحة التعليمية • الشهادات"))
        return
    if not int(course["cert_enabled"] or 0):
        await swap(qry, elite_card("الشهادة غير مفعّلة", "إصدار الشهادة لهذه الدورة غير مفعّل حالياً. تواصل مع الإدارة.", [], [], "أكاديمية لمحة التعليمية • الشهادات"))
        return
    student, eligible_course, grade = _certificate_eligibility(s["id"], cid)
    if not student:
        await swap(qry, elite_card("متطلب إضافي مطلوب", "قد تتطلب هذه الدورة اجتياز الاختبار النهائي قبل طلب الشهادة.", [], [], "أكاديمية لمحة التعليمية • الشهادات"))
        return
    existing = q("SELECT * FROM certificates WHERE telegram_id=? AND course_id=? AND kind='completion' AND status='active' ORDER BY id DESC LIMIT 1",
                 (s["telegram_id"], cid), "one")
    if existing:
        await swap(qry, elite_card("شهادتك جاهزة", course["title"],
            [elite_stat("رقم الشهادة", existing["code"], "🔑"), elite_stat("الحالة", "صادرة", "✓")],
            ["يمكنك فتح قسم شهاداتي لعرض الشهادة أو تنزيلها."], "أكاديمية لمحة التعليمية • الشهادات"),
            InlineKeyboardMarkup([[InlineKeyboardButton("📜 شهاداتي", style="primary", callback_data="certlist")]]))
        return
    pending = q("SELECT id FROM certificate_requests WHERE student_id=? AND course_id=? AND status='pending' ORDER BY id DESC LIMIT 1",
                (s["id"], cid), "one")
    if pending:
        await swap(qry, elite_card("طلبك قيد المراجعة", course["title"],
            [elite_stat("رقم الطلب", f"#{pending['id']}", "◆"), elite_stat("الحالة", "بانتظار الإدارة", "◷")],
            ["لا تحتاج إلى إرسال طلب آخر. سنبلغك فور اعتماد الشهادة."], "أكاديمية لمحة التعليمية • الشهادات"))
        return
    try:
        with tx() as con:
            cur = con.execute("""INSERT INTO certificate_requests(student_id,course_id,instructor_id,course_title_snapshot,
                grade,completed_at,status,requested_at) VALUES(?,?,?,?,?,?,'pending',?)""",
                (s["id"], cid, course["instructor_id"], course["title"], grade, now(), now()))
            request_id = cur.lastrowid
    except Exception as exc:
        log.exception("certificate request insert failed: student=%s course=%s", s["id"], cid)
        await swap(qry, elite_card("تعذر تسجيل طلب الشهادة", "حدث خلل في قاعدة البيانات ولم يتم إرسال الطلب. أبلغ الإدارة برقم الدورة.",
            [elite_stat("الدورة", course["title"][:40], "📚"), elite_stat("رمز الدورة", cid, "#")],
            ["لم يتم إنشاء شهادة مكررة أو تغيير بياناتك."], "أكاديمية لمحة التعليمية • الشهادات"))
        return
    _v12_audit(s["telegram_id"], "certificate_requested", "certificate_request", request_id)
    if get_setting("v12_auto_approve_certificates", "0") == "1":
        cert, state = _issue_certificate_from_request(request_id, ADMIN_ID)
        if cert:
            await _deliver_v12_certificate(context.bot, student, cert, bot_username(context))
            await swap(qry, elite_card("تم إصدار شهادتك", course["title"],
                [elite_stat("رقم الشهادة", cert["code"], "🔑"), elite_stat("الحالة", "صادرة", "✓")],
                ["تم اعتماد الشهادة وإرسال ملف PDF إلى محادثتك."], "أكاديمية لمحة التعليمية • الشهادات"),
                InlineKeyboardMarkup([[InlineKeyboardButton("📜 شهاداتي", style="primary", callback_data="certlist")]]))
            return
    else:
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ اعتماد وإصدار", style="success", callback_data=f"v12cert:{request_id}:ok"),
                                    InlineKeyboardButton("❌ رفض الطلب", style="danger", callback_data=f"v12cert:{request_id}:no")]])
        await notify_staff(context.bot, f"🎓 طلب شهادة جديد #{request_id}\nالطالب: {s['full_name']}\nالدورة: {course['title']}", kb, key="certs")
    await swap(qry, elite_card("تم استلام طلب الشهادة", course["title"],
        [elite_stat("نسبة الإنجاز", "100%", "✓"), elite_stat("رقم الطلب", f"#{request_id}", "◆"),
         elite_stat("الحالة", "قيد مراجعة الإدارة", "◷")],
        ["وصل طلبك بنجاح إلى إدارة الأكاديمية.", "ستصلك الشهادة بصيغة PDF فور اعتمادها."],
        "أكاديمية لمحة التعليمية • الشهادات"),
        InlineKeyboardMarkup([[InlineKeyboardButton("📜 شهاداتي وطلباتي", style="primary", callback_data="certlist")]]))


async def my_courses(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await guest_or_banned_reply(update):
        return
    s = get_student(update.effective_user.id)
    rows = q("""SELECT c.*, e.status AS est FROM enrollments e JOIN courses c ON c.id=e.course_id
             WHERE e.student_id=? AND e.status='active' ORDER BY e.id DESC""", (s["id"],), "all")
    if not rows:
        await lux_screen(update, elite_card(
            "🎓 دوراتي", "رحلتك التعليمية تبدأ بخطوة واحدة — دورتك الأولى",
            [elite_stat("دوراتك الحالية", 0, "📚")],
            ["✦ افتح «✨📚 استكشاف الدورات» من القائمة بالأسفل واختر برنامجك الأول.",
             "✦ كل دورة فيها دروس مرتبة واختبارات وشهادة معتمدة عند الإتمام."],
            "أكاديمية لمحة التعليمية • دوراتي", icon="🎓"))
        return
    prog = course_progress_bulk(s["id"], [c["id"] for c in rows])
    kb = [[InlineKeyboardButton(
        f"{prog.get(c['id'], (0, 0, 0))[2]}% | {c['title'][:30]}",
        callback_data=f"crs:{c['id']}")] for c in rows]
    await lux_screen(update, "🎓 دوراتي:\nاضغط الدورة لمتابعة الدراسة:",
                     kb=InlineKeyboardMarkup(kb))


async def resume_action(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """▶️ أكمل من حيث توقفت (V14.8.0 — من طلب المالك): زر أول واجهة الطالب
    يأخذ الطالب مباشرة لأول درس لم يكمله في آخر دورة تفاعل معها — بلا بحث."""
    if await guest_or_banned_reply(update):
        return
    s = get_student(update.effective_user.id)
    row = q("""SELECT e.course_id AS cid, c.title AS title,
               (SELECT COALESCE(MAX(COALESCE(p.completed_at, p.viewed_at)), '') FROM lesson_progress p
                JOIN lessons l ON l.id=p.lesson_id AND l.course_id=p.course_id
                WHERE p.student_id=e.student_id AND p.course_id=e.course_id) AS last_seen
               FROM enrollments e JOIN courses c ON c.id=e.course_id
               WHERE e.student_id=? AND e.status='active'
               ORDER BY last_seen DESC, e.id DESC LIMIT 1""", (s["id"],), "one")
    if not row:
        await lux_screen(update, elite_card(
            "▶️ أكمل من حيث توقفت", "لا توجد دورة جارية بعد — رحلتك تبدأ من هنا",
            [elite_stat("دوراتك", 0, "📚")],
            ["✦ افتح «✨📚 استكشاف الدورات» من القائمة بالأسفل واختر برنامجك الأول.",
             "✦ بعدها سيأخذك هذا الزر مباشرة لأول درس لم تكمله."],
            "أكاديمية لمحة التعليمية • رحلتك", icon="▶️"))
        return
    cid = int(row["cid"])
    course = course_by_id(cid)
    if not course:
        return
    done, total, pct = course_progress(s["id"], cid)
    lessons = lessons_ordered(cid)
    viewed = {r["lesson_id"] for r in q(
        "SELECT lesson_id FROM lesson_progress WHERE student_id=? AND course_id=? AND completed_at IS NOT NULL",
        (s["id"], cid), "all")}
    next_idx = next((i for i, l in enumerate(lessons) if l["id"] not in viewed), None)
    if lessons and next_idx is not None:
        lesson = lessons[next_idx]
        kb = [[InlineKeyboardButton(f"📖 فتح: {lesson['title'][:30]}", style="primary", callback_data=f"les:{cid}:{next_idx}")],
              [InlineKeyboardButton("🗂 محتوى الدورة", style="primary", callback_data=f"mods:{cid}")]]
        await lux_screen(update, elite_card(
            "▶️ أكمل من حيث توقفت", f"دورتك الجارية: {course['title']}",
            [elite_stat("التقدم", f"{pct}% — {done} من {total} درساً", "📊"),
             elite_stat("الدرس التالي", lesson["title"][:60], "📖")],
            ["✦ اضغط الزر أدناه فتفتح قاعة التعلم في نفس النقطة تماماً.",
             "✦ إن أردت درساً آخر فافتح «🗂 محتوى الدورة» واختر بحرية."],
            "أكاديمية لمحة التعليمية • رحلتك التعليمية", icon="▶️"),
            kb=InlineKeyboardMarkup(kb))
    else:
        kb = [[InlineKeyboardButton("🎓 بطاقة الدورة", style="primary", callback_data=f"crs:{cid}")]]
        await lux_screen(update, elite_card(
            "▶️ أكمل من حيث توقفت", f"دورتك الأخيرة: {course['title']}",
            [elite_stat("التقدم", f"{pct}%", "📊")],
            (["🏅 أكملت دروس دورتك الأخيرة بالكامل — فتح بطاقتها لطلب شهادتك أو مراجعتها من جديد."]
             if total and done >= total else
             ["✦ هذه الدورة بلا دروس منشورة بعد — سنعلمك فور إضافة المحتوى."]),
            "أكاديمية لمحة التعليمية • رحلتك التعليمية", icon="🎓"),
            kb=InlineKeyboardMarkup(kb))

# ------------------------- المحتوى: وحدات ودروس -------------------------
def lesson_assets_bulk(lesson_ids):
    """V15.0.0 — مرفقات كل الدروس في استعلام واحد + سقوط قديم مجمّع: كانت
    استعلامين لكل درس (60 استعلاماً لوحدة من 30 درساً)."""
    lesson_ids = [int(x) for x in (lesson_ids or [])]
    if not lesson_ids:
        return {}
    ph = ",".join("?" * len(lesson_ids))
    rows = q(f"SELECT * FROM lesson_assets WHERE lesson_id IN ({ph}) ORDER BY position,id",
             tuple(lesson_ids), "all")
    out = {}
    for r in rows:
        out.setdefault(r["lesson_id"], []).append(r)
    missing = [lid for lid in lesson_ids if lid not in out]
    if missing:
        ph2 = ",".join("?" * len(missing))
        for leg in q(f"SELECT id,media_type,file_id,caption FROM lessons WHERE id IN ({ph2})",
                     tuple(missing), "all"):
            if leg["file_id"]:
                mt = leg["media_type"] or "document"
                if mt == "document":
                    mt = "pdf" if (leg["caption"] or "").lower().find(".pdf") >= 0 else "document"
                out[leg["id"]] = [{"media_type": mt, "file_id": leg["file_id"],
                                    "caption": leg["caption"] or "", "file_name": "", "mime_type": ""}]
    return out


def _viewed_lesson_ids(sid, cid):
    """معرفات الدروس المكتملة للطالب في دورة (استعلام واحد مشترك بين الشاشات)."""
    return {r["lesson_id"] for r in q("""SELECT DISTINCT p.lesson_id FROM lesson_progress p
        JOIN lessons l ON l.id=p.lesson_id AND l.course_id=p.course_id
        WHERE p.student_id=? AND p.course_id=? AND p.completed_at IS NOT NULL""", (sid, cid), "all")}


def _mods_sync(cid, sid):
    """V15.0.0 — بناء مركز التعلم كاملاً خارج الحلقة (كانت ~8 استعلامات متتالية
    مع modules_of مرتين). يعيد كل مكونات الشاشة دفعة واحدة."""
    course = course_by_id(cid)
    all_lessons = lessons_ordered(cid)
    modules = modules_of(cid)
    viewed = _viewed_lesson_ids(sid, cid)
    total, done = len(all_lessons), sum(1 for l in all_lessons if l["id"] in viewed)
    pct = int(done * 100 / total) if total else 0
    kb = []
    for m in modules:
        module_lessons = [l for l in all_lessons if l["module_id"] == m["id"]]
        count = len(module_lessons)
        completed = sum(1 for l in module_lessons if l["id"] in viewed)
        mpct = int(completed * 100 / count) if count else 0
        kb.append([InlineKeyboardButton(f"📘 {m['title'][:24]} · {completed}/{count} · {mpct}%", callback_data=f"modl:{cid}:{m['id']}")])
    free = [l for l in all_lessons if not l["module_id"]]
    if free:
        done_free = sum(1 for l in free if l["id"] in viewed)
        kb.append([InlineKeyboardButton(f"📖 دروس إضافية · {done_free}/{len(free)}", style="primary", callback_data=f"modl:{cid}:0")])
    if total > 0 and done >= total:
        req = q("SELECT id FROM certificate_requests WHERE student_id=? AND course_id=? AND status='pending' LIMIT 1",
                (sid, cid), "one")
        cert = q("SELECT id FROM certificates WHERE telegram_id=(SELECT telegram_id FROM students WHERE id=?) AND course_id=? AND kind='completion' AND status='active' LIMIT 1",
                 (sid, cid), "one")
        if not cert and not req and int(course["cert_enabled"] or 0):
            kb.append([InlineKeyboardButton("🎓 طلب إصدار الشهادة", style="primary", callback_data=f"certreq:{cid}")])
        elif req:
            kb.append([InlineKeyboardButton("⏳ طلب الشهادة قيد المراجعة", style="primary", callback_data="noop")])
        kb.append([InlineKeyboardButton("✅ اكتملت جميع الدروس", style="primary", callback_data="noop")])
    else:
        kb.append([InlineKeyboardButton("▶️ استئناف التعلم", style="success", callback_data=f"les:{cid}:auto")])
    kb.append([InlineKeyboardButton("🔙 بطاقة الدورة", style="primary", callback_data=f"crs:{cid}")])
    text = ui.learning_center_html(course, {
        "pct": pct, "done": done, "total": total, "modules_n": len(modules)})
    return text, kb


async def mods_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    s = get_student(qry.from_user.id)
    cid = int(qry.data.split(":")[1])
    if not s or not is_enrolled(s["id"], cid):
        await qry.answer("يلزم الالتحاق بالدورة أولاً", show_alert=True)
        return
    text, kb = await asyncio.to_thread(_mods_sync, cid, s["id"])
    await swap(qry, text, InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)

def _modl_sync(cid, sid, mid):
    """V15.0.0 — شاشة الوحدة بثلاثة استعلامات بدل 60: دروس + مرفقات مجمّعة + مكتملات."""
    all_lessons = lessons_ordered(cid)
    rows = [l for l in all_lessons if (l["module_id"] or 0) == mid]
    if not rows:
        return None
    module = q("SELECT title FROM course_modules WHERE id=? AND course_id=?", (mid, cid), "one") if mid else None
    viewed = _viewed_lesson_ids(sid, cid)
    assets = lesson_assets_bulk([l["id"] for l in all_lessons])
    course = course_by_id(cid)
    kb = []
    for i, l in enumerate(all_lessons):
        if (l["module_id"] or 0) != mid:
            continue
        status = "✓" if l["id"] in viewed else "○"
        asset_count = len(assets.get(l["id"], []))
        kb.append([InlineKeyboardButton(f"{status} {l['title'][:25]} · {asset_count} مرفق", callback_data=f"les:{cid}:{i}")])
    done = sum(1 for l in rows if l["id"] in viewed)
    text = ui.module_lessons_html(course, module["title"] if module else "دروس إضافية",
                                  rows, {"viewed": viewed, "done": done, "total": len(rows)})
    return text, kb


async def modl_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    s = get_student(qry.from_user.id)
    _, cid, mid = qry.data.split(":")
    cid, mid = int(cid), int(mid)
    if not s or not is_enrolled(s["id"], cid):
        await qry.answer("يلزم الالتحاق بالدورة أولاً", show_alert=True)
        return
    data = await asyncio.to_thread(_modl_sync, cid, s["id"], mid)
    if not data:
        await qry.answer("لا توجد دروس في هذه الوحدة بعد", show_alert=True)
        return
    text, kb = data
    await swap(qry, text, InlineKeyboardMarkup(kb + [[InlineKeyboardButton("🔙 مركز التعلم", style="primary", callback_data=f"mods:{cid}")]]),
               parse_mode=ParseMode.HTML)

def _lesson_nav_kb(cid, idx, total, lesson, sid):
    row = []
    if idx > 0:
        row.append(InlineKeyboardButton("⬅️ السابق", style="primary", callback_data=f"les:{cid}:{idx - 1}"))
    if idx < total - 1:
        row.append(InlineKeyboardButton("التالي ➡️", style="primary", callback_data=f"les:{cid}:{idx + 1}"))
    fav = bool(q("SELECT 1 FROM favorites WHERE student_id=? AND lesson_id=?", (sid, lesson["id"]), "one"))
    rows = [row] if row else []
    progress_row = q("SELECT completed_at FROM lesson_progress WHERE student_id=? AND lesson_id=?", (sid, lesson["id"]), "one")
    if progress_row and progress_row["completed_at"]:
        rows.append([InlineKeyboardButton("✅ الدرس مكتمل", style="success", callback_data=f"lesdone:{cid}:{lesson['id']}")])
    else:
        rows.append([InlineKeyboardButton("✓ إكمال هذا الدرس", style="success", callback_data=f"lesdone:{cid}:{lesson['id']}")])
    rows.append([InlineKeyboardButton("⭐ المفضلة" if not fav else "💫 في المفضلة", style="primary",
                                      callback_data=f"fav:{cid}:{idx}"),
                 InlineKeyboardButton("📝 ملاحظاتي", style="primary", callback_data=f"lnote:{cid}:{lesson['id']}")])
    rows.append([InlineKeyboardButton("🗂 المحتوى", style="primary", callback_data=f"mods:{cid}"),
                 InlineKeyboardButton("🔙 بطاقة الدورة", style="primary", callback_data=f"crs:{cid}")])
    return InlineKeyboardMarkup(rows) if rows else None


def _les_sync(cid, sid, raw):
    """V15.0.0 — تجهيز فتح الدرس خارج الحلقة: الدروس + موضع الاستئناف + التسجيل
    كمشاهد + لوحة التنقل (كانت ~10-11 استعلاماً متتالياً على الحلقة)."""
    rows = lessons_ordered(cid)
    if not rows:
        return None
    if raw == "auto":
        viewed = {r["lesson_id"] for r in q(
            "SELECT lesson_id FROM lesson_progress WHERE student_id=? AND course_id=? AND completed_at IS NOT NULL", (sid, cid), "all")}
        idx = next((i for i, l in enumerate(rows) if l["id"] not in viewed), len(rows) - 1)
    else:
        try:
            idx = max(0, min(int(raw), len(rows) - 1))
        except (TypeError, ValueError):
            idx = 0
    lesson = rows[idx]
    mark_lesson_viewed(sid, lesson)
    kb = _lesson_nav_kb(cid, idx, len(rows), lesson, sid)
    return lesson, idx, kb, len(rows)


async def les_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    _, cid, raw = qry.data.split(":")
    cid = int(cid)
    if not s or not is_enrolled(s["id"], cid):
        await qry.answer("يلتحق بالدورة أولاً", show_alert=True)
        return
    data = await asyncio.to_thread(_les_sync, cid, s["id"], raw)
    if not data:
        await qry.answer("لا توجد دروس بعد", show_alert=True)
        return
    lesson, idx, kb, total_rows = data
    await send_lesson_msg(context.bot, qry.message.chat_id, lesson, kb, idx, total_rows, s["id"])


async def lesson_complete_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    s = get_student(qry.from_user.id)
    try:
        _, cid, lid = qry.data.split(":")
        cid, lid = int(cid), int(lid)
    except (ValueError, TypeError):
        await qry.answer("طلب غير صالح", show_alert=True)
        return
    lesson = q("SELECT * FROM lessons WHERE id=? AND course_id=?", (lid, cid), "one")
    if not s or not lesson or not is_enrolled(s["id"], cid):
        await qry.answer("لا يمكنك إكمال هذا الدرس", show_alert=True)
        return
    mark_lesson_completed(s["id"], lesson)
    done, total, pct = course_progress(s["id"], cid)
    await qry.answer("تم تسجيل إكمال الدرس بنجاح", show_alert=True)
    if pct >= 100:
        course = course_by_id(cid)
        req = q("SELECT id FROM certificate_requests WHERE student_id=? AND course_id=? AND status='pending' ORDER BY id DESC LIMIT 1",
                (s["id"], cid), "one")
        cert = q("SELECT id FROM certificates WHERE telegram_id=? AND course_id=? AND kind='completion' AND status='active' LIMIT 1",
                 (s["telegram_id"], cid), "one")
        cert_rows = [[InlineKeyboardButton("📜 عرض شهاداتي", style="primary", callback_data="certlist")]]
        if not cert and not req and course and int(course["cert_enabled"] or 0):
            cert_rows.insert(0, [InlineKeyboardButton("🎓 طلب إصدار الشهادة", style="primary", callback_data=f"certreq:{cid}")])
        elif req:
            cert_rows.insert(0, [InlineKeyboardButton("⏳ طلب الشهادة قيد المراجعة", style="primary", callback_data="noop")])
        await qry.message.reply_text(elite_card("اكتمل البرنامج التعليمي", course["title"] if course else "الدورة",
            [elite_stat("نسبة الإنجاز", "100%", "✓"), elite_stat("الدروس", f"{done}/{total}", "▤"),
             elite_stat("الحالة", "مكتملة", "◆")],
            ["أحسنت! لقد أتممت جميع الدروس المطلوبة."],
            "أكاديمية لمحة التعليمية • اكتمال التعلم", parse_mode=ParseMode.HTML),
            reply_markup=InlineKeyboardMarkup(cert_rows))
        # V15.0.0 — تقييم فوري بلحظة الإكمال (اقتراح المالك): النجوم بضغطة واحدة،
        # لم لا يُسأل الطالب عن رأيه وأثره حارّ في لحظة الفخر؟
        if course and not q("SELECT 1 FROM reviews WHERE course_id=? AND student_id=?",
                            (cid, s["id"]), "one"):
            rate_kb = InlineKeyboardMarkup(
                [[InlineKeyboardButton("⭐" * n, callback_data=f"revs:{cid}:{n}")] for n in range(1, 6)])
            await qry.message.reply_text(elite_card(
                "نجومك تكتب تاريخ الأكاديمية", f"قيّم «{course['title']}» بلحظة اكتمالها",
                [elite_stat("التقييم", "من 1 إلى 5 نجوم", "⭐")],
                ["✦ رأيك يوجّه المدرب ويقود بقية الطلاب نحو الأفضل."],
                "أكاديمية لمحة التعليمية • التقييم الفوري", icon="⭐"),
                parse_mode=ParseMode.HTML, reply_markup=rate_kb)
    else:
        await qry.message.reply_text(f"✅ أُكمل الدرس بنجاح.\nتقدمك الفعلي في الدورة: {done}/{total} ({pct}%).")


async def lesson_note_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """عرض الملاحظة الخاصة بالطالب للدرس الحالي."""
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    try:
        _, cid, lid = qry.data.split(":")
        cid, lid = int(cid), int(lid)
    except (ValueError, TypeError):
        await qry.answer("طلب غير صالح", show_alert=True)
        return
    lesson = q("SELECT id,title,course_id FROM lessons WHERE id=? AND course_id=?", (lid, cid), "one")
    if not s or not lesson or not is_enrolled(s["id"], cid):
        await qry.answer("لا يمكنك الوصول إلى هذه الملاحظة", show_alert=True)
        return
    row = q("SELECT note_text,updated_at FROM lesson_notes WHERE student_id=? AND lesson_id=?",
            (s["id"], lid), "one")
    note_text = (row["note_text"] or "").strip() if row else ""
    body = (f"📝 ملاحظاتك الخاصة\n\n📖 الدرس: {lesson['title']}\n\n" +
            (note_text if note_text else "لا توجد ملاحظة محفوظة لهذا الدرس بعد.") +
            (f"\n\nآخر تحديث: {row['updated_at']}" if row else "") +
            "\n\n🔒 هذه الملاحظة خاصة بك ولا تظهر للمدرب أو الطلاب الآخرين.")
    kb = [[InlineKeyboardButton("✍️ إضافة / تعديل الملاحظة", style="primary",
                                callback_data=f"lnedit:{cid}:{lid}")]]
    if row:
        kb.append([InlineKeyboardButton("🗑 حذف الملاحظة", style="danger",
                                        callback_data=f"lndel:{cid}:{lid}")])
    ordered = lessons_ordered(cid)
    idx = next((i for i, x in enumerate(ordered) if int(x["id"]) == lid), 0)
    kb.append([InlineKeyboardButton("🔙 العودة إلى الدرس", style="primary",
                                    callback_data=f"les:{cid}:{idx}")])
    await qry.message.reply_text(body[:3900], reply_markup=InlineKeyboardMarkup(kb))


async def lesson_note_edit_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """بدء إدخال/تعديل الملاحظة مع التحقق من ملكية الدرس."""
    qry = update.callback_query
    await qry.answer()
    s = get_student(qry.from_user.id)
    try:
        _, cid, lid = qry.data.split(":")
        cid, lid = int(cid), int(lid)
    except (ValueError, TypeError):
        await qry.answer("طلب غير صالح", show_alert=True)
        return
    lesson = q("SELECT id,title FROM lessons WHERE id=? AND course_id=?", (lid, cid), "one")
    if not s or not lesson or not is_enrolled(s["id"], cid):
        await qry.answer("لا يمكنك إضافة ملاحظة لهذا الدرس", show_alert=True)
        return
    context.user_data["ps:lesson_note"] = {"course_id": cid, "lesson_id": lid}
    old = q("SELECT note_text FROM lesson_notes WHERE student_id=? AND lesson_id=?",
            (s["id"], lid), "one")
    await qry.message.reply_text(
        f"✍️ اكتب ملاحظتك الخاصة حول درس «{lesson['title']}» في رسالة واحدة.\n"
        "يمكنك تعديلها لاحقاً، والحد الأقصى 3000 حرف.\n"
        "لإلغاء العملية اكتب «إلغاء»." +
        (f"\n\nملاحظتك الحالية:\n{old['note_text'][:1200]}" if old else ""))


async def lesson_note_delete_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """حذف ملاحظة صاحبها فقط، دون المساس بتقدم الدرس أو بياناته."""
    qry = update.callback_query
    await qry.answer()
    s = get_student(qry.from_user.id)
    try:
        _, cid, lid = qry.data.split(":")
        cid, lid = int(cid), int(lid)
    except (ValueError, TypeError):
        await qry.answer("طلب غير صالح", show_alert=True)
        return
    lesson = q("SELECT id FROM lessons WHERE id=? AND course_id=?", (lid, cid), "one")
    if not s or not lesson or not is_enrolled(s["id"], cid):
        await qry.answer("لا يمكنك حذف هذه الملاحظة", show_alert=True)
        return
    q("DELETE FROM lesson_notes WHERE student_id=? AND lesson_id=?", (s["id"], lid))
    await qry.message.reply_text("✅ تم حذف ملاحظتك الخاصة فقط.")
    ordered = lessons_ordered(cid)
    idx = next((i for i, x in enumerate(ordered) if int(x["id"]) == lid), 0)
    await qry.message.reply_text("يمكنك العودة إلى الدرس:", reply_markup=InlineKeyboardMarkup(
        [[InlineKeyboardButton("🔙 العودة إلى الدرس", style="primary", callback_data=f"les:{cid}:{idx}")]]))


async def ps_lesson_note(update, context, payload):
    """حفظ الملاحظة الشخصية بعد التحقق مجدداً من التسجيل والملكية."""
    raw = (update.message.text or "").strip()
    context.user_data.pop("ps:lesson_note", None)
    if raw in CANCEL_WORDS:
        await update.message.reply_text("تم إلغاء إضافة الملاحظة.")
        return
    if not raw:
        await update.message.reply_text("لم تُحفظ الملاحظة لأنها فارغة.")
        return
    if len(raw) > 3000:
        await update.message.reply_text("الملاحظة طويلة جداً. الحد الأقصى 3000 حرف؛ أعد إرسالها بعد الاختصار.")
        context.user_data["ps:lesson_note"] = payload
        return
    s = get_student(update.effective_user.id)
    if not s:
        await update.message.reply_text("يجب تسجيل الدخول كطالب لحفظ الملاحظات.")
        return
    try:
        cid, lid = int(payload["course_id"]), int(payload["lesson_id"])
    except (KeyError, TypeError, ValueError):
        await update.message.reply_text("انتهت جلسة تحرير الملاحظة. افتح الدرس وحاول مجدداً.")
        return
    lesson = q("SELECT id FROM lessons WHERE id=? AND course_id=?", (lid, cid), "one")
    if not lesson or not is_enrolled(s["id"], cid):
        await update.message.reply_text("تعذر الحفظ: لم يعد لديك وصول إلى هذا الدرس.")
        return
    stamp = now()
    q("""INSERT INTO lesson_notes(student_id,lesson_id,course_id,note_text,created_at,updated_at)
         VALUES(?,?,?,?,?,?)
         ON CONFLICT(student_id,lesson_id) DO UPDATE SET
         course_id=excluded.course_id,note_text=excluded.note_text,updated_at=excluded.updated_at""",
      (s["id"], lid, cid, raw, stamp, stamp))
    await update.message.reply_text("✅ حُفظت ملاحظتك الخاصة بنجاح. يمكنك الرجوع إليها من زر «📝 ملاحظاتي» داخل الدرس.")


async def fav_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    uid = qry.from_user.id
    s = get_student(uid)
    if not s:
        await qry.answer("سجّل أولاً", show_alert=True)
        return
    _, cid, idx = qry.data.split(":")
    rows = lessons_ordered(int(cid))
    lesson = rows[int(idx)] if rows and int(idx) < len(rows) else None
    if not lesson:
        await qry.answer("الدرس غير موجود", show_alert=True)
        return
    if q("SELECT 1 FROM favorites WHERE student_id=? AND lesson_id=?", (s["id"], lesson["id"]), "one"):
        q("DELETE FROM favorites WHERE student_id=? AND lesson_id=?", (s["id"], lesson["id"]))
        await qry.answer("أُزيل من المفضلة")
    else:
        q("INSERT OR IGNORE INTO favorites(student_id,lesson_id,created_at) VALUES(?,?,?)",
          (s["id"], lesson["id"], now()))
        await qry.answer("⭐ حُفظ في المفضلة")

# ------------------------- التقييمات -------------------------
async def rev_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    cid = qry.data.split(":")[1]
    kb = [[InlineKeyboardButton("⭐" * n, callback_data=f"revs:{cid}:{n}")] for n in range(1, 6)]
    kb.append([InlineKeyboardButton("🔙", style="primary", callback_data=f"crs:{cid}")])
    await swap(qry, "⭐ قيّم الدورة من 1 إلى 5 نجوم:", InlineKeyboardMarkup(kb))


async def revs_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    _, cid, n = qry.data.split(":")
    cid, n = int(cid), int(n)
    if not s:
        await qry.answer("سجّل أولاً", show_alert=True)
        return
    q("""INSERT INTO reviews(course_id,student_id,rating,comment,created_at) VALUES(?,?,?,'',?)
        ON CONFLICT(course_id,student_id) DO UPDATE SET rating=excluded.rating, created_at=excluded.created_at""",
      (cid, s["id"], n, now()))
    context.user_data["ps:rev_comment"] = cid
    await qry.message.reply_text(
        "شكراً لتقييمك ⭐\nإن أردت، اكتب رأيك نصياً الآن وسيظهر للمدرب والإدارة.\n(أو اكتب «تخطي»)")


async def ps_rev_comment(update, context, cid):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:rev_comment", None)
    s = get_student(update.effective_user.id)
    if text not in CANCEL_WORDS and text != "تخطي" and s:
        q("UPDATE reviews SET comment=? WHERE course_id=? AND student_id=?",
          (text[:800], cid, s["id"]))
        await update.message.reply_text("✅ حُفظ رأيك. شكراً لك!")
    elif s:
        await update.message.reply_text("تم. تقييمك محفوظ ⭐")

# ------------------------- الدفع والالتحاق -------------------------
async def enroll_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    if is_banned(uid):
        await qry.answer("حسابك موقوف", show_alert=True)
        return
    s = get_student(uid)
    cid = int(qry.data.split(":")[1])
    course = course_by_id(cid)
    if not course or not course["is_published"]:
        await qry.answer("الدورة غير متاحة", show_alert=True)
        return
    if course["archived"]:
        await qry.answer("الدورة مؤرشفة حالياً", show_alert=True)
        return
    if not s:
        await qry.message.reply_text("📝 سجّل أولاً من زر «✍️ التسجيل والانضمام».")
        return
    # نافذة التسجيل والمقاعد (ترقية V5.1)
    reg_msg = course_registration_state(course)
    if reg_msg:
        await qry.answer(reg_msg, show_alert=True)
        return
    seats_left = course_seats_left(course)
    if seats_left is not None and seats_left <= 0 and not is_enrolled(s["id"], cid):
        await qry.answer("اكتملت المقاعد في هذه الدورة", show_alert=True)
        return
    if is_enrolled(s["id"], cid):
        viewed, total, pct = course_progress(s["id"], cid)
        await swap(qry, course_card_text(course, f"📊 تقدمك: {pct}%"), student_course_kb(course, True))
        return
    sub = active_sub(s["id"])
    if sub_covers(course, sub):
        if not enroll_with_seat_guard(s["id"], cid, "subscription"):
            await qry.answer("اكتملت المقاعد في هذه الدورة قبل لحظات", show_alert=True)
            return
        await qry.message.reply_text(
            f"✨ تم تفعيل وصولك مجاناً عبر اشتراكك ({sub['tier']})!\n"
            f"🎓 دورة: {course['title']}\nاضغط «▶️ متابعة الدروس» من بطاقة الدورة.")
        await course_card_cb(update, context)
        return
    if not course["price"]:
        if not enroll_with_seat_guard(s["id"], cid, "free"):
            await qry.answer("اكتملت المقاعد في هذه الدورة قبل لحظات", show_alert=True)
            return
        await qry.message.reply_text(
            f"🎓 تم تفعيل وصولك لدورة «{course['title']}» مجاناً!\nافتح البطاقة واضغط «▶️ متابعة الدروس».")
        await course_card_cb(update, context)
        return
    # دورة مدفوعة ← اختيار وسيلة الدفع (+ كوبون خصم اختياري) — V15.1.0 بطاقة ملكية
    methods = _sorted_methods(q("SELECT * FROM payment_methods WHERE enabled=1 ORDER BY id", fetch="all"))
    if not methods:
        await qry.message.reply_text(
            "💳 لا توجد وسائل دفع مفعلة حالياً. تواصل مع الإدارة عبر ☎️ الدعم الفني المباشر.")
        return
    kb = [[InlineKeyboardButton(method_badge(m), style="success", callback_data=f"paym:{m['id']}:{cid}")]
          for m in methods]
    kb.append([InlineKeyboardButton("🎟 كوبون خصم", style="primary", callback_data=f"coupon:{cid}")])
    kb.append([InlineKeyboardButton("🔙 بطاقة الدورة", style="primary", callback_data=f"crs:{cid}")])
    coupon_fact = ""
    cp = context.user_data.get("coupon")
    if cp and cp.get("cid") == cid:
        coupon_fact = (f"🎟 كوبون مطبق: <b>{_elite_esc(cp['code'])}</b> "
                       f"(خصم {fmt_amt(cp['percent'])}%) — سيُخصم في ملخص الطلب")
    card = pay_lux_card(
        "رسوم الالتحاق بالدورة",
        _elite_esc(course["title"]),
        # السعر عريض فاخر في رأس القائمة كما يطلب المالك
        [f"💰 سعر الدورة: <b>{_elite_esc(money(course['price']))}</b>"],
        [f"💳 وسائل الدفع المتاحة: <b>{len(methods)}</b> — المحلية 💠 والدولية 🌍 والرقمية 🪙",
         coupon_fact],
        "أكاديمية لمحة التعليمية • رسوم الدورات", icon="🎓")
    await swap(qry, card, InlineKeyboardMarkup(kb))


def _method_currencies(method):
    if method["currencies"]:
        return [c.strip().upper() for c in method["currencies"].split(",") if c.strip()]
    cur = pricing_currency()
    rates = [r["setting_key"] for r in q(
        "SELECT setting_key FROM academy_settings WHERE setting_key LIKE 'rate_%'", fetch="all")]
    out = {cur}
    for k in rates:
        try:
            _, frm, to = k.split("_", 2)
            if frm == cur:
                out.add(to)
            if to == cur:
                out.add(frm)
        except Exception:
            pass
    return sorted(out)


async def paym_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    if not s:
        await qry.answer("سجّل أولاً", show_alert=True)
        return
    _, raw_mid, target = qry.data.split(":")
    mid, target = int(raw_mid), int(target)
    method = q("SELECT * FROM payment_methods WHERE id=?", (mid,), "one")
    if not method or not method["enabled"]:
        await qry.answer("الوسيلة غير متاحة", show_alert=True)
        return
    is_sub = qry.data.startswith("payms:")
    if is_sub:
        plan = q("SELECT * FROM sub_plans WHERE id=?", (target,), "one")
        if not plan:
            await qry.answer("الخطة غير موجودة", show_alert=True)
            return
        base_amount, base_cur, title = plan["price"], pricing_currency(), f"اشتراك: {plan['name']}"
    else:
        course = course_by_id(target)
        if not course:
            await qry.answer("الدورة غير موجودة", show_alert=True)
            return
        base_amount, base_cur, title = course["price"], pricing_currency(), course["title"]
    opts = []
    for cur in _method_currencies(method):
        rate, val = convert(base_amount, base_cur, cur)
        if rate is not None:
            opts.append((cur, rate, val))
    if not opts:
        await qry.message.reply_text(
            f"⚠️ لم تُضبط أسعار الصرف لوسيلة «{method['method_name']}» بعد.\n"
            "تواصل مع الإدارة عبر ☎️ الدعم الفني المباشر.")
        return
    prefix = "paycs" if is_sub else "payc"
    # V15.1.0 — بطاقة التحويل الملكية: النوع والمحفظة عريضة + نسخ رقم الحساب
    # واسم صاحبه بلمسة واحدة قبل اختيار عملة الدفع.
    kb = pay_copy_kb(method, style="primary")
    kb += [[InlineKeyboardButton(f"ادفع بـ {currency_display(cur)}", style="success",
                                 callback_data=f"{prefix}:{mid}:{target}:{cur}")] for cur, _, _ in opts]
    kb.append([InlineKeyboardButton("🔙 رجوع", style="primary", callback_data=f"crs:{target}" if not is_sub else "subsback")])
    cat = method_category(method)
    if not method["payment_details"] and not method["account_number"]:
        method_transfer_notes = "سيتم تزويدك ببيانات التحويل من الإدارة."
        head = [f"💳 الوسيلة: <b>{_elite_esc(method['method_name'])}</b>",
                f"📝 {method_transfer_notes}"]
    else:
        head = method_transfer_lines(method)
    card = pay_lux_card(
        "بيانات التحويل الملكية",
        f"لـ «{_elite_esc(title)}»",
        [f"💰 رسوم الطلب: <b>{_elite_esc(money(base_amount))}</b>"] + head,
        [f"💱 عملات الدفع المتاحة بهذه الوسيلة: <b>{len(opts)}</b>",
         "✦ انسخ رقم الحساب بلمسة، حوّل المبلغ، ثم أرسل الإيصال هنا"],
        "أكاديمية لمحة التعليمية • المدفوعات", icon=PAY_CATEGORY_EMOJI.get(cat, "💳"))
    await swap(qry, card, InlineKeyboardMarkup(kb))


def _create_awaiting_request(uid, kind, course_id, plan_id, base_amount, base_cur,
                             pay_cur, pay_total, method):
    old = q("""SELECT id FROM payment_requests WHERE telegram_id=? AND status='awaiting_proof'
             AND kind=? AND COALESCE(course_id,0)=? AND COALESCE(plan_id,0)=?""",
            (uid, kind, course_id or 0, plan_id or 0), "one")
    vals = (kind, course_id or 0, plan_id or 0, base_amount, pay_cur, pay_total,
            method["id"], method["method_name"])
    if old:
        q("""UPDATE payment_requests SET kind=?,course_id=?,plan_id=?,amount=?,pay_currency=?,
             pay_amount=?,method_id=?,method_name=?,created_at=? WHERE id=?""",
          vals + (now(), old["id"]))
        return old["id"]
    return q("""INSERT INTO payment_requests
        (telegram_id,course_id,amount,proof_file_id,proof_type,status,created_at,
         kind,plan_id,pay_currency,pay_amount,method_id,method_name)
        VALUES(?,?,?,'PENDING_PROOF','none','awaiting_proof',?,?,?,?,?,?,?)""",
             (uid, course_id or 0, base_amount, now(), kind, plan_id or 0,
              pay_cur, pay_total, method["id"], method["method_name"]))


async def payc_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    if not s:
        await qry.answer("سجّل أولاً", show_alert=True)
        return
    is_sub = qry.data.startswith("paycs:")
    _, raw_mid, target, cur = qry.data.split(":")
    mid, target = int(raw_mid), int(target)
    method = q("SELECT * FROM payment_methods WHERE id=?", (mid,), "one")
    if not method:
        await qry.answer("الوسيلة غير موجودة", show_alert=True)
        return
    if is_sub:
        plan = q("SELECT * FROM sub_plans WHERE id=?", (target,), "one")
        base_amount, title, course_id, plan_id = plan["price"], plan["name"], 0, plan["id"]
    else:
        course = course_by_id(target)
        base_amount, title, course_id, plan_id = course["price"], course["title"], target, 0
    rate, val = convert(base_amount, pricing_currency(), cur)
    if rate is None:
        await qry.answer("لا توجد نسبة صرف محددة", show_alert=True)
        return
    fee = round(val * (method["fee_percent"] or 0) / 100, 2)
    # تطبيق كوبون الخصم إن وُجد وحُمّل لهذه الدورة/الخطة
    discount = 0.0
    coupon_code = ""
    cp = context.user_data.get("coupon")
    if cp and cp.get("target") == target and cp.get("is_sub") == is_sub:
        # V15.0.0 — تفرّد: الكوبون مرة واحدة لكل طالب (كان يُعاد استخدامه بلا حد)
        if q("""SELECT 1 FROM payment_requests WHERE telegram_id=? AND coupon_code=?
              AND status IN ('pending','approved') LIMIT 1""", (uid, cp["code"]), "one"):
            context.user_data.pop("coupon", None)
            await qry.message.reply_text("⚠️ استخدمت هذا الكوبون من قبل — الكوبون مرة واحدة لكل طالب.")
            return
        ok, msg = coupon_validate(cp["code"], val)
        if ok:
            # V15.0.0 — سقف ملكي: نسبة الخصم لا تتجاوز coupon_max_percent (افتراضي 50%)
            try:
                cap = int(get_setting("coupon_max_percent", "50"))
            except (TypeError, ValueError):
                cap = 50
            capped_percent = min(int(cp["percent"] or 0), max(1, cap))
            discount = round(val * capped_percent / 100, 2)
            coupon_code = cp["code"]
            if capped_percent < int(cp["percent"] or 0):
                await qry.message.reply_text(
                    f"ℹ️ نُقّصت نسبة الكوبون إلى {capped_percent}% وفق سقف الخصم المضبوط في الأكاديمية.")
        else:
            context.user_data.pop("coupon", None)
            await qry.message.reply_text(f"⚠️ لم يُطبق الكوبون: {msg}")
    total = round(max(val - discount, 0) + fee, 2)
    req_id = _create_awaiting_request(uid, "subscription" if is_sub else "course",
                                      course_id, plan_id, base_amount, pricing_currency(),
                                      cur, total, method)
    if coupon_code:
        q("UPDATE payment_requests SET coupon_code=?, discount=? WHERE id=?",
          (coupon_code, discount, req_id))
    context.user_data["payment_course" if not is_sub else "payment_plan"] = target
    # V15.1.0 — ملخص الطلب الملكي: السعر عريض في الرأس، نوع الدفع والمحفظة عريضة،
    # أزرار نسخ الحساب، ثم خطوة تسجيل رقم هاتف المودع قبل الإيصال.
    kb = pay_copy_kb(method, style="primary")
    kb.append([InlineKeyboardButton("❌ إلغاء الطلب", style="danger", callback_data=f"pcancel:{req_id}")])
    item_icon = "⭐" if is_sub else "🎓"
    head = [
        f"{item_icon} {'العضوية' if is_sub else 'الدورة'}: <b>{_elite_esc(title)}</b>",
        f"💰 السعر الأساسي: <b>{_elite_esc(money(base_amount))}</b>",
        f"🧮 المبلغ المطلوب إرساله: <b>{_elite_esc(fmt_amt(total))} {_elite_esc(cur)}</b>",
    ]
    facts = method_transfer_lines(method)
    facts.append(f"💱 العملة: {_elite_esc(currency_display(cur))} — سعر الصرف: {_elite_esc(fmt_amt(rate))}")
    if discount:
        facts.append(f"🎟 خصم الكوبون {_elite_esc(coupon_code)}: −{_elite_esc(fmt_amt(discount))} {_elite_esc(cur)}")
    if fee:
        facts.append(f"➕ رسوم التحويل: {_elite_esc(fmt_amt(fee))} {_elite_esc(cur)}")
    card = pay_lux_card(
        "ملخص طلب الدفع",
        "حوّل المبلغ إلى الحساب التالي ثم أرسل الإيصال",
        head, facts,
        "أكاديمية لمحة التعليمية • المدفوعات", icon="🧾")
    await swap(qry, card, InlineKeyboardMarkup(kb))
    # خطوة رقم هاتف المودع — تظهر في بطاقة تأكيد الدفع لدى الإدارة
    context.user_data["ps:payphone"] = {"req_id": int(req_id)}
    await qry.message.reply_text(
        "📱 خطوة أخيرة قبل الإيصال: أرسل رقم هاتف المودع\n"
        "(الرقم الذي ستحوّل منه أو الذي ظهر في إيصال التحويل).\n"
        "مثال: 777123456\nأو اكتب «إلغاء» لإلغاء الطلب:")


async def ps_payphone(update, context, payload):
    """V15.1.0 — استلام رقم هاتف المودع وربطه بطلب الدفع (يظهر في بطاقة التأكيد للإدارة)."""
    msg = update.message
    text = (msg.text or "").strip()
    if not _ps_expect(payload, "req_id"):
        context.user_data.pop("ps:payphone", None)
        await msg.reply_text("↩️ أُلغيت عملية قديمة معلّقة. افتح الدورة واختر وسيلة الدفع من جديد.")
        return
    uid = update.effective_user.id
    if text in CANCEL_WORDS:
        context.user_data.pop("ps:payphone", None)
        q("UPDATE payment_requests SET status='cancelled' WHERE id=? AND telegram_id=? AND status='awaiting_proof'",
          (int(payload["req_id"]), uid))
        context.user_data.pop("payment_course", None)
        context.user_data.pop("payment_plan", None)
        await msg.reply_text("تم إلغاء طلب الدفع. يمكنك اختيار وسيلة أخرى في أي وقت.")
        return
    digits = re.sub(r"\D", "", text)
    if not (7 <= len(digits) <= 15):
        await msg.reply_text("📱 الرقم غير صحيح. أرسل رقم الهاتف كاملاً (7 أرقام فأكثر)، أو اكتب «إلغاء»:")
        return
    req = q("SELECT id FROM payment_requests WHERE id=? AND telegram_id=? AND status='awaiting_proof'",
            (int(payload["req_id"]), uid), "one")
    if not req:
        context.user_data.pop("ps:payphone", None)
        await msg.reply_text("انتهت صلاحية طلب الدفع. افتح الدورة واختر وسيلة الدفع من جديد.")
        return
    q("UPDATE payment_requests SET payer_phone=? WHERE id=?", (text[:40], req["id"]))
    context.user_data.pop("ps:payphone", None)
    card = elite_card("سُجّل رقم هاتف المودع", "ستظهر بياناتك للإدارة مع تأكيد الدفع",
        [elite_stat("هاتف المودع", text[:40], "📱")],
        ["📤 الآن أرسل صورة الإيصال أو ملف PDF هنا لإكمال الطلب.",
         "⚠️ لن تُفعّل الدورة/العضوية إلا بعد مراجعة الإدارة."],
        "أكاديمية لمحة التعليمية • المدفوعات", icon="✅")
    try:
        await msg.reply_text(card, parse_mode=ParseMode.HTML)
    except Exception:
        await msg.reply_text(_strip_html_tags(str(card)))


async def pcancel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    req_id = int(qry.data.split(":")[1])
    q("UPDATE payment_requests SET status='cancelled' WHERE id=? AND status='awaiting_proof' AND telegram_id=?",
      (req_id, qry.from_user.id))
    context.user_data.pop("payment_course", None)
    context.user_data.pop("payment_plan", None)
    context.user_data.pop("ps:payphone", None)
    await swap(qry, "تم إلغاء طلب الدفع. يمكنك اختيار وسيلة أخرى في أي وقت.")


async def media_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """الوسائط خارج المحادثات: مادة مكتبة، غلاف دورة، مرفق تذكرة، تسليم واجب، إثبات دفع، أو تلميح."""
    msg = update.message
    ud = context.user_data
    uid = update.effective_user.id
    qry_id = uid  # الإرساليات الإدارية للمرفقات تذهب لمالك الحساب نفسه
    # وضع استقبال ملف استعادة النسخة الاحتياطية (الإدارة العليا فقط)
    if await _handle_backup_upload(update, context):
        return
    # إثبات دفع ترخيص تنزيل دورة
    if ud.get("dl_wait_reference"):
        rid=ud.pop("dl_wait_reference")
        if msg.photo:
            fid,ft=msg.photo[-1].file_id,"photo"
        elif msg.document:
            fid,ft=msg.document.file_id,"document"
        else:
            await msg.reply_text("أرسل صورة إيصال أو ملف PDF/مستند، أو اكتب مرجع التحويل نصياً.")
            ud["dl_wait_reference"]=rid; return
        q("UPDATE course_download_requests SET payment_proof_file_id=?,payment_proof_type=? WHERE id=? AND status='pending' AND telegram_id=?",(fid,ft,rid,uid))
        await msg.reply_text("✅ استلمنا إثبات الدفع وأرسلناه للمراجعة. سيُفعّل الترخيص بعد الاعتماد.")
        await notify_admins(context.bot,f"📥 إثبات دفع ترخيص تنزيل للطلب #{rid}",InlineKeyboardMarkup([[InlineKeyboardButton("مراجعة الطلب", style="primary",callback_data=f"dladmin:{rid}")]]))
        return
    # 1) ملف مادة مكتبة (المرحلة الثالثة من الحالة شبه المحادثة) — V14.6.1:
    #    الملف يصنع مادة تحميل. المحتوى النصي يُعالج في ps_lib_add (menu_handler)
    #    لأن هذا المعالج لا يستقبل النصوص أصلاً — هنا الملفات حصراً.
    if ud.get("ps:lib_add"):
        payload = ud["ps:lib_add"]
        if payload.get("stage") == 3:
            ud.pop("ps:lib_add", None)
            if msg.document:
                ft, fid = "document", msg.document.file_id
            elif msg.photo:
                ft, fid = "photo", msg.photo[-1].file_id
            elif msg.video:
                ft, fid = "video", msg.video.file_id
            elif msg.audio:
                ft, fid = "audio", msg.audio.file_id
            elif msg.voice:
                ft, fid = "voice", msg.voice.file_id
            else:
                ud["ps:lib_add"] = {"stage": 3, "title": payload["title"],
                                    "description": payload.get("description", "")}
                await msg.reply_text("أرفق ملفاً (مستند/صورة/فيديو/صوت) — أو أرسل المحتوى "
                                     "نصاً ليصبح كتاباً مصغراً — أو اكتب «إلغاء».")
                return
            q("""INSERT INTO library_items(title,description,content,file_id,file_type,added_by,created_at)
                VALUES(?,?,?,?,?,?,?)""", (payload["title"], payload.get("description", ""),
                                           "", fid, ft, uid, now()))
            await msg.reply_text("✅ أُضيفت المادة للمكتبة وأصبحت متاحة للطلاب.", reply_markup=ADMIN_KB)
            return
    # 2) تعديل غلاف دورة (حالة شبه محادثة من لوحة الإدارة)
    if ud.get("ps:cover_edit"):
        cid = ud.pop("ps:cover_edit")
        if msg.photo:
            q("UPDATE courses SET cover_file_id=? WHERE id=?", (msg.photo[-1].file_id, cid))
            await msg.reply_text("✅ تم تحديث صورة الغلاف.")
        else:
            await msg.reply_text("أرسل صورة (photo) ليكون الغلاف.")
        return
    # 3) إرفاق ملف لتذكرة دعم بعد إنشائها
    if ud.get("ps:tkt_file"):
        info = ud.pop("ps:tkt_file")
        tid = info.get("tid")
        if tid and (msg.photo or msg.document):
            ftype = "photo" if msg.photo else "document"
            fid = msg.photo[-1].file_id if msg.photo else msg.document.file_id
            q("""INSERT INTO ticket_msgs(ticket_id,sender_telegram_id,sender_role,text,created_at)
                VALUES(?,?,?,?,?)""", (tid, uid, "student", "📎 مرفق صورة/ملف", now()))
            q("UPDATE tickets SET updated_at=? WHERE id=?", (now(), tid))
            try:
                if ftype == "photo":
                    await context.bot.send_photo(qry_id, fid, caption=f"📎 مرفق للتذكرة #{tid}")
                else:
                    await context.bot.send_document(qry_id, fid, caption=f"📎 مرفق للتذكرة #{tid}")
            except Exception:
                pass
            await msg.reply_text(f"📎 أُرفق الملف بالتذكرة #{tid}.")
        else:
            await msg.reply_text("تم. يمكنك متابعة تذكرتك من «☎️ الدعم الفني المباشر».")
        return
    # 4) ملف تسليم واجب
    if ud.get("ps:asub_file"):
        aid = ud.pop("ps:asub_file")
        s = get_student(uid)
        if msg.document:
            ftype, fid = "document", msg.document.file_id
        elif msg.photo:
            ftype, fid = "photo", msg.photo[-1].file_id
        else:
            await msg.reply_text("أرفق مستنداً أو صورة، أو اكتب «تم» لإنهاء التسليم بدون ملف.")
            ud["ps:asub_file"] = aid
            return
        sub = q("SELECT * FROM assignment_subs WHERE assignment_id=? AND student_id=? ORDER BY id DESC LIMIT 1",
                (aid, s["id"]), "one")
        if sub:
            q("UPDATE assignment_subs SET file_id=?, file_type=? WHERE id=?", (fid, ftype, sub["id"]))
            await msg.reply_text("📎 أُرفق ملف الحل بالواجب وسيراه المدرب.")
        return
    # 5) إثبات دفع (دورة أو اشتراك)
    if ud.get("payment_course") or ud.get("payment_plan"):
        await _handle_proof(update, context)
        return
    # 6) تلميح عام
    await msg.reply_text(
        "📎 استلمت ملفاً.\n"
        "• لإرسال إثبات دفع: افتح الدورة ← «✍️ الالتحاق» ← اختر وسيلة الدفع، ثم أرسل الإيصال هنا.\n"
        "• لإرسال ملف للإدارة استخدم تذكرة من «☎️ الدعم الفني المباشر».")


async def _handle_proof(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    ud = context.user_data
    uid = update.effective_user.id
    file_id, ftype = None, None
    if msg.photo:
        file_id, ftype = msg.photo[-1].file_id, "photo"
    elif msg.document:
        file_id, ftype = msg.document.file_id, "document"
    if not file_id:
        await msg.reply_text("أرسل صورة الإيصال أو ملف PDF.")
        return
    is_sub = bool(ud.get("payment_plan"))
    target = ud.pop("payment_plan", None) if is_sub else ud.pop("payment_course", None)
    kind = "subscription" if is_sub else "course"
    col = "plan_id" if is_sub else "course_id"
    req = q(f"""SELECT * FROM payment_requests WHERE telegram_id=? AND status='awaiting_proof'
             AND kind=? AND {col}=? ORDER BY id DESC LIMIT 1""", (uid, kind, target or 0), "one")
    if not req:
        await msg.reply_text("لم أجد طلب دفع مفتوحاً. افتح الدورة واختر وسيلة الدفع من جديد.")
        return
    # V15.1.0 — رقم هاتف المودع إلزامي قبل قبول الإيصال: يظهر في بطاقة التأكيد للإدارة
    if not (req["payer_phone"] or "").strip():
        ud["payment_plan" if is_sub else "payment_course"] = target  # لا نستهلك الطلب
        ud["ps:payphone"] = {"req_id": int(req["id"])}
        await msg.reply_text(
            "📱 قبل إرسال الإيصال: أرسل رقم هاتف المودع\n"
            "(الرقم الذي حوّلت منه أو الذي ظهر في إيصال التحويل).\n"
            "مثال: 777123456\nثم أعد إرسال الإيصال. أو اكتب «إلغاء» لإلغاء الطلب.")
        return
    q("""UPDATE payment_requests SET proof_file_id=?, proof_type=?, status='pending', created_at=?
        WHERE id=?""", (file_id, ftype, now(), req["id"]))
    req = q("SELECT * FROM payment_requests WHERE id=?", (req["id"],), "one")
    await msg.reply_text("✅ استلمنا إثبات الدفع. طلبك قيد المراجعة وسيصلك إشعار فور الاعتماد.")
    # إشعار الإدارة مع الإثبات (الإثباتات تُرسل للإدارة فقط — حماية للبيانات)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ اعتماد", style="success", callback_data=f"pappr:{req['id']}"),
                                InlineKeyboardButton("❌ رفض", style="danger", callback_data=f"prej:{req['id']}")]])
    if kind == "subscription":
        plan = q("SELECT name FROM sub_plans WHERE id=?", (req["plan_id"],), "one")
        item_line = f"⭐ العضوية: <b>{_elite_esc(plan['name'] if plan else str(req['plan_id']))}</b>"
    else:
        course = course_by_id(req["course_id"])
        item_line = f"🎓 الدورة: <b>{_elite_esc(course['title'] if course else str(req['course_id']))}</b>"
    s = get_student(uid)
    # V15.1.0 — بطاقة تأكيد الدفع الملكية للإدارة: كل بيانات الطلب فاخرة ومفصلة
    method_row = None
    if req["method_id"]:
        method_row = q("SELECT * FROM payment_methods WHERE id=?", (req["method_id"],), "one")
    method_facts = method_transfer_lines(method_row) if method_row else []
    if not method_facts:
        method_facts = [f"💳 طريقة الدفع: <b>{_elite_esc(req['method_name'] or '—')}</b>"]
    admin_card = pay_lux_card(
        f"تأكيد دفع جديد — طلب #{req['id']}",
        "بانتظار المراجعة الملكية — اعتمد أو ارفض من الأزرار",
        [item_line,
         f"💵 المبلغ: <b>{_elite_esc(fmt_amt(req['pay_amount']))} {_elite_esc(req['pay_currency'] or pricing_currency())}</b>",
         f"👤 الطالب المودع: <b>{_elite_esc(s['full_name'] if s else str(uid))}</b> — 🆔 <code>{uid}</code>",
         f"📱 هاتف المودع: <b>{_elite_esc(req['payer_phone'] or 'لم يُرسل')}</b>"],
        method_facts + [f"🗓 وقت الإرسال: {_elite_esc(req['created_at'])}"],
        "أكاديمية لمحة التعليمية • مراجعة المدفوعات", icon="🧾")
    # بطاقة تأكيد الدفع الملكية للإدارة أولاً (notify تكتشف EliteHTML وترسل HTML تلقائياً)
    await notify_admins(context.bot, admin_card, kb)
    # ثم ملف الإثبات لكل مدير (الإثباتات تُرسل للإدارة فقط — حماية للبيانات)
    for aid in admin_ids():
        try:
            if ftype == "photo":
                await context.bot.send_photo(aid, file_id, caption=f"🧾 إثبات الطلب #{req['id']}")
            else:
                await context.bot.send_document(aid, file_id, caption=f"🧾 إثبات الطلب #{req['id']}")
        except Exception as exc:
            log.warning("تعذر إرسال الإثبات للمدير %s: %s", aid, exc)

# ------------------------- دوراتي وشهاداتي -------------------------
async def my_certificates_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    if role_of(uid) != "student":
        await qry.answer("هذه الخدمة متاحة لحساب الطالب فقط. افتح لوحة دورك الحالي.", show_alert=True)
        return
    rows = q("SELECT * FROM certificates WHERE telegram_id=? ORDER BY id DESC", (uid,), "all")
    student = get_student(uid)
    requests = q("""SELECT r.* FROM certificate_requests r JOIN students s ON s.id=r.student_id
                    WHERE s.telegram_id=? AND r.status IN ('pending','rejected') ORDER BY r.id DESC LIMIT 10""",
                 (uid,), "all")
    lines = ["🏆 شهاداتك وطلباتك", "━━━━━━━━━━━━━━━━━━"]
    for req in requests:
        lines.append(("⏳ قيد المراجعة" if req["status"] == "pending" else "❌ مرفوض") +
                     f" · {req['course_title_snapshot']} · #{req['id']}")
    kb = []
    for cert in rows:
        status = cert["status"] or "active"
        state = {"active":"سارية ✅", "suspended":"موقوفة مؤقتاً ⏸", "revoked":"ملغاة ⛔", "replaced":"مستبدلة ♻️"}.get(status, status)
        lines.append(f"🎓 {cert['course_title']} · {state}\n🔑 {cert['code']}")
        if status == "active":
            kb.append([InlineKeyboardButton(f"📥 تحميل {cert['course_title'][:22]}", style="primary", callback_data=f"certdl:{cert['id']}"),
                       InlineKeyboardButton("🔗 تحقق عام", style="primary", callback_data=f"cshare:{cert['id']}")])
    if rows or requests:
        await swap(qry, "\n\n".join(lines),
                   InlineKeyboardMarkup(kb) if kb else None)
    else:
        # V15.0.0 — حالة فارغة ملكية موجِّهة
        await swap(qry, elite_card(
            "خزانة شهاداتك", "كل إنجاز يضيف ميدالية إلى خزانتك",
            [elite_stat("الشهادات", 0, "🏅")],
            ["✦ أكمل دروس دورة حتى آخرها ثم اطلب شهادتك بضغطة واحدة.",
             "✦ شهاداتك هنا محفوظة دائماً وقابلة للتنزيل والتحقق."],
            "أكاديمية لمحة التعليمية • الشهادات", icon="🏅"))


async def my_certificates(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await guest_or_banned_reply(update):
        return
    uid = update.effective_user.id
    rows = q("SELECT * FROM certificates WHERE telegram_id=? ORDER BY id DESC", (uid,), "all")
    student = get_student(uid)
    requests = q("""SELECT r.* FROM certificate_requests r JOIN students s ON s.id=r.student_id
                    WHERE s.telegram_id=? AND r.status IN ('pending','rejected') ORDER BY r.id DESC LIMIT 10""",
                 (uid,), "all")
    if not rows and not requests:
        await update.message.reply_text(
            "لا توجد شهادات أو طلبات بعد 🌱\nأكمل متطلبات الدورة ليُتاح لك طلب شهادة إتمام.")
        return
    lines = ["🏆 شهاداتك وطلباتك:", ""]
    for req in requests:
        if req["status"] == "pending":
            lines.append(f"⏳ طلب قيد المراجعة — {req['course_title_snapshot']} (#{req['id']})")
        else:
            lines.append(f"❌ رُفض طلب — {req['course_title_snapshot']} (#{req['id']})\nالسبب: {req['rejection_reason'] or 'يرجى التواصل مع الإدارة'}")
    if requests and rows:
        lines.append("")
    kb = []
    for r in rows:
        st = (r["status"] or "active")
        flag = " ⛔ (ملغاة)" if st == "revoked" else (" ⏸ (موقوفة)" if st == "suspended" else (" ♻️ (بديلة)" if st == "replaced" else ""))
        kind = " — شهادة حضور" if r["kind"] == "attendance" else ""
        lines.append(f"• {r['course_title']}{kind}{flag}\n  🔑 {r['code']} — {r['created_at']}")
        if st == "active":
            kb.append([InlineKeyboardButton(f"📥 تحميل: {r['course_title'][:22]}", style="primary",
                                            callback_data=f"certdl:{r['id']}"),
                       InlineKeyboardButton("🔗 تحقق عام", style="primary", callback_data=f"cshare:{r['id']}")])
    lines.append("\nللتحقق العلني: أرسل رقم الشهادة كما هو، أو استخدم /verify + الرقم")
    await lux_screen(update, "\n".join(lines), kb=InlineKeyboardMarkup(kb) if kb else None)


async def cshare_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """🔗 V15.0.0 — بطاقة تحقق عامة قابلة للمشاركة (اقتراح المالك): كل شهادة
    تحمل رابط تحقق مفتوحاً — دعاية حقيقية للطالب وللأكاديمية معاً."""
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    cert = q("SELECT * FROM certificates WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not cert or int(cert["telegram_id"]) != int(uid):
        await qry.answer("الشهادة لا تعود لحسابك", show_alert=True)
        return
    if (cert["status"] or "active") != "active":
        await qry.answer("الشهادة غير سارية حالياً — لا بطاقة تحقق", show_alert=True)
        return
    bu = bot_username_from_bot(context.bot)
    link = f"https://t.me/{bu}?start=verify_{cert['code']}" if bu else f"أرسل للبوت رقم الشهادة: {cert['code']}"
    card = EliteHTML(
        ELITE_BRAND + "\n" + ELITE_RULE + "\n"
        "🏆 <b>شهادة معتمدة — أكاديمية لمحة التعليمية</b>\n\n"
        f"🎓 الحاصل: <b>{_elite_esc(cert['student_name'])}</b>\n"
        f"📚 البرنامج: <b>{_elite_esc(cert['course_title'])}</b>\n"
        f"🗓 الإصدار: {str(cert['created_at'])[:10]}\n"
        f"🔑 رقم التحقق: <code>{_elite_esc(cert['code'])}</code>\n\n"
        f"✅ تحقّق من صحة الشهادة فوراً عبر الرابط:\n{link}\n\n"
        "✨ انسخها أو أعد توجيهها للجميع — التوثيق المفتوح يرفع قيمة إنجازك.")
    try:
        await context.bot.send_message(qry.message.chat_id, card,
                                       parse_mode=ParseMode.HTML, protect_content=False)
        await qry.answer("بطاقة التحقق جاهزة أسفل الشاشة — شاركها بفخر ✨")
    except Exception:
        await qry.answer("تعذر تجهيز البطاقة الآن", show_alert=True)


async def certdl_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if role_of(qry.from_user.id) != "student":
        await qry.answer("تنزيل الشهادات من واجهة الطالب فقط.", show_alert=True)
        return
    try:
        cert_id = int(qry.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await qry.message.reply_text("تعذر تحديد الشهادة. افتح قسم شهاداتي وحاول مجدداً.")
        return
    cert = q("SELECT * FROM certificates WHERE id=?", (cert_id,), "one")
    if not cert or int(cert["telegram_id"]) != int(qry.from_user.id):
        await qry.answer("هذه الشهادة لا تخص حسابك", show_alert=True)
        return
    if (cert["status"] or "active") != "active":
        await qry.answer("هذه الشهادة غير سارية (ملغاة أو بديلة)", show_alert=True)
        return

    # إعادة التوليد مقصودة حتى يحصل كل طالب على القالب الفاخر الأحدث — في خيط عامل
    # حتى لا يجمد توليد PDF حلقة الأحداث ويوقف الأكاديمية كلها على ضغطة واحدة.
    path = await asyncio.to_thread(
        build_certificate_pdf, cert["student_name"], cert["course_title"],
        cert["code"], cert["grade"], bot_username(context),
        kind=cert["kind"] or "completion")
    if path and _valid_certificate_pdf(path):
        q("UPDATE certificates SET pdf_path=? WHERE id=?", (path, cert["id"]))
    else:
        path = None

    try:
        if not _valid_certificate_pdf(path):
            raise RuntimeError("لم يتم إنشاء ملف PDF صالح. تحقق من تثبيت reportlab وqrcode وخط Amiri ومجلد الشهادات.")
        with open(path, "rb") as f:
            if f.read(5) != b"%PDF-":
                raise RuntimeError("ملف الشهادة الناتج ليس PDF صالحاً")
            f.seek(0)
            await context.bot.send_document(
                chat_id=qry.message.chat_id,
                document=f,
                filename=f"LAMHAH_Certificate_{cert['code']}.pdf",
                caption=(f"🏆 شهادتك المعتمدة في دورة «{cert['course_title']}»\n"
                         f"🔑 رقم الشهادة: {cert['code']}\n"
                         "احتفظ بالملف ويمكنك مشاركته أو طباعته."),
                # شهادة الطالب هي الملف الوحيد القابل للتنزيل دون ترخيص محتوى.
                # بقية ملفات الدروس تظل محمية وتخضع لمسار الترخيص الحالي.
                protect_content=False,
                read_timeout=60,
                write_timeout=60)
        log.info("Certificate PDF delivered: certificate_id=%s telegram_id=%s", cert["id"], qry.from_user.id)
    except Exception as exc:
        log.exception("فشل إرسال ملف الشهادة %s إلى %s", cert_id, qry.from_user.id)
        await qry.message.reply_text(
            "⚠️ تعذر إرسال ملف الشهادة هذه المرة. لم نفقد الشهادة أو اعتمادها.\n"
            "تم تسجيل الخطأ وإبلاغ الإدارة، ويمكنك المحاولة مجدداً بعد قليل.")
        try:
            await notify_admins(context.bot,
                f"⚠️ فشل تنزيل شهادة PDF\nرقم الشهادة: {cert['code']}\n"
                f"الطالب: {cert['student_name']} ({cert['telegram_id']})\n"
                f"الخطأ: {str(exc)[:250]}")
        except Exception:
            log.exception("تعذر إشعار الإدارة بفشل تنزيل الشهادة")

# ------------------------- المحفظة والإحالات -------------------------
async def ins_payout_info(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not can_teach(update.effective_user.id) or is_admin(update.effective_user.id):
        await update.message.reply_text("هذه الخدمة مخصصة للمدربين المعتمدين.")
        return
    s = get_student(update.effective_user.id)
    method = q("SELECT * FROM instructor_payout_methods WHERE instructor_id=? AND is_active=1", (s["id"],), "one")
    if method:
        details = (f"💳 وسيلة استلام مستحقاتك الحالية\n\n"
                   f"الجهة: {method['provider_name']}\n"
                   f"صاحب الحساب: {method['account_holder']}\n"
                   f"رقم الحساب/المحفظة: {method['account_identifier']}\n"
                   f"رقم الهاتف: {method['phone_number'] or '—'}")
        action = "تعديل أو استبدال الوسيلة"
    else:
        details = "لم تضف وسيلة لاستلام مستحقاتك بعد."
        action = "إضافة وسيلة استلام"
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"➕ {action}", style="primary", callback_data="v12payout")],
        [InlineKeyboardButton("💸 طلب سحب المستحقات", style="danger", callback_data="v12wdstart")],
    ])
    await lux_screen(update, details, kb=kb)


async def v12_payout_start_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not can_teach(qry.from_user.id) or is_admin(qry.from_user.id):
        await qry.answer("للمدربين المعتمدين فقط", show_alert=True)
        return
    context.user_data["ps:v12payout"] = {"stage": 1}
    await qry.message.reply_text("أرسل اسم وسيلة الاستلام (مثال: الكريمي، جيب، جوالي، حوالة بنكية):")


async def ps_v12payout(update, context, payload):
    msg = update.message
    text = (msg.text or "").strip()
    stage = int(payload.get("stage", 1)) if isinstance(payload, dict) else 1
    if stage == 1:
        if len(text) < 2:
            await msg.reply_text("اسم الوسيلة قصير. أرسله مرة أخرى:")
            return
        context.user_data["ps:v12payout"] = {"stage": 2, "provider": text[:100]}
        await msg.reply_text("أرسل اسم صاحب الحساب كما يظهر لدى مزود الخدمة:")
        return
    if stage == 2:
        if len(text) < 2:
            await msg.reply_text("أرسل اسم صاحب الحساب بشكل صحيح:")
            return
        context.user_data["ps:v12payout"] = {"stage": 3, "provider": payload["provider"], "holder": text[:120]}
        await msg.reply_text("أرسل رقم الحساب أو رقم المحفظة أو IBAN:")
        return
    if len(text) < 4:
        await msg.reply_text("الرقم قصير جداً. أعد إرساله:")
        return
    s = get_student(update.effective_user.id)
    if not s or s["role"] != "instructor":
        context.user_data.pop("ps:v12payout", None)
        await msg.reply_text("لم يعد حسابك ضمن المدربين المعتمدين.")
        return
    stamp = now()
    with tx() as con:
        con.execute("UPDATE instructor_payout_methods SET is_active=0, updated_at=? WHERE instructor_id=? AND is_active=1",
                    (stamp, s["id"]))
        con.execute("""INSERT INTO instructor_payout_methods(instructor_id,provider_name,account_holder,
                       account_identifier,phone_number,extra_details,is_active,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,1,?,?)""",
                    (s["id"], payload["provider"], payload["holder"], text[:160], "", "", stamp, stamp))
    context.user_data.pop("ps:v12payout", None)
    _v12_audit(update.effective_user.id, "instructor_payout_method_saved", "instructor", s["id"])
    await msg.reply_text("✅ تم حفظ وسيلة استلام المستحقات بشكل آمن. يمكنك تحديثها في أي وقت من «💳 بيانات السحب».")


async def v12_withdraw_start_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not can_teach(qry.from_user.id) or is_admin(qry.from_user.id):
        await qry.answer("للمدربين المعتمدين فقط", show_alert=True)
        return
    s = get_student(qry.from_user.id)
    method = q("SELECT * FROM instructor_payout_methods WHERE instructor_id=? AND is_active=1", (s["id"],), "one")
    if not method:
        await qry.message.reply_text("أضف وسيلة استلام أولاً من زر «💳 بيانات السحب».")
        return
    available, _, cur = wallet_summary(s["id"])
    minimum = float(get_setting("min_withdraw", "10") or 10)
    if available < minimum:
        await qry.answer(f"رصيدك المتاح {fmt_amt(available)} {cur}، والحد الأدنى {fmt_amt(minimum)}.", show_alert=True)
        return
    context.user_data["ps:v12wd"] = True
    await qry.message.reply_text(f"💸 الرصيد المتاح: {fmt_amt(available)} {cur}\nوسيلة الاستلام: {method['provider_name']} — {method['account_identifier']}\nأرسل المبلغ المطلوب سحبه:")


async def ps_v12wd(update, context, _payload):
    context.user_data.pop("ps:v12wd", None)
    s = get_student(update.effective_user.id)
    if not s or s["role"] != "instructor":
        await update.message.reply_text("هذه الخدمة مخصصة للمدربين المعتمدين.")
        return
    try:
        amount = round(float((update.message.text or "").strip().replace(",", ".")), 2)
        if amount <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("أرسل مبلغاً صحيحاً أكبر من صفر.")
        return
    minimum = float(get_setting("min_withdraw", "10") or 10)
    method = q("SELECT * FROM instructor_payout_methods WHERE instructor_id=? AND is_active=1", (s["id"],), "one")
    if not method:
        await update.message.reply_text("لا توجد وسيلة استلام فعالة. أضف وسيلة أولاً.")
        return
    currency = pricing_currency()
    stamp = now()
    try:
        with tx() as con:
            pos = con.execute("""SELECT COALESCE(SUM(amount),0) FROM wallet_tx WHERE student_id=?
                                  AND status='available' AND kind IN ('reward','due','adjust')""", (s["id"],)).fetchone()[0]
            held = con.execute("""SELECT COALESCE(SUM(amount),0) FROM wallet_tx WHERE student_id=?
                                  AND kind='withdrawal' AND status IN ('paid','requested')""", (s["id"],)).fetchone()[0]
            available = round(float(pos or 0) - float(held or 0), 2)
            if amount < minimum or amount > available:
                raise ValueError(f"المبلغ يجب أن يكون بين {fmt_amt(minimum)} و{fmt_amt(available)} {currency}.")
            cur = con.execute("""INSERT INTO instructor_withdrawal_requests(instructor_id,payout_method_id,
                              amount_minor,currency_code,status,instructor_note,requested_at)
                              VALUES(?,?,?,?, 'pending','',?)""",
                              (s["id"], method["id"], int(round(amount * 100)), currency, stamp))
            request_id = cur.lastrowid
            wallet_cur = con.execute("""INSERT INTO wallet_tx(student_id,kind,amount,currency,status,note,ref,created_at)
                                        VALUES(?,'withdrawal',?,?, 'requested',?,?,?)""",
                                     (s["id"], amount, currency, f"سحب مدرب — طلب V12 #{request_id}",
                                      f"v12:{request_id}", stamp))
            con.execute("UPDATE instructor_withdrawal_requests SET wallet_tx_id=? WHERE id=?",
                        (wallet_cur.lastrowid, request_id))
    except ValueError as exc:
        await update.message.reply_text(str(exc))
        return
    _v12_audit(update.effective_user.id, "instructor_withdrawal_requested", "withdrawal_request", request_id)
    await update.message.reply_text(f"✅ استلمنا طلب السحب #{request_id} بمبلغ {fmt_amt(amount)} {currency}.\nتم حجز المبلغ لحين مراجعة الإدارة.")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ اعتماد وصرف", style="success", callback_data=f"wd:{wallet_cur.lastrowid}:ok"),
                                InlineKeyboardButton("❌ رفض وإرجاع الرصيد", style="danger", callback_data=f"wd:{wallet_cur.lastrowid}:no")]])
    await notify_staff(context.bot,
        f"💸 طلب سحب مدرب #{request_id}\nالمدرب: {s['full_name']} (ID: {s['telegram_id']})\n"
        f"المبلغ: {fmt_amt(amount)} {currency}\nالوسيلة: {method['provider_name']}\n"
        f"صاحب الحساب: {method['account_holder']}\nبيانات التحويل: {method['account_identifier']}",
        kb, key="payments")


async def wallet_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await guest_or_banned_reply(update):
        return
    s = get_student(update.effective_user.id)
    avail, pending, cur = wallet_summary(s["id"])
    rows = q("SELECT * FROM wallet_tx WHERE student_id=? ORDER BY id DESC LIMIT 6", (s["id"],), "all")
    label = {"reward": "مكافأة إحالة", "due": "مستحقات مدرب", "withdrawal": "عملية سحب",
             "adjust": "تسوية رصيد"}
    slabel = {"pending": "قيد الانتظار", "available": "متاحة", "requested": "قيد المراجعة",
              "paid": "مكتملة", "rejected": "مرفوضة"}
    history = ["✦ سجل الحركة المالية"]
    if rows:
        for r in rows:
            history.append(f"• {label.get(r['kind'], r['kind'])}  ·  {fmt_amt(r['amount'])} {r['currency']}  ·  {slabel.get(r['status'], r['status'])}")
    else:
        history.append("لا توجد حركات مالية حتى الآن.")
    min_w = float(get_setting("min_withdraw", "10"))
    kb = []
    facts = [elite_stat("الرصيد المتاح", f"{fmt_amt(avail)} {cur}", "◆"),
             elite_stat("الرصيد المعلق", f"{fmt_amt(pending)} {cur}", "◇")]
    if s["role"] == "instructor":
        method = q("SELECT * FROM instructor_payout_methods WHERE instructor_id=? AND is_active=1", (s["id"],), "one")
        facts.append(elite_stat("وسيلة الاستلام", f"{method['provider_name']} · {method['account_identifier']}" if method else "لم تُحدد بعد", "▣"))
        kb.append([InlineKeyboardButton("💳 إدارة وسيلة الاستلام", style="primary", callback_data="v12payout")])
        if method:
            kb.append([InlineKeyboardButton("💸 طلب سحب المستحقات", style="danger", callback_data="v12wdstart")])
    else:
        method = q("SELECT * FROM referral_payout_methods WHERE student_id=? AND is_active=1 ORDER BY id DESC LIMIT 1", (s["id"],), "one")
        facts.append(elite_stat("وسيلة سحب المكافآت", f"{method['provider_name']} · {method['account_identifier']}" if method else "لم تُحدد بعد", "▣"))
        kb.append([InlineKeyboardButton("💳 إعداد طريقة السحب", style="primary", callback_data="refpayout")])
        if method and avail >= min_w and min_w > 0:
            kb.append([InlineKeyboardButton("💸 طلب سحب مكافآت الإحالة", style="danger", callback_data="wdstart")])
        elif avail < min_w and min_w > 0:
            facts.append(elite_stat("حد السحب الأدنى", f"{fmt_amt(min_w)} {cur}", "ⓘ"))
            kb.append([InlineKeyboardButton(f"🔒 السحب متاح عند بلوغ {fmt_amt(min_w)} {cur}", callback_data="noop")])
    await lux_screen(
        update,
        elite_card("المحفظة الذكية", "إدارة رصيدك ومستحقاتك بأمان", facts, history,
                   "معاملاتك المالية محفوظة داخل سجلك الشخصي"),
        kb=InlineKeyboardMarkup(kb) if kb else None)


async def wdstart_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if can_teach(qry.from_user.id) and not is_admin(qry.from_user.id):
        await qry.answer("استخدم مسار سحب مستحقات المدرب من لوحة المدرب.", show_alert=True)
        return
    s = get_student(qry.from_user.id)
    if not s:
        await qry.answer("سجّل الدخول أولاً", show_alert=True); return
    method = q("SELECT * FROM referral_payout_methods WHERE student_id=? AND is_active=1 ORDER BY id DESC LIMIT 1", (s["id"],), "one")
    if not method:
        await qry.message.reply_text("💳 قبل طلب السحب، أضف طريقة استلام المكافآت من الزر أدناه.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("➕ إضافة طريقة السحب", style="primary", callback_data="refpayout")]]))
        return
    avail, _, cur = wallet_summary(s["id"])
    context.user_data["ps:wd"] = True
    await qry.message.reply_text(f"💸 الرصيد المتاح: {fmt_amt(avail)} {cur}\n\nوسيلة الاستلام: {method['provider_name']}\nصاحب الحساب: {method['account_holder']}\nبيانات التحويل: {method['account_identifier']}\n\nأرسل المبلغ المطلوب سحبه:")


async def ps_wd(update, context, _payload):
    uid = update.effective_user.id
    s = get_student(uid)
    if s and s["role"] == "instructor":
        context.user_data.pop("ps:wd", None)
        await update.message.reply_text("استخدم طلب سحب مستحقات المدرب من «💰 مستحقاتي».")
        return
    raw = (update.message.text or "").strip()
    context.user_data.pop("ps:wd", None)
    try:
        amount = float(raw.replace(",", "."))
        if not math.isfinite(amount):
            raise ValueError
    except ValueError:
        await update.message.reply_text("أرسل مبلغاً صحيحاً بالأرقام. وحاول من زر السحب مجدداً.")
        return
    if not s:
        await update.message.reply_text("تعذر تحديد حسابك."); return
    method = q("SELECT * FROM referral_payout_methods WHERE student_id=? AND is_active=1 ORDER BY id DESC LIMIT 1", (s["id"],), "one")
    if not method:
        await update.message.reply_text("لا توجد طريقة سحب محفوظة. افتح «💎 محفظتي» وأضف طريقة الاستلام أولاً."); return
    avail, _, cur = wallet_summary(s["id"])
    min_w = float(get_setting("min_withdraw", "10"))
    if amount < min_w or amount > avail:
        await update.message.reply_text(f"⚠️ المبلغ يجب أن يكون بين {fmt_amt(min_w)} و {fmt_amt(avail)} {cur}.")
        return
    txid = wallet_add(s["id"], "withdrawal", amount, "requested", note="طلب سحب مكافآت الإحالة")
    await update.message.reply_text(
        "✅ تم استلام طلب السحب وإرساله للإدارة.\nسيظهر الطلب قيد المراجعة حتى اعتماد التحويل أو رفضه.")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ اعتماد السحب", style="success", callback_data=f"wd:{txid}:ok"),
                                InlineKeyboardButton("❌ رفض", style="danger", callback_data=f"wd:{txid}:no")]])
    await notify_admins(context.bot,
                  f"💸 طلب سحب مكافآت إحالة #{txid}\n👤 {s['full_name']} (🆔 {uid})\n"
                  f"💵 {fmt_amt(amount)} {cur}\n💳 الوسيلة: {method['provider_name']}\n"
                  f"صاحب الحساب: {method['account_holder']}\nبيانات التحويل: {method['account_identifier']}\n"
                  f"الهاتف: {method['phone_number'] or '—'}", kb)


async def referral_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await guest_or_banned_reply(update):
        return
    s = get_student(update.effective_user.id)
    bu = bot_username(context)
    code = ensure_ref_code(s)
    link = f"https://t.me/{bu}?start=ref_{code}" if bu else f"start=ref_{code} (سيظهر الرابط بعد تشغيل البوت)"
    n_reg = q("SELECT COUNT(*) AS c FROM referrals WHERE referrer_id=?", (s["id"],), "one")["c"]
    n_buy = q("SELECT COUNT(*) AS c FROM referrals WHERE referrer_id=? AND status='purchased'", (s["id"],), "one")["c"]
    pct = get_setting("reward_percent", "10")
    hold = get_setting("reward_hold_days", "3")
    _, pending, cur = wallet_summary(s["id"])
    payout = q("SELECT * FROM referral_payout_methods WHERE student_id=? AND is_active=1 ORDER BY id DESC LIMIT 1", (s["id"],), "one")
    avail, _, _ = wallet_summary(s["id"])
    body = ("🎁 برنامج إحالة الأصدقاء\n\n"
        f"🔗 رابطك الخاص:\n{link}\n\n"
        f"🔑 كودك: {code}\n👥 أصدقاء انضموا: {n_reg}\n🛒 منهم من اشترى: {n_buy}\n"
        f"💵 نسبة مكافأتك: {pct}% من كل عملية شراء (تتوفر للسحب بعد {hold} أيام)\n"
        f"⏳ مكافآت معلقة حالياً: {fmt_amt(pending)} {cur}\n"
        f"💰 رصيد متاح للسحب: {fmt_amt(avail)} {cur}\n"
        f"💳 طريقة السحب: {payout['provider_name']} — {payout['account_identifier']}" if payout else
        "🎁 برنامج إحالة الأصدقاء\n\n" + f"🔗 رابطك الخاص:\n{link}\n\n🔑 كودك: {code}\n👥 أصدقاء انضموا: {n_reg}\n🛒 منهم من اشترى: {n_buy}\n💵 نسبة مكافأتك: {pct}% (تتوفر للسحب بعد {hold} أيام)\n⏳ مكافآت معلقة: {fmt_amt(pending)} {cur}\n💰 رصيد متاح: {fmt_amt(avail)} {cur}\n💳 لم تضف طريقة سحب بعد.")
    min_w = float(get_setting("min_withdraw", "10") or 10)
    payout_buttons = [[InlineKeyboardButton("💳 إعداد / تعديل طريقة السحب", style="primary", callback_data="refpayout")]] if payout else [[InlineKeyboardButton("➕ إضافة طريقة السحب", style="primary", callback_data="refpayout")]]
    if payout and avail >= min_w:
        payout_buttons.append([InlineKeyboardButton("💸 طلب سحب المكافآت", style="danger", callback_data="wdstart")])
    kb = InlineKeyboardMarkup(payout_buttons)
    await lux_screen(update, body + "\n\n⚖️ تُحتسب المكافأة على الشراءات المدفوعة فقط، ولا تُحتسب الإحالة الذاتية أو الحسابات الوهمية.", kb=kb, protect_content=False)

# ------------------------- طريقة سحب مكافآت الإحالة -------------------------
async def refpayout_start_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query; await qry.answer()
    s = get_student(qry.from_user.id)
    if not s or s["role"] == "instructor" or is_admin(qry.from_user.id):
        await qry.answer("هذه الطريقة مخصصة لمكافآت إحالة الأعضاء.", show_alert=True); return
    context.user_data["ps:refpayout"] = {"stage": 1}
    available = [x for x in DEFAULT_METHODS if x[0] not in CRYPTO_KEYS]
    kb = [[InlineKeyboardButton(name, callback_data=f"rpprov:{key}")]
          for key, name in available]
    await qry.message.reply_text(elite_card("طريقة السحب", "اختر وسيلة الاستلام المتاحة",
        [elite_stat("الخطوة", "1 من 3", "◆")],
        ["اختر محفظتك أو وسيلة التحويل من الأزرار التالية."],
        "أكاديمية لمحة التعليمية • إعدادات السحب", parse_mode=ParseMode.HTML), reply_markup=InlineKeyboardMarkup(kb))

async def refpayout_provider_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    s = get_student(qry.from_user.id)
    if not s or s["role"] == "instructor" or is_admin(qry.from_user.id):
        await qry.answer("هذه الطريقة مخصصة لمكافآت إحالة الأعضاء.", show_alert=True)
        return
    key = qry.data.split(":", 1)[1]
    provider = next((name for k, name in DEFAULT_METHODS if k == key and k not in CRYPTO_KEYS), None)
    if not provider:
        await qry.answer("وسيلة غير متاحة", show_alert=True)
        return
    context.user_data["ps:refpayout"] = {"stage": 2, "provider": provider}
    await swap(qry, elite_card("بيانات صاحب المحفظة", provider,
        [elite_stat("الخطوة", "2 من 3", "◆")],
        ["أرسل الاسم المسجل لدى مزود المحفظة."],
        "أكاديمية لمحة التعليمية • إعدادات السحب"), None)


async def ps_refpayout(update, context, payload):
    msg=update.message; text=(msg.text or "").strip(); stage=int(payload.get("stage",1))
    s=get_student(update.effective_user.id)
    if not s or s["role"] == "instructor":
        context.user_data.pop("ps:refpayout",None); await msg.reply_text("هذه الخدمة غير متاحة لهذا الحساب."); return
    if stage==1:
        if len(text)<2: await msg.reply_text("أرسل اسم وسيلة صحيحاً:"); return
        context.user_data["ps:refpayout"]={"stage":2,"provider":text[:100]}
        await msg.reply_text("أرسل اسم صاحب الحساب:"); return
    if stage==2:
        if len(text)<2: await msg.reply_text("أرسل اسم صاحب الحساب بشكل صحيح:"); return
        context.user_data["ps:refpayout"]={"stage":3,"provider":payload["provider"],"holder":text[:120]}
        await msg.reply_text("أرسل رقم الحساب أو المحفظة أو IBAN:"); return
    if len(text)<4: await msg.reply_text("البيانات قصيرة؛ أرسل رقم الحساب أو المحفظة كاملاً:"); return
    stamp=now()
    with tx() as con:
        con.execute("UPDATE referral_payout_methods SET is_active=0,updated_at=? WHERE student_id=? AND is_active=1",(stamp,s["id"]))
        con.execute("INSERT INTO referral_payout_methods(student_id,provider_name,account_holder,account_identifier,is_active,created_at,updated_at) VALUES(?,?,?,?,1,?,?)",
                    (s["id"],payload["provider"],payload["holder"],text[:160],stamp,stamp))
    context.user_data.pop("ps:refpayout",None)
    await msg.reply_text("✅ تم حفظ طريقة استلام مكافآتك. ستظهر تلقائياً عند طلب السحب.")

# ------------------------- محادثة مباشرة بين العضو والإدارة -------------------------
async def academy_chat_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await guest_or_banned_reply(update): return
    s=get_student(update.effective_user.id)
    if not s: return
    thread=q("SELECT * FROM academy_chat_threads WHERE student_id=? AND status='open' ORDER BY id DESC LIMIT 1",(s["id"],),"one")
    if not thread:
        tid=q("INSERT INTO academy_chat_threads(student_id,status,subject,created_at,updated_at,last_sender_role) VALUES(?,'open','محادثة الإدارة',?,?,'user')",(s["id"],now(),now()))
        thread=q("SELECT * FROM academy_chat_threads WHERE id=?",(tid,),"one")
    context.user_data["ps:academy_chat"]={"thread_id":thread["id"]}
    msgs=q("SELECT * FROM academy_chat_messages WHERE thread_id=? ORDER BY id DESC LIMIT 12",(thread["id"],),"all")
    lines=[f"💬 محادثة الإدارة · #{thread['id']}","━━━━━━━━━━━━━━━━━━"]
    for m in reversed(msgs):
        who="أنت" if m["sender_role"]=="user" else "الإدارة"
        lines.append(f"{who} · {m['created_at']}\n{m['body']}")
    lines.append("\nأرسل رسالتك الآن، وستصل مباشرة إلى فريق الإدارة. يمكنك إنهاء المحادثة من الزر أدناه.")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔴 إنهاء المحادثة", style="success", callback_data=f"chatend:{thread['id']}")]])
    await lux_screen(update, "\n\n".join(lines) + "\n\n" + "إجراءات المحادثة", kb=kb)

async def academy_chat_end_confirm_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try:
        tid = int(qry.data.split(":")[1])
    except (ValueError, IndexError):
        return
    s = get_student(qry.from_user.id)
    thread = q("SELECT * FROM academy_chat_threads WHERE id=? AND status='open'", (tid,), "one")
    if not s or not thread or int(thread["student_id"]) != int(s["id"]):
        await qry.answer("المحادثة غير متاحة", show_alert=True)
        return
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ نعم، إنهاء المحادثة", style="success", callback_data=f"chatendyes:{tid}")],
                               [InlineKeyboardButton("↩️ العودة للمحادثة", style="primary", callback_data=f"chatback:{tid}")]])
    await swap(qry, "💬 محادثة الإدارة\n\nهل تريد إنهاء هذه المحادثة؟ سيظل سجل الرسائل محفوظاً ويمكنك بدء محادثة جديدة لاحقاً.", kb)


async def academy_chat_end_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try:
        tid = int(qry.data.split(":")[1])
    except (ValueError, IndexError):
        return
    s = get_student(qry.from_user.id)
    thread = q("SELECT * FROM academy_chat_threads WHERE id=? AND status='open'", (tid,), "one")
    if not s or not thread or int(thread["student_id"]) != int(s["id"]):
        await qry.answer("المحادثة غير متاحة", show_alert=True)
        return
    q("UPDATE academy_chat_threads SET status='closed',updated_at=? WHERE id=? AND status='open'", (now(), tid))
    payload = context.user_data.get("ps:academy_chat") or {}
    if int(payload.get("thread_id", 0)) == tid:
        context.user_data.pop("ps:academy_chat", None)
    await swap(qry, "🔒 تم إنهاء المحادثة بنجاح.\n\nحُفظ سجل المحادثة، ويمكنك العودة لفتح محادثة جديدة عند الحاجة.", None)


async def academy_chat_back_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try:
        tid = int(qry.data.split(":")[1])
    except (ValueError, IndexError):
        return
    s = get_student(qry.from_user.id)
    thread = q("SELECT * FROM academy_chat_threads WHERE id=? AND status='open'", (tid,), "one")
    if not s or not thread or int(thread["student_id"]) != int(s["id"]):
        await qry.answer("المحادثة غير متاحة", show_alert=True)
        return
    context.user_data["ps:academy_chat"] = {"thread_id": tid}
    await swap(qry, f"💬 محادثة الإدارة · #{tid}\n\nالمحادثة مفتوحة. أرسل رسالتك في رسالة جديدة.",
               InlineKeyboardMarkup([[InlineKeyboardButton("🔴 إنهاء المحادثة", style="success", callback_data=f"chatend:{tid}")]]))


async def ps_academy_chat(update, context, payload):
    text=(update.message.text or "").strip(); tid=int(payload.get("thread_id",0))
    if text in ("إنهاء المحادثة","انهاء المحادثة","/cancel"):
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("نعم، إنهاء المحادثة", style="success", callback_data=f"chatend:{tid}")],
                                   [InlineKeyboardButton("العودة للمحادثة", style="primary", callback_data=f"chatback:{tid}")]])
        await update.message.reply_text("هل تريد إنهاء هذه المحادثة؟ سيبقى سجل الرسائل محفوظاً.", reply_markup=kb)
        return
    if not text: await update.message.reply_text("أرسل رسالة نصية واضحة."); return
    thread=q("SELECT * FROM academy_chat_threads WHERE id=? AND status='open'",(tid,),"one")
    if not thread: context.user_data.pop("ps:academy_chat",None); await update.message.reply_text("المحادثة غير متاحة؛ افتح محادثة جديدة."); return
    q("INSERT INTO academy_chat_messages(thread_id,sender_telegram_id,sender_role,body,created_at) VALUES(?,?,'user',?,?)",(tid,update.effective_user.id,text[:3500],now()))
    q("UPDATE academy_chat_threads SET updated_at=?,last_sender_role='user' WHERE id=?",(now(),tid))
    kb=InlineKeyboardMarkup([[InlineKeyboardButton("💬 فتح المحادثة والرد", style="primary",callback_data=f"adchat:{tid}")]])
    st=student_by_id(thread["student_id"])
    await notify_staff(context.bot,f"💬 رسالة جديدة في محادثة #{tid}\nالعضو: {st['full_name'] if st else 'عضو'} · Telegram ID: {update.effective_user.id}\n\n{text[:1200]}",kb,key="tickets")
    await update.message.reply_text("📨 وصلت رسالتك إلى الإدارة. ستظهر إجابتهم داخل هذه المحادثة.")
    await update.message.reply_text("إجراءات المحادثة", reply_markup=InlineKeyboardMarkup(
        [[InlineKeyboardButton("🔴 إنهاء المحادثة", style="success", callback_data=f"chatend:{tid}")]]))

async def admin_chat_inbox(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid=update.effective_user.id
    if not (is_admin(uid) or can(uid,"tickets")):
        await update.effective_message.reply_text("للإدارة والمشرفين المصرح لهم فقط."); return
    rows=q("SELECT t.*,s.full_name,s.telegram_id FROM academy_chat_threads t JOIN students s ON s.id=t.student_id WHERE t.status='open' ORDER BY t.updated_at DESC LIMIT 30",fetch="all")
    kb=[]; lines=["💬 صندوق محادثات الأعضاء","━━━━━━━━━━━━━━━━━━"]
    # آخر رسالة لكل محادثة في استعلام واحد (كان استعلاماً لكل محادثة)
    last_map = {}
    if rows:
        tids = [t["id"] for t in rows]
        marks = ",".join("?" for _ in tids)
        for r in q(f"SELECT m.thread_id, m.body FROM academy_chat_messages m "
                   f"JOIN (SELECT thread_id, MAX(id) AS mid FROM academy_chat_messages "
                   f"WHERE thread_id IN ({marks}) GROUP BY thread_id) x ON x.mid=m.id",
                   tuple(tids), "all"):
            last_map[r["thread_id"]] = r["body"]
    for t in rows:
        mark="جديد" if t["last_sender_role"]=="user" else "بانتظار العضو"
        last_body = last_map.get(t["id"]) or "لا توجد رسائل"
        lines.append(f"#{t['id']} · {t['full_name']} · {mark}\n{last_body[:100]}")
        kb.append([InlineKeyboardButton(f"💬 #{t['id']} · {t['full_name'][:22]}",callback_data=f"adchat:{t['id']}")])
    await lux_screen(update, "\n\n".join(lines) if rows else "لا توجد محادثات مفتوحة حالياً.",
                     kb=InlineKeyboardMarkup(kb) if kb else None)

async def admin_chat_open_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry=update.callback_query; await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id,"tickets")):
        await qry.answer("غير مصرح",show_alert=True); return
    tid=int(qry.data.split(":")[1]); thread=q("SELECT t.*,s.full_name,s.telegram_id FROM academy_chat_threads t JOIN students s ON s.id=t.student_id WHERE t.id=?",(tid,),"one")
    if not thread: await qry.answer("المحادثة غير موجودة",show_alert=True); return
    msgs=q("SELECT * FROM academy_chat_messages WHERE thread_id=? ORDER BY id DESC LIMIT 18",(tid,),"all")
    q("UPDATE academy_chat_messages SET read_at=? WHERE thread_id=? AND sender_role='user' AND COALESCE(read_at,'')=''",(now(),tid))
    lines=[f"💬 محادثة #{tid} · {thread['full_name']} · {thread['telegram_id']}","━━━━━━━━━━━━━━━━━━"]
    for m in reversed(msgs): lines.append(("👤 العضو" if m["sender_role"]=="user" else "👑 الإدارة")+f" · {m['created_at']}\n{m['body']}")
    context.user_data["ps:admin_chat_reply"]={"thread_id":tid}
    await qry.message.reply_text("\n\n".join(lines)+"\n\n✍️ اكتب ردك الآن؛ سيصل إلى العضو مباشرة.")

async def ps_admin_chat_reply(update, context, payload):
    text=(update.message.text or "").strip(); tid=int(payload.get("thread_id",0))
    if not text: await update.message.reply_text("اكتب نص الرد:"); return
    thread=q("SELECT t.*,s.telegram_id,s.full_name FROM academy_chat_threads t JOIN students s ON s.id=t.student_id WHERE t.id=?",(tid,),"one")
    if not thread: context.user_data.pop("ps:admin_chat_reply",None); await update.message.reply_text("المحادثة غير موجودة."); return
    q("INSERT INTO academy_chat_messages(thread_id,sender_telegram_id,sender_role,body,created_at) VALUES(?,?,'admin',?,?)",(tid,update.effective_user.id,text[:3500],now()))
    q("UPDATE academy_chat_threads SET updated_at=?,last_sender_role='admin' WHERE id=?",(now(),tid))
    context.user_data.pop("ps:admin_chat_reply",None)
    student_chat_kb = InlineKeyboardMarkup([[InlineKeyboardButton("💬 متابعة المحادثة", style="success", callback_data=f"chatback:{tid}")],
                                             [InlineKeyboardButton("🔴 إنهاء المحادثة", style="success", callback_data=f"chatend:{tid}")]])
    await notify(context.bot,thread["telegram_id"],f"👑 رد الإدارة · محادثة #{tid}\n\n{text[:3000]}\n\nيمكنك متابعة الرد أو إنهاء المحادثة من الأزرار بالأسفل.",student_chat_kb)
    await update.message.reply_text("✅ تم إرسال ردك إلى العضو.")

# ------------------------- الاشتراكات -------------------------
async def subs_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """مركز العضويات الفاخرة — أزرار ملكية أولاً (بطلب المالك V14.1.0).
    كل عضوية زر فاخر مستقل، والنصوص قليلة ومنظمة داخل بطاقة ملكية."""
    if await guest_or_banned_reply(update):
        return
    s = get_student(update.effective_user.id)
    sub = active_sub(s["id"])
    plans = q("SELECT * FROM sub_plans WHERE enabled=1 ORDER BY tier,id", fetch="all")
    facts = []
    if sub:
        plan = q("SELECT * FROM sub_plans WHERE id=?", (sub["plan_id"],), "one")
        tier = int(sub["tier"] or 0)
        eligible = q("SELECT id,title FROM courses WHERE sub_tier>0 AND sub_tier<=? AND is_published=1 AND approval='approved' ORDER BY title", (tier,), "all")
        access_count = q("SELECT COUNT(*) AS c FROM enrollments WHERE student_id=? AND status='active' AND source='subscription'", (s["id"],), "one")["c"]
        facts = [elite_stat("العضوية الحالية", plan["name"] if plan else f"الفئة {tier}", "👑"),
                 elite_stat("المستوى", f"Tier {tier}", "⚡"),
                 elite_stat("تاريخ الانتهاء", sub["expires_at"], "⏱"),
                 elite_stat("دورات مفعلة عبر الاشتراك", access_count, "📖"),
                 elite_stat("الدورات المشمولة حالياً", len(eligible), "🎯")]
    else:
        facts = [elite_stat("حالة العضوية", "لا يوجد اشتراك نشط", "⏱"),
                 elite_stat("الوصول الحالي", "الدورات المجانية أو التي التحقت بها منفرداً", "📖")]
    kb = []
    crown = {"1": "👑", "2": "♛", "3": "👑"}
    for p in plans:
        included = q("SELECT COUNT(*) AS c FROM courses WHERE sub_tier>0 AND sub_tier<=? AND is_published=1 AND approval='approved'", (p["tier"],), "one")["c"]
        badge = crown.get(str(p["tier"]), "✦")
        label = f"{badge} {p['name']} · {money(p['price']) if p['price'] else 'مجانية'} · {p['duration_days']} يوم · {included} دورة"
        kb.append([InlineKeyboardButton(label[:64], callback_data=f"subspreview:{p['id']}")])
    if sub:
        body = ["✦ مزاياك مفعلة تلقائياً للدورات المشمولة بفئتك.",
                "✦ لا تحتاج لشراء الدورة المشمولة منفرداً ما دام اشتراكك نشطاً.",
                "✦ عند الانتهاء يتوقف الوصول المشترك فقط، وتسجيلاتك المشتراة تبقى."]
    else:
        body = ["✦ فتح الدورات المشمولة بفئة عضويتك تلقائياً.",
                "✦ إضافتها إلى «دوراتي» ومتابعتها طوال مدة الاشتراك.",
                "✦ تذكير قبل الانتهاء بثلاثة أيام — ثم إشعار عند انتهاء الصلاحية."]
    if not plans:
        kb = [[InlineKeyboardButton("☎️ التواصل مع الدعم", style="primary", callback_data="noop")]]
        card = elite_card("مركز العضويات الفاخرة", "لا توجد عضويات متاحة للطلب حالياً",
                          facts + [elite_stat("الباقات المنشورة", "لا توجد باقات مفعّلة", "◇")],
                          body + ["✦ لم تنشر الإدارة أي عضوية فعلية حتى الآن.",
                                  "✦ لن نعرض باقات تجريبية أو أسعاراً افتراضية أبداً — ستظهر العضويات هنا بعد إعدادها واعتمادها من الإدارة."],
                          "أكاديمية لمحة التعليمية • مركز العضويات", icon="👑")
    else:
        card = elite_card("مركز العضويات الفاخرة", "اختر عضويتك الملكية من الأزرار أدناه",
                          facts, body, "أكاديمية لمحة التعليمية • مركز العضويات", icon="👑")
    await lux_screen(update, card, kb=InlineKeyboardMarkup(kb))


async def subspreview_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    s = get_student(qry.from_user.id)
    try:
        pid = int(qry.data.split(":", 1)[1])
    except Exception:
        await qry.message.reply_text("تعذر تحديد العضوية المطلوبة."); return
    plan = q("SELECT * FROM sub_plans WHERE id=? AND enabled=1", (pid,), "one")
    if not s or not plan:
        await swap(qry, elite_card("العضوية غير متاحة", "قد تكون الخطة أوقفتها الإدارة أو انتهت صلاحيتها.", [], [], "أكاديمية لمحة التعليمية • العضويات")); return
    included = q("SELECT COUNT(*) AS c FROM courses WHERE sub_tier>0 AND sub_tier<=? AND is_published=1 AND approval='approved'", (plan["tier"],), "one")["c"]
    current = active_sub(s["id"])
    facts = [elite_stat("السعر", "مجانية" if not plan["price"] else money(plan["price"]), "💎"),
             elite_stat("المدة", f"{plan['duration_days']} يوم", "⏱"),
             elite_stat("الفئة", plan["tier"], "⚡"),
             elite_stat("الدورات المشمولة", included, "📖"),
             elite_stat("حالة حسابك", "لديك عضوية نشطة" if current else "لا توجد عضوية نشطة", "👑")]
    card = elite_card(plan["name"], "تفاصيل العضوية ومزاياها", facts,
        [plan["description"] or "مزايا تعليمية للوصول إلى الدورات المشمولة.",
         "تُفعّل العضوية المجانية فوراً، أما العضويات المدفوعة فتُرسل للإدارة بعد رفع إثبات الدفع ومراجعته."],
        "أكاديمية لمحة التعليمية • تفاصيل العضوية", icon="👑")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("⭐ طلب هذه العضوية", style="primary", callback_data=f"subsplan:{pid}")],
                               [InlineKeyboardButton("↩️ جميع العضويات", style="primary", callback_data="subsback")]])
    await swap(qry, card, kb)


async def subsplan_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    plan = q("SELECT * FROM sub_plans WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not plan or not s:
        await qry.answer("الخطة غير متاحة", show_alert=True)
        return
    if not plan["enabled"]:
        await qry.answer("الخطة معطلة حالياً", show_alert=True)
        return
    if not plan["price"]:
        _activate_subscription(s["id"], plan)
        await swap(qry, f"✅ تم تفعيل «{plan['name']}» مجاناً لمدة {plan['duration_days']} يوم!\n"
                        "استمتع بالدورات المشمولة 🎉")
        return
    methods = _sorted_methods(q("SELECT * FROM payment_methods WHERE enabled=1 ORDER BY id", fetch="all"))
    if not methods:
        await qry.message.reply_text("لا توجد وسائل دفع مفعلة. تواصل مع الدعم.")
        return
    # V15.1.0 — بطاقة اشتراك ملكية: السعر عريض في الرأس + وسائل بشارات الفئات
    kb = [[InlineKeyboardButton(method_badge(m), style="success", callback_data=f"payms:{m['id']}:{plan['id']}")]
          for m in methods]
    desc = _elite_esc((plan["description"] or "")[:300])
    card = pay_lux_card(
        "الاشتراك الفاخر",
        _elite_esc(plan["name"]),
        [f"💰 سعر العضوية: <b>{_elite_esc(money(plan['price']))}</b> / {_elite_esc(str(plan['duration_days']))} يوم"],
        [desc] if desc else [],
        "أكاديمية لمحة التعليمية • العضويات", icon="⭐")
    await swap(qry, card, InlineKeyboardMarkup(kb))


def _activate_subscription(sid, plan):
    cur_sub = q("SELECT MAX(expires_at) AS expires_at FROM subscriptions WHERE student_id=? AND status='active' AND expires_at>?", (sid, now()), "one")
    base = cur_sub["expires_at"] if cur_sub and cur_sub["expires_at"] else now()
    try:
        start_dt = parse_ts(base) or datetime.now()
    except Exception:
        start_dt = datetime.now()
    expires = (start_dt + timedelta(days=plan["duration_days"])).strftime(TS_FMT)
    q("""INSERT INTO subscriptions(student_id,plan_id,tier,starts_at,expires_at,status)
        VALUES(?,?,?,?,?,'active')""", (sid, plan["id"], plan["tier"], now(), expires))
    sync_subscription_enrollments(sid, plan["tier"])
    return expires

# ------------------------- المكتبة والمسارات -------------------------
async def library_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """📖 المكتبة الرقمية — بطاقة ملكية دائماً: زر فعّال لا نص جاف (V14.4.0)."""
    if await guest_or_banned_reply(update):
        return
    rows = q("SELECT * FROM library_items ORDER BY id DESC LIMIT 30", fetch="all")
    if not rows:
        kb = [[InlineKeyboardButton("✨ تحديث المكتبة", style="primary", callback_data="librefresh")],
              [InlineKeyboardButton("☎️ التواصل مع الإدارة", style="primary", callback_data="noop")]]
        await lux_screen(update, elite_card(
            "المكتبة الرقمية", "خزنة المعرفة والمراجع التعليمية",
            [elite_stat("المواد المتاحة", 0, "📄")],
            ["✦ المكتبة تُزوَّد بالكتب والمراجع مباشرة من الإدارة.",
             "✦ أول مادة تُضيفها الإدارة تظهر لك هنا فوراً بقسم أنيق قابل للتحميل.",
             "✦ إن كنت بحاجة لمرجع محدد الآن فتواصل مع الإدارة وسنوفره لك بإذن الله."],
            "أكاديمية لمحة التعليمية • المكتبة", icon="📖"), kb=InlineKeyboardMarkup(kb))
        return
    kb = [[InlineKeyboardButton(f"{'📘' if (r['file_type'] or '') == 'text' else '📄'} {r['title'][:36]}",
                                callback_data=f"libi:{r['id']}")]
          for r in rows]
    kb.append([InlineKeyboardButton("✨ تحديث المكتبة", style="primary", callback_data="librefresh")])
    await lux_screen(update, elite_card(
        "المكتبة الرقمية", "خزنة المعرفة والمراجع التعليمية — محتوى حقيقي يُقرأ ويُحمَّل",
        [elite_stat("المواد المتاحة", len(rows), "📄"),
         elite_stat("كتب مصغرة تُقرأ هنا", sum(1 for r in rows if (r['file_type'] or '') == 'text'), "📘")],
        ["✦ اضغط أي مادة لقراءتها فوراً أو تحميلها مباشرة في محادثتك.",
         "✦ المواد تُضاف وتُحدَّث باستمرار من الإدارة."],
        "أكاديمية لمحة التعليمية • المكتبة", icon="📖"), kb=InlineKeyboardMarkup(kb))


async def librefresh_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تحديث عرض المكتبة من زر شفاف — استجابة فورية بلا نص جديد."""
    qry = update.callback_query
    await qry.answer("🔄 حُدِّثت المكتبة", show_alert=False)
    u = make_eff_update(qry)
    await library_view(u, context)


def make_eff_update(qry):
    """يحوّل CallbackQuery إلى Update فعّال قابل لتمريره لمعالجات القائمة."""
    class _U:
        effective_message = qry.message
        effective_chat = qry.message.chat
        effective_user = qry.from_user
        callback_query = qry
        message = None
        def get_bot(self):
            return qry.get_bot() if hasattr(qry, "get_bot") else None
    return _U()


async def libi_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """فتح مادة المكتبة (V14.6.0): مادة نصية حقيقية تُقرأ فوراً داخل تيليجرام،
    أو ملف يُرسل ببطاقة فاخرة — لا نصوص جافة ولا رموز برمجية أبداً."""
    qry = update.callback_query
    await qry.answer()
    item = q("SELECT * FROM library_items WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not item:
        await swap(qry, elite_card("المادة غير متاحة", "ربما حُذفت من الإدارة.",
                                   [], ["✦ اضغط «تحديث المكتبة» لعرض المواد الحالية."],
                                   "أكاديمية لمحة التعليمية • المكتبة", icon="📖"))
        return
    fid = (item["file_id"] or "").strip()
    ftype = (item["file_type"] or "text").strip()
    content = (item["content"] or "").strip()
    # V15.0.0 — رجوع أنيق من تفاصيل المادة إلى المكتبة (كانت شاشة بلا مخرج)
    kb_back = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 المكتبة الرقمية", style="primary", callback_data="libopen")]])
    cap = elite_card(
        item["title"], (item["description"] or "مادة تعليمية من مكتبة الأكاديمية"),
        [elite_stat("نوع المادة", "مرجع رقمي للتحميل" if fid else "كتاب مصغر يُقرأ هنا", "📌")],
        ["✦ اضغط الزر أدناه لعرض المحتوى كاملاً." if not fid else "✦ الملف يُرسل لك في الرسالة التالية مباشرة."],
        "أكاديمية لمحة التعليمية • المكتبة", icon="📖")
    # 1) مادة نصية حقيقية: بطاقة كاملة بالمحتوى — رسالة أنيقة واحدة (أو مقسومة أنيقاً عند الطول)
    if not fid and content:
        full = EliteHTML(str(cap) + "\n\n" + "<blockquote expandable>"
                         + ui.esc(content) + "</blockquote>")
        if len(full) <= TG_LIMIT:
            await swap(qry, full)
            return
        head = EliteHTML(str(cap))
        await swap(qry, head)
        body = EliteHTML("<blockquote expandable>" + ui.esc(content) + "</blockquote>")
        await send_long(context.bot, qry.message.chat_id, body)
        return
    # 2) مادة نصية بلا محتوى مخزن (قديمة): عرض أنيق بدل الفشل
    if not fid:
        await swap(qry, elite_card(
            item["title"], item["description"] or "مادة تعليمية",
            [elite_stat("الحالة", "محتوى قيد الإرفاق من الإدارة", "⏳")],
            ["✦ هذه المادة سيتوفر محتواها الكامل قريباً — تابع التحديثات."],
            "أكاديمية لمحة التعليمية • المكتبة", icon="📖"), kb_back)
        return
    # 3) مادة ملف: تُرسل ببطاقة فاخرة مهرباً نصوصها
    try:
        if ftype == "photo":
            await context.bot.send_photo(qry.message.chat_id, fid, caption=str(cap),
                                         parse_mode=ParseMode.HTML, reply_markup=kb_back)
        elif ftype == "video":
            await context.bot.send_video(qry.message.chat_id, fid, caption=str(cap),
                                         parse_mode=ParseMode.HTML, reply_markup=kb_back)
        elif ftype == "audio":
            await context.bot.send_audio(qry.message.chat_id, fid, caption=str(cap),
                                         parse_mode=ParseMode.HTML, reply_markup=kb_back)
        elif ftype == "voice":
            # V14.8.0: الرسائل الصوتية أصبحت مادة مكتبة مدعومة (كانت تُرفض في حلقة إعادة)
            await context.bot.send_audio(qry.message.chat_id, fid, caption=str(cap),
                                         parse_mode=ParseMode.HTML, reply_markup=kb_back)
        else:
            await context.bot.send_document(qry.message.chat_id, fid, caption=str(cap),
                                            parse_mode=ParseMode.HTML, reply_markup=kb_back)
    except Exception:
        await swap(qry, elite_card(
            item["title"], item["description"] or "مادة تعليمية",
            [elite_stat("الحالة", "تعذر إرسال الملف الآن", "⚠️")],
            ["✦ اضغط الزر مرة أخرى بعد لحظات — وإن تكرر فتواصل مع الإدارة."],
            "أكاديمية لمحة التعليمية • المكتبة", icon="📖"))


async def paths_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """🛤 المسارات التعليمية — بطاقة ملكية دائماً: زر فعّال لا نص جاف (V14.4.0)."""
    if is_admin(update.effective_user.id):
        await admin_paths(update, context)
        return
    if await guest_or_banned_reply(update):
        return
    rows = q("SELECT * FROM paths ORDER BY id DESC", fetch="all")
    if not rows:
        kb = [[InlineKeyboardButton("✨ تحديث المسارات", style="primary", callback_data="pthrefresh")],
              [InlineKeyboardButton("☎️ التواصل مع الإدارة", style="primary", callback_data="noop")]]
        await lux_screen(update, elite_card(
            "المسارات التعليمية", "خطط تعلم متسلسلة نحو هدف مهني واحد",
            [elite_stat("المسارات المتاحة", 0, "🛤")],
            ["✦ المسار = خطة مراحل مرتبة من الأساسيات نحو الاحتراف.",
             "✦ أول مسار تعتمده الإدارة يظهر لك هنا مباشرة بخطته الكاملة.",
             "✦ اتبع مساراً كاملاً وستصل إلى هدفه المهني بترتيب مدروس."],
            "أكاديمية لمحة التعليمية • المسارات", icon="🛤"), kb=InlineKeyboardMarkup(kb))
        return
    kb = [[InlineKeyboardButton(f"🛤 {r['title'][:36]}", style="primary", callback_data=f"pthv:{r['id']}")] for r in rows]
    kb.append([InlineKeyboardButton("✨ تحديث المسارات", style="primary", callback_data="pthrefresh")])
    n_courses = q("SELECT COUNT(*) AS c FROM path_courses", fetch="one")["c"]
    await lux_screen(update, elite_card(
        "المسارات التعليمية", "خطط مراحل حقيقية — من الأساسيات إلى الاحتراف",
        [elite_stat("المسارات المتاحة", len(rows), "🛤"),
         elite_stat("دورات مرتبطة بالمسارات", n_courses, "📚")],
        ["✦ اختر مساراً لعرض خطة مراحله الكاملة وتقدمك فيها حياً.",
         "✦ كل مرحلة تُظهر حالتها: مكتملة ✅، قيد دراستك 🟢، أو متاحة ⚪."],
        "أكاديمية لمحة التعليمية • المسارات", icon="🛤"), kb=InlineKeyboardMarkup(kb))


async def pthrefresh_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تحديث عرض المسارات من زر شفاف."""
    qry = update.callback_query
    await qry.answer("🔄 حُدِّثت المسارات", show_alert=False)
    u = make_eff_update(qry)
    await paths_view(u, context)


def _path_stage_plan(description):
    """استخراج خطة مراحل المسار من وصفه (أسطر «المرحلة N — …» أو «N — …»)."""
    stages = []
    for ln in (description or "").splitlines():
        ln = ln.strip()
        if re.match(r"^(المرحلة\s*\d+|\d+)\s*[—–-]", ln):
            stages.append(ln)
    return stages


async def pthv_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """بطاقة المسار الملكية (V14.6.0): خطة مراحل حقيقية مفصّلة + دورات مرتبطة
    بحالة حية لكل طالب (مكتملة ✅ / مسجَّل 🟢 / متاحة ⚪) + إرشاد واقعي."""
    qry = update.callback_query
    await qry.answer()
    p = q("SELECT * FROM paths WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not p:
        await swap(qry, elite_card("المسار غير متاح", "ربما حُذف المسار أو عُدّل من الإدارة.",
                                   [], [], "أكاديمية لمحة التعليمية • المسارات", icon="🛤"))
        return
    courses = q("""SELECT c.* FROM path_courses pc JOIN courses c ON c.id=pc.course_id
                WHERE pc.path_id=? ORDER BY pc.position""", (p["id"],), "all")
    s = get_student(qry.from_user.id)
    sid = s["id"] if s else None
    kb = []
    lines = []
    enrolled_n = done_n = free_n = 0
    for i, c in enumerate(courses, 1):
        price = "مجانية" if not c["price"] else money(c["price"])
        if not c["price"]:
            free_n += 1
        enrolled = bool(sid and is_enrolled(sid, c["id"]))
        done = False
        if enrolled and sid:
            try:
                total = int(q("SELECT COUNT(*) AS c FROM lessons WHERE course_id=? "
                              "AND COALESCE(is_published,1)=1", (c["id"],), "one")["c"] or 0)
                done_cnt = int(q("""SELECT COUNT(*) AS c FROM lesson_progress lp
                                 JOIN lessons l ON l.id=lp.lesson_id
                                 WHERE lp.student_id=? AND lp.course_id=?
                                 AND lp.completed_at IS NOT NULL
                                 AND COALESCE(l.is_published,1)=1""", (sid, c["id"]), "one")["c"] or 0)
                done = total > 0 and done_cnt >= total
            except Exception:
                done = False
        if done:
            done_n += 1
            mark = "✅"
        elif enrolled:
            enrolled_n += 1
            mark = "🟢"
        else:
            mark = "⚪"
        lines.append(f"{mark} المرحلة {i}: {ui.esc(c['title'])} — {price}")
        kb.append([InlineKeyboardButton(f"{mark} {c['title'][:32]}", callback_data=f"crs:{c['id']}")])
    stages = _path_stage_plan(p["description"])
    goal_line = ""
    desc_lines = [ln.strip() for ln in (p["description"] or "").splitlines() if ln.strip()]
    if desc_lines and desc_lines[0].startswith("الهدف"):
        goal_line = desc_lines[0]
    facts = [elite_stat("مراحل المسار", len(courses) if courses else len(stages), "📚"),
             elite_stat("تقدمك", f"{done_n} مكتملة · {enrolled_n} قيد الدراسة", "📈")]
    if goal_line:
        facts.append(elite_stat("الهدف", goal_line.replace("الهدف:", "").strip()[:60], "🎯"))
    if courses:
        body = lines + ["",
                        "✦ ✅ مكتملة · 🟢 قيد دراستك · ⚪ متاحة للتسجيل — اتبع المراحل بالترتيب من الأول إلى الأخير."]
    elif stages:
        body = stages + ["",
                         "✦ هذه خطة المسار الرسمية من الإدارة — الدورات المرتبطة تظهر هنا فور اعتمادها بالترتيب.",
                         "✦ ابدأ من المرحلة الأولى ولا تنتقل قبل إتقان ما قبلها."]
    else:
        body = ["خطة هذا المسار تُستكمل من الإدارة — تابع التحديثات."]
    kb.append([InlineKeyboardButton("🔙 كل المسارات", style="primary", callback_data="pthback")])
    await swap(qry, elite_card(
        p["title"], "مسار تعليمي متكامل نحو هدف مهني حقيقي",
        facts, body,
        "أكاديمية لمحة التعليمية • المسارات", icon="🛤"),
        InlineKeyboardMarkup(kb) if kb else None)


async def pthback_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    u = make_eff_update(qry)
    await paths_view(u, context)

# ------------------------- الحضور -------------------------
async def attend_entry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await guest_or_banned_reply(update):
        return
    if can_teach(update.effective_user.id):
        await ins_attend_open(update, context)
        return
    s=get_student(update.effective_user.id)
    rows=q("""SELECT c.id,c.title,COUNT(DISTINCT ss.id) AS sessions,
             COUNT(DISTINCT a.id) AS attended
             FROM enrollments e JOIN courses c ON c.id=e.course_id
             LEFT JOIN attendance_sessions ss ON ss.course_id=c.id
             LEFT JOIN attendance a ON a.session_id=ss.id AND a.student_id=e.student_id
             WHERE e.student_id=? AND e.status='active' GROUP BY c.id,c.title ORDER BY c.title""",(s["id"],),"all")
    facts=[]; recent=q("""SELECT a.date,c.title,ss.opened_at FROM attendance a
             JOIN attendance_sessions ss ON ss.id=a.session_id JOIN courses c ON c.id=a.course_id
             WHERE a.student_id=? ORDER BY a.id DESC LIMIT 5""",(s["id"],),"all")
    for r in rows:
        pct=round(r["attended"]*100/r["sessions"],1) if r["sessions"] else 0
        facts.append(elite_stat(r["title"],f"{r['attended']}/{r['sessions']} جلسة · {pct}%", "✓"))
    if not facts:
        facts=["لا توجد دورات نشطة مرتبطة بحسابك حالياً."]
    body=["✦ فائدة الحضور:",
          "• إثبات مشاركتك الفعلية في المحاضرات، وليس مجرد تسجيلك في الدورة.",
          "• متابعة نسبة التزامك لكل دورة.",
          f"• قد يؤهلك للحصول على شهادة حضور عند بلوغ الحد المحدد حالياً ({get_setting('attendance_cert_min','70')}%).",
          "• يحتفظ النظام بسجل الجلسات وتواريخ حضورك.", "", "✦ آخر حضور مسجل:"]
    body += [f"• {r['title']} — {r['date']}" for r in recent] or ["لا توجد سجلات حضور بعد."]
    card=elite_card("سجل الحضور والالتزام", "إثبات مشاركتك في المحاضرات", facts, body,
                    "أكاديمية لمحة التعليمية  •  سجل الحضور")
    context.user_data["ps:att_code"]={"stage":1}
    await lux_screen(update, card+"\n\n🔐 أرسل الآن كود الحضور الذي شاركه المدرب لتسجيل حضور جلسة جديدة.")

async def ps_att_code(update, context, payload):
    code = re.sub(r"\D", "", update.message.text or "")
    context.user_data.pop("ps:att_code", None)
    s = get_student(update.effective_user.id)
    if not code:
        await update.message.reply_text("الكود غير صحيح. اضغط «🗓 سجل الحضور» وحاول مجدداً.")
        return
    sess = q("SELECT * FROM attendance_sessions WHERE code=? AND active=1 AND expires_at>? ORDER BY id DESC LIMIT 1",
             (code, now()), "one")
    if not sess:
        await update.message.reply_text("⌛ لا يوجد جلسة حضور نشطة بهذا الكود (صلاحيتها 45 دقيقة).")
        return
    if not is_enrolled(s["id"], sess["course_id"]):
        course = course_by_id(sess["course_id"])
        await update.message.reply_text(f"⛔ الحضور لدورة «{course['title'] if course else '؟'}» يتطلب الالتحاق بها أولاً.")
        return
    try:
        q("INSERT INTO attendance(session_id,student_id,course_id,date) VALUES(?,?,?,?)",
          (sess["id"], s["id"], sess["course_id"], today()))
        await update.message.reply_text("✅ سُجّل حضورك بنجاح. حظاً موفقاً في المحاضرة!")
    except sqlite3.IntegrityError:
        await update.message.reply_text("ℹ️ حضورك مسجل مسبقاً في هذه الجلسة.")

# ------------------------- الحساب والدعم -------------------------
async def account_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await guest_or_banned_reply(update):
        return
    s = get_student(update.effective_user.id)
    n_enr = q("SELECT COUNT(*) AS c FROM enrollments WHERE student_id=? AND status='active'", (s["id"],), "one")["c"]
    n_cert = q("SELECT COUNT(*) AS c FROM certificates WHERE telegram_id=?", (s["telegram_id"],), "one")["c"]
    sub = active_sub(s["id"])
    kb = [[InlineKeyboardButton("⭐ المفضلة", style="primary", callback_data="acctfav"),
           InlineKeyboardButton("🎁 رابط الإحالة", style="primary", callback_data="acctref")],
          [InlineKeyboardButton("🌐 English" if (s["lang"] or "ar") == "ar" else "🌐 العربية", style="primary",
                                callback_data="langsw")]]
    if (s["role"] or "student") == "student":
        kb.append([InlineKeyboardButton("🎓 قدّم طلب ليصبح مدرباً", style="primary", callback_data="applyins")])
    await lux_screen(
        update,
        "👤 حسابك في أكاديمية لمحة\n\n"
        f"الاسم: {s['full_name']}\nالهاتف: {s['phone'] or 'غير مسجل'}\n"
        f"الدولة: {s['country'] or 'غير مسجلة'}\nتاريخ التسجيل: {s['created_at']}\n"
        f"اللغة: {'العربية' if (s['lang'] or 'ar') == 'ar' else 'English'}\n\n"
        f"🎓 دوراتي: {n_enr}\n🏅 شهاداتي: {n_cert}\n"
        + (f"⭐ اشتراكي: نشط حتى {sub['expires_at']}" if sub else "⭐ الاشتراك: لا يوجد"),
        kb=InlineKeyboardMarkup(kb))


async def acctfav_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    s = get_student(qry.from_user.id)
    rows = q("""SELECT f.lesson_id, l.title, l.course_id FROM favorites f
             JOIN lessons l ON l.id=f.lesson_id WHERE f.student_id=? ORDER BY f.id DESC LIMIT 20""",
             (s["id"],), "all")
    if not rows:
        await qry.message.reply_text("لا توجد دروس محفوظة. اضغط ⭐ داخل أي درس لحفظه هنا.")
        return
    kb = []
    for r in rows:
        ordered = lessons_ordered(r["course_id"])
        idx = next((i for i, l in enumerate(ordered) if l["id"] == r["lesson_id"]), None)
        if idx is not None:
            kb.append([InlineKeyboardButton(f"⭐ {r['title'][:34]}", callback_data=f"les:{r['course_id']}:{idx}")])
    await qry.message.reply_text("⭐ دروسك المحفوظة:", reply_markup=InlineKeyboardMarkup(kb) if kb else None)


async def acctref_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    s = get_student(qry.from_user.id)
    bu = bot_username(context)
    code = ensure_ref_code(s)
    link = f"https://t.me/{bu}?start=ref_{code}" if bu else "سيظهر الرابط بعد تشغيل البوت"
    await qry.message.reply_text(f"🎁 رابط الإحالة الخاص بك:\n{link}\n\n🔑 كودك: {code}", protect_content=False)


async def langsw_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    s = get_student(qry.from_user.id)
    new_lang = "en" if (s["lang"] or "ar") == "ar" else "ar"
    q("UPDATE students SET lang=? WHERE id=?", (new_lang, s["id"]))
    msg = "🌐 تم التبديل إلى العربية." if new_lang == "ar" else "🌐 Switched to English."
    await qry.message.reply_text(msg, reply_markup=_menu_keyboard_for(qry.from_user.id, get_student(qry.from_user.id)))


async def applyins_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    # V15.0.0 — حارس الدور: زر قديم لمدرب نشط أو مشرف أو محظور كان يحوّل دوره
    # إلى pending_instructor ويسقط لوحته — الآن يُرفض بأدب وتُنفض الحالات العالقة.
    s = get_student(qry.from_user.id)
    role = (s["role"] or "student") if s else "guest"
    if role in ("instructor", "supervisor", "admin") or is_admin(qry.from_user.id):
        await qry.answer("أنت على دور وظيفي بالفعل — لا حاجة لطلب التدريب.", show_alert=True)
        return
    if is_banned(qry.from_user.id):
        await qry.answer("⛔ حسابك موقوف — تواصل مع الدعم الفني.", show_alert=True)
        return
    clear_pseudo(context)
    context.user_data["ps:instr_apply"] = {"stage": 1}
    await qry.message.reply_text("🎓 طلب تدريب: اكتب تخصصك (مثال: تطوير الويب، محاسبة، لغات):")


async def ps_instr_apply(update, context, payload):
    text = (update.message.text or "").strip()
    s = get_student(update.effective_user.id)
    if payload["stage"] == 1:
        if len(text) < 2:
            await update.message.reply_text("اكتب تخصصاً صحيحاً:")
            return
        context.user_data["ps:instr_apply"] = {"stage": 2, "specialty": text}
        await update.message.reply_text("ممتاز. الآن اكتب نبذة عن خبرتك (سطرين على الأقل):")
        return
    if len(text) < 10:
        await update.message.reply_text("اكتب نبذة أوضح عن خبرتك (سطرين على الأقل):")
        return
    context.user_data.pop("ps:instr_apply", None)
    q("UPDATE students SET role='pending_instructor', specialty=?, bio=? WHERE id=?",
      (payload["specialty"], text[:1500], s["id"]))
    await update.message.reply_text(
        "✅ أُرسل طلبك للإدارة وستصلك الموافقة قريباً بإذن الله.\nيمكنك متابعة التعلم كطالب في الوقت الحالي.")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ قبول", style="success", callback_data=f"insap:{s['id']}:ok"),
                                InlineKeyboardButton("❌ رفض", style="danger", callback_data=f"insap:{s['id']}:no")]])
    await notify_admins(context.bot,
                  f"🎓 طلب مدرب جديد\n👤 {s['full_name']} (🆔 {s['telegram_id']})\n"
                  f"🏷 التخصص: {payload['specialty']}\n📝 {text[:300]}", kb)


async def support_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await guest_or_banned_reply(update):
        return
    s = get_student(update.effective_user.id)
    rows = q("SELECT * FROM tickets WHERE student_id=? ORDER BY id DESC LIMIT 10", (s["id"],), "all")
    kb = [[InlineKeyboardButton("✦ إنشاء تذكرة دعم جديدة", style="primary", callback_data="tktnew")]]
    for t in rows:
        icon = "🟢" if t["status"] == "open" else "⚪"
        kb.append([InlineKeyboardButton(f"{icon} التذكرة #{t['id']} · {t['subject'][:24]}", callback_data=f"tkv:{t['id']}")])
    support = get_setting("support_handle", str(ADMIN_ID))
    extra = f"\n\nللتواصل المباشر: @{support}" if support and not support.isdigit() else ""
    card = elite_card("مركز لمحة للدعم", "نحن هنا لمساعدتك في رحلتك التعليمية",
        [elite_stat("الخدمة", "دعم فني ومتابعة", "✦"),
         elite_stat("تذاكرك السابقة", len(rows), "🎫"),
         elite_stat("المتابعة", "محادثة محفوظة مع الفريق", "◷")],
        ["اختر نوع المساعدة من البطاقات، ثم اكتب تفاصيل المشكلة فقط.",
         "يمكنك متابعة حالة كل تذكرة والرد عليها من هذا المركز." + extra],
        "أكاديمية لمحة التعليمية • رعاية الطلاب")
    await lux_screen(update, card, kb=InlineKeyboardMarkup(kb))


TICKET_CATEGORIES = [
    ("🔐 تسجيل الدخول والحساب", "مشكلة في تسجيل الدخول"),
    ("📚 الدورات والدروس", "مشكلة في الدورات والدروس"),
    ("🎓 الشهادات", "مشكلة في الشهادات"),
    ("💳 المحفظة والمدفوعات", "مشكلة في المحفظة والمدفوعات"),
    ("⚙️ مشكلة تقنية", "مشكلة تقنية"),
    ("💬 استفسار عام", "استفسار عام"),
]


async def tktnew_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    rows = []
    for i in range(0, len(TICKET_CATEGORIES), 2):
        rows.append([InlineKeyboardButton(TICKET_CATEGORIES[j][0], callback_data=f"tktcat:{j}")
                     for j in range(i, min(i + 2, len(TICKET_CATEGORIES)))])
    rows.append([InlineKeyboardButton("✖️ إلغاء", style="danger", callback_data="tktcancel")])
    card = elite_card("ما نوع المساعدة التي تحتاجها؟", "اختر القسم المناسب لطلبك",
        [elite_stat("الخطوة", "01 / 03", "◆")],
        ["سنوجّه طلبك إلى الفريق المختص مباشرة.", "لا حاجة لكتابة عنوان منفصل؛ اختر النوع ثم اشرح المشكلة باختصار."],
        "أكاديمية لمحة التعليمية • الدعم الفني")
    await swap(qry, card, InlineKeyboardMarkup(rows))


async def tktcat_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try:
        idx = int(qry.data.split(":", 1)[1])
        label = TICKET_CATEGORIES[idx][1]
    except (ValueError, IndexError):
        await qry.message.reply_text("تعذر تحديد نوع المشكلة. ابدأ تذكرة جديدة.")
        return
    if not get_student(qry.from_user.id):
        await qry.answer("سجّل الدخول أولاً", show_alert=True)
        return
    context.user_data["ps:tkt_new"] = {"stage": 1, "category": label}
    card = elite_card("تفاصيل طلبك", label,
        [elite_stat("الخطوة", "02 / 03", "◆"), elite_stat("القسم", label, "✦")],
        ["اكتب وصفاً مختصراً لما حدث، وسيتولى فريق لمحة متابعة الطلب.",
         "يمكنك إرسال صورة أو ملف بعد فتح التذكرة."],
        "أكاديمية لمحة التعليمية • تفاصيل التذكرة")
    await swap(qry, card, InlineKeyboardMarkup([[InlineKeyboardButton("✖️ إلغاء", style="danger", callback_data="tktcancel")]]))


async def tktcancel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer("تم إلغاء العملية")
    context.user_data.pop("ps:tkt_new", None)
    context.user_data.pop("tkt_draft", None)
    await swap(qry, elite_card("تم الإلغاء", "لم يتم إرسال أي تذكرة.", [], [], "أكاديمية لمحة التعليمية • الدعم الفني"),
               InlineKeyboardMarkup([[InlineKeyboardButton("☎️ العودة للدعم", style="primary", callback_data="noop")]]))


async def ps_tkt_new(update, context, payload):
    text = (update.message.text or "").strip()
    if payload.get("stage") != 1 or len(text) < 5:
        await update.message.reply_text("اكتب تفاصيل أوضح (5 أحرف على الأقل)، أو اضغط إلغاء من البطاقة.")
        return
    category = payload.get("category", "استفسار عام")
    context.user_data["ps:tkt_new"] = {"stage": 2, "category": category, "details": text[:2500]}
    card = elite_card("مراجعة طلب الدعم", "تأكد من التفاصيل قبل الإرسال",
        [elite_stat("نوع الطلب", category, "✦"), elite_stat("الحالة", "جاهز للإرسال", "◷")],
        ["تفاصيل الطلب:", text[:1800], "سيتم إنشاء رقم تذكرة وإشعار فريق الدعم فور التأكيد."],
        "أكاديمية لمحة التعليمية • مراجعة التذكرة")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ إرسال المذكرة", style="success", callback_data="tktcreate"),
                                InlineKeyboardButton("✖️ إلغاء", style="danger", callback_data="tktcancel")]])
    await elite_reply(update.message, card, reply_markup=kb)


async def tktcreate_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    draft = context.user_data.get("ps:tkt_new") or {}
    if draft.get("stage") != 2:
        await qry.answer("انتهت صلاحية النموذج؛ ابدأ تذكرة جديدة", show_alert=True)
        return
    student = get_student(qry.from_user.id)
    if not student:
        await qry.answer("تعذر التحقق من حسابك", show_alert=True)
        return
    category = draft.get("category", "استفسار عام")
    details = draft.get("details", "")
    subject = category[:120]
    tid = q("""INSERT INTO tickets(student_id,telegram_id,subject,status,created_at,updated_at,category)
        VALUES(?,?,?,'open',?,?,?)""",
        (student["id"], student["telegram_id"], subject, now(), now(), category))
    q("""INSERT INTO ticket_msgs(ticket_id,sender_telegram_id,sender_role,text,created_at)
        VALUES(?,?,?,?,?)""", (tid, student["telegram_id"], "student", details[:3000], now()))
    context.user_data.pop("ps:tkt_new", None)
    context.user_data["ps:tkt_file"] = {"tid": tid, "pending": None}
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("📥 فتح التذكرة", style="primary", callback_data=f"tkv:{tid}")]])
    card = elite_card("تم استلام طلبك بنجاح", f"رقم التذكرة #{tid}",
        [elite_stat("نوع المشكلة", category, "✦"), elite_stat("الحالة", "قيد المتابعة", "◷"),
         elite_stat("تاريخ الإرسال", now(), "▦")],
        ["وصلت مذكرتك إلى فريق أكاديمية لمحة.", "سيظهر رد الفريق داخل سجل التذكرة."],
        "أكاديمية لمحة التعليمية • استلمنا تذكرتك")
    await swap(qry, card, kb)
    staff_kb = InlineKeyboardMarkup([[InlineKeyboardButton("📥 فتح التذكرة", style="primary", callback_data=f"tkta:{tid}")]])
    await notify_staff(context.bot, f"🎫 تذكرة دعم جديدة #{tid}\nالطالب: {student['full_name']}\nالنوع: {category}\n\n{details[:1000]}", staff_kb, key="tickets")


async def tkv_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    t = q("SELECT * FROM tickets WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not t or t["telegram_id"] != qry.from_user.id:
        await qry.answer("غير متاح", show_alert=True)
        return
    msgs = q("SELECT * FROM ticket_msgs WHERE ticket_id=? ORDER BY id", (t["id"],), "all")
    lines = [f"🎫 تذكرة #{t['id']}: {t['subject']} ({'مفتوحة' if t['status']=='open' else 'مغلقة'})"
             f" — {t['category'] or 'عام'}", ""]
    for m in msgs[-8:]:
        who = "🧑‍💻 الإدارة" if m["sender_role"] != "student" else "👤 أنت"
        lines.append(f"{who} ({m['created_at']}):\n{m['text']}\n")
    kb = []
    if t["status"] == "open":
        kb.append([InlineKeyboardButton("✍️ رد", style="primary", callback_data=f"tkreply:{t['id']}"),
                   InlineKeyboardButton("✅ إغلاق التذكرة", style="success", callback_data=f"tkclose:{t['id']}")])
    else:
        kb.append([InlineKeyboardButton("🔄 إعادة فتح التذكرة", style="primary", callback_data=f"tkreopen:{t['id']}")])
    await qry.message.reply_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(kb) if kb else None)


async def tkreopen_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إعادة فتح تذكرة مغلقة من الطالب (تُحتسب عدد مرات الإعادة)."""
    qry = update.callback_query
    await qry.answer()
    tid = int(qry.data.split(":")[1])
    t = q("SELECT * FROM tickets WHERE id=?", (tid,), "one")
    if not t or t["telegram_id"] != qry.from_user.id:
        return
    if t["status"] == "open":
        await qry.answer("التذكرة مفتوحة أصلاً", show_alert=True)
        return
    q("""UPDATE tickets SET status='open', closed_at='', reopen_count=reopen_count+1,
         updated_at=? WHERE id=?""", (now(), tid))
    await qry.message.reply_text(f"🔄 أُعيد فتح التذكرة #{tid} وسيرد عليك الفريق.")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("📥 فتح المحادثة", style="primary", callback_data=f"tkta:{tid}")]])
    await notify_staff(context.bot, f"🔄 أُعيد فتح التذكرة #{tid} من الطالب.", kb, key="tickets")


async def tkreply_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    tid = int(qry.data.split(":")[1])
    # V15.0.0 — ملكية: صاحب التذكرة فقط (الإدارة ترد من مسارها الخاص)
    t = q("SELECT telegram_id FROM tickets WHERE id=?", (tid,), "one")
    if not t or int(t["telegram_id"]) != int(qry.from_user.id):
        await qry.answer("هذه التذكرة ليست لك", show_alert=True)
        return
    context.user_data["ps:tkt_reply"] = {"tid": tid, "role": "student"}
    await qry.message.reply_text("✍️ اكتب ردك في رسالة واحدة (أو «إلغاء»):")


async def tkclose_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    tid = int(qry.data.split(":")[1])
    t = q("SELECT * FROM tickets WHERE id=?", (tid,), "one")
    if not t or t["telegram_id"] != qry.from_user.id:
        return
    q("UPDATE tickets SET status='closed', closed_at=?, updated_at=? WHERE id=?", (now(), now(), tid))
    await qry.message.reply_text(f"✅ أُغلقت التذكرة #{tid}. شكراً لتواصلك.")


async def ps_tkt_reply(update, context, payload):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:tkt_reply", None)
    if isinstance(payload, dict):
        tid = payload["tid"]
        sender_role = payload.get("role", "admin")
    else:
        tid, sender_role = payload, "student"
    t = q("SELECT * FROM tickets WHERE id=?", (tid,), "one")
    if not t:
        await update.message.reply_text("التذكرة غير موجودة.")
        return
    if sender_role == "student" and int(t["telegram_id"]) != int(update.effective_user.id):
        await update.message.reply_text("⛔ لا تملك صلاحية الرد على هذه التذكرة.")
        return
    q("""INSERT INTO ticket_msgs(ticket_id,sender_telegram_id,sender_role,text,created_at)
        VALUES(?,?,?,?,?)""", (tid, update.effective_user.id, sender_role, text[:3000], now()))
    if sender_role != "student":
        q("""UPDATE tickets SET updated_at=? , first_reply_at=CASE WHEN COALESCE(first_reply_at,'')=''
             THEN ? ELSE first_reply_at END, assignee_id=CASE WHEN COALESCE(assignee_id,0)=0
             THEN ? ELSE assignee_id END WHERE id=?""",
          (now(), now(), get_student(update.effective_user.id)["id"] if get_student(update.effective_user.id) else 0, tid))
    else:
        q("UPDATE tickets SET updated_at=? WHERE id=?", (now(), tid))
    if sender_role == "student":
        q("UPDATE tickets SET status='open' WHERE id=?", (tid,))
        await update.message.reply_text(f"✅ أُرسل ردك على التذكرة #{tid}.")
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("📥 فتح المحادثة", style="primary", callback_data=f"tkta:{tid}")]])
        await notify_admins(context.bot, f"💬 رد جديد على التذكرة #{tid} من {update.effective_user.first_name}", kb)
    else:
        await update.message.reply_text(f"✅ أُرسل رد الإدارة على التذكرة #{tid}.")
        await notify(context.bot, t["telegram_id"],
               f"💬 رد جديد على تذكرتك #{tid} من فريق الدعم. افتحها من ☎️ الدعم الفني المباشر.")

# ------------------------- الاختبارات (الطالب) -------------------------
async def student_exams(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await guest_or_banned_reply(update):
        return
    s = get_student(update.effective_user.id)
    rows = q("""SELECT e.*, c.title AS ctitle FROM exams e
             JOIN courses c ON c.id=e.course_id
             JOIN enrollments en ON en.course_id=e.course_id AND en.student_id=? AND en.status='active'
             ORDER BY e.id DESC""", (s["id"],), "all")
    if not rows:
        # V15.0.0 — حالة فارغة ملكية موجِّهة بدل سطرين جافين
        await lux_screen(update, elite_card(
            "قاعة الاختبارات", "ساحة تحدي معرفتك وارتقاء مستواك",
            [elite_stat("الاختبارات المتاحة", 0, "🧠")],
            ["✦ الاختبارات تظهر هنا تلقائياً لدوراتك المسجلة.",
             "✦ الخطوة الأولى: افتح «✨ استكشف الدورات» والتحق بدورة تهمك،",
             "✦ وسيجدك اختبارها هنا جاهزاً لبطولتك."],
            "أكاديمية لمحة التعليمية • قاعة الاختبارات", icon="🧠"))
        return
    kb = [[InlineKeyboardButton(f"📝 {r['title'][:26]} ({r['ctitle'][:16]})", callback_data=f"exi:{r['id']}")]
          for r in rows]
    await lux_screen(
        update,
        elite_card("مركز الاختبارات", "تقييم معرفتك ومتابعة تقدمك الأكاديمي",
                   [elite_stat("الاختبارات المتاحة", len(rows), "📋"),
                    elite_stat("الدورات المرتبطة", len({int(r['course_id']) for r in rows}), "📚")],
                   ["✦ اختر الاختبار المناسب من القائمة التالية للبدء.",
                    "✦ ستظهر تفاصيل المدة ودرجة الاجتياز والمحاولات قبل بدء كل اختبار."],
                   "كل إنجاز يبدأ بخطوة — أكاديمية لمحة التعليمية", icon="🧠"),
        kb=InlineKeyboardMarkup(kb))


async def exi_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    exam = q("SELECT e.*, c.title AS ctitle FROM exams e JOIN courses c ON c.id=e.course_id WHERE e.id=?",
             (int(qry.data.split(":")[1]),), "one")
    if not exam or not s or not is_enrolled(s["id"], exam["course_id"]):
        await qry.answer("غير متاح", show_alert=True)
        return
    nq = q("SELECT COUNT(*) AS c FROM exam_questions WHERE exam_id=?", (exam["id"],), "one")["c"]
    used = q("""SELECT COUNT(*) AS c FROM exam_attempts WHERE exam_id=? AND student_id=?
             AND finished_at IS NOT NULL""", (exam["id"], s["id"]), "one")["c"]
    best = q("""SELECT MAX(score) AS sc FROM exam_attempts WHERE exam_id=? AND student_id=?
             AND finished_at IS NOT NULL""", (exam["id"], s["id"]), "one")["sc"]
    open_att = q("""SELECT 1 FROM exam_attempts WHERE exam_id=? AND student_id=?
                 AND finished_at IS NULL LIMIT 1""", (exam["id"], s["id"]), "one")
    credit = retake_credit(s["id"], exam["id"])
    pending = retake_pending(s["id"], exam["id"])
    fee = exam_retake_fee_amt()
    att_txt = f"{used}" if not exam["max_attempts"] else f"{used}/{exam['max_attempts']}"
    # بوابة الإعادة (V14.2.0): المحاولة الأولى حرة، وأي إعادة تتطلب موافقة الإدارة أو الرسوم
    if open_att:
        status_note = "↩️ لديك محاولة جارية لم تكتمل بعد — استأنفها من حيث توقفت بإجاباتك المحفوظة."
        kb = [[InlineKeyboardButton("▶️ استئناف المحاولة الجارية", style="success", callback_data=f"exs:{exam['id']}")]]
    elif used == 0 and not nq:
        status_note = "لم تُضف أسئلة إلى هذا الاختبار بعد."
        kb = []
    elif used == 0:
        status_note = "جاهز؟ ابدأ الاختبار وحقق أفضل نتيجة — أول محاولة لك مفتوحة."
        kb = [[InlineKeyboardButton("🚀 بدء الاختبار", style="success", callback_data=f"exs:{exam['id']}")]]
    elif used < (int(exam["max_attempts"] or 0) or 1):
        # V14.8.0 — الحد الحقيقي للمحاولات يُفرض كما ضبطته الإدارة:
        # «3 محاولات» تعني ثلاث محاولات حرة فعلية لا واحدة.
        limit_now = int(exam["max_attempts"] or 0) or 1
        remain = limit_now - used
        status_note = (f"⭐ لديك {remain} من {limit_now} محاولات مجانية متبقية ({used}/{limit_now}) "
                       "— أطلقها لتحقيق أفضل نتيجة.")
        kb = [[InlineKeyboardButton("🚀 محاولة جديدة", style="success", callback_data=f"exs:{exam['id']}")]]
    elif credit:
        status_note = "✅ وافقت الإدارة على إعادة اختبارك — اعتماد جاهز يُستهلك مرة واحدة عند البدء."
        kb = [[InlineKeyboardButton("🚀 ابدأ إعادة الاختبار (معتمدة)", style="success", callback_data=f"exs:{exam['id']}")]]
    elif pending:
        status_note = "⏳ طلب الإعادة قيد مراجعة الإدارة — سيصلك القرار هنا فور الاعتماد."
        kb = [[InlineKeyboardButton("⏳ طلبك قيد المراجعة", style="primary", callback_data="noop")]]
    else:
        ref_on = retake_referral_enabled()
        target = retake_referral_target()
        ref_req = retake_referral_req(s["id"], exam["id"])
        if ref_req:
            joined = referral_joined_count(s["id"])
            if joined >= target:
                status_note = f"🎉 مهمة السفير اكتملت ({joined}/{target}) — إعادة اختبارك مفتوحة الآن."
                kb = [[InlineKeyboardButton("🚀 ابدأ إعادة الاختبار", style="success", callback_data=f"exrefopen:{ref_req['id']}")]]
            else:
                status_note = f"🤝 مهمة السفير جارية: {joined}/{target} دعوة — أكملها لفتح الإعادة."
                kb = [[InlineKeyboardButton("🤝 متابعة مهمة السفير", style="success", callback_data=f"exref:{exam['id']}")]]
        elif ref_on:
            status_note = (f"🔐 إعادة الاختبار عبر أحد المسارات: موافقة الإدارة، أو مهمة السفير "
                           f"(دعوة {target} صديقاً)، أو دفع الرسوم.")
            kb = [[InlineKeyboardButton("📨 طلب موافقة الإدارة", style="primary", callback_data=f"exrq:{exam['id']}")],
                  [InlineKeyboardButton(f"🤝 مهمة السفير — دعوة {target} صديقاً", style="primary",
                                        callback_data=f"exref:{exam['id']}")]]
            if fee > 0:
                kb.append([InlineKeyboardButton(
                    f"💎 إعادة فورية — رسوم {fmt_amt(fee)} {pricing_currency()}", style="success",
                    callback_data=f"expay:{exam['id']}")])
        else:
            status_note = "🔐 الإعادة تتطلب موافقة الإدارة أو دفع الرسوم — لا إعادة مباشرة بعد محاولة سابقة."
            kb = [[InlineKeyboardButton("📨 طلب إعادة الاختبار", style="primary", callback_data=f"exrq:{exam['id']}")]]
            if fee > 0:
                kb.append([InlineKeyboardButton(
                    f"💎 إعادة فورية — رسوم {fmt_amt(fee)} {pricing_currency()}", style="success",
                    callback_data=f"expay:{exam['id']}")])
    kb.append([InlineKeyboardButton("🏆 الترتيب", style="primary", callback_data=f"exl:{exam['id']}")])
    kb.append([InlineKeyboardButton("🔙 رجوع", style="primary", callback_data="exback")])
    await swap(qry, elite_card(
        exam["title"], f"برنامج تقييم · {exam['ctitle']}",
        [elite_stat("عدد الأسئلة", nq, "📋"),
         elite_stat("المدة", f"{exam['duration_minutes']} دقيقة" if exam["duration_minutes"] else "دون حد زمني", "⏱"),
         elite_stat("درجة الاجتياز", f"{exam['pass_score']}%", "🎯"),
         elite_stat("المحاولات المكتملة", att_txt + (" · الحد " + str(exam["max_attempts"]) if exam["max_attempts"] else ""), "🔁")],
        ([f"🏅 أفضل نتيجة لك: {fmt_amt(best)}%"] if best is not None else []) +
        ([status_note] if status_note else ["جاهز؟ ابدأ الاختبار وحقق أفضل نتيجة."]),
        "اختبر معرفتك وارتقِ بمستواك — أكاديمية لمحة التعليمية", icon="🧠"), InlineKeyboardMarkup(kb))


def _attempt_order(att):
    """ترتيب عرض الأسئلة لهذه المحاولة (يدعم الترتيب العشوائي المحفوظ ضد فقدان الجلسة)."""
    try:
        order = json.loads(att["order_json"] or "")
        if isinstance(order, list) and order:
            return order
    except Exception:
        pass
    return None


async def exs_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    exam = q("SELECT * FROM exams WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not exam or not s or not is_enrolled(s["id"], exam["course_id"]):
        await qry.answer("غير متاح", show_alert=True)
        return
    if not q("SELECT COUNT(*) AS c FROM exam_questions WHERE exam_id=?", (exam["id"],), "one")["c"]:
        await qry.answer("لا توجد أسئلة في هذا الاختبار بعد", show_alert=True)
        return
    # استئناف المحاولة الجارية غير المكتملة أولاً (فقدان الجلسة لا يفقد الإجابات)
    open_att = q("""SELECT * FROM exam_attempts WHERE exam_id=? AND student_id=?
                 AND finished_at IS NULL ORDER BY id DESC LIMIT 1""", (exam["id"], s["id"]), "one")
    if open_att:
        try:
            answers = json.loads(open_att["answers"] or "{}")
        except Exception:
            answers = {}
        idx = len(answers)
        context.user_data[f"exam{exam['id']}"] = {"att": open_att["id"], "idx": idx, "answers": answers}
        await qry.message.reply_text("↩️ استأنفنا محاولتك الجارية من حيث توقفت — بالتوفيق!")
        await _send_exam_question(context.bot, qry.message.chat_id, exam, idx, open_att["id"])
        return
    used = q("""SELECT COUNT(*) AS c FROM exam_attempts WHERE exam_id=? AND student_id=?
             AND finished_at IS NOT NULL""", (exam["id"], s["id"]), "one")["c"]
    # بوابة الإعادة (V14.4.0): المحاولات الحرة حتى الحد المضبوط (V14.8.0 يفرض
    # الحد الحقيقي — كان الحد مجزياً لا يُنفذ)، وما بعده عبر مسار يختاره الطالب
    att_limit = int(exam["max_attempts"] or 0) or 1
    if used >= att_limit and not retake_credit(s["id"], exam["id"]):
        fee = exam_retake_fee_amt()
        ref_on = retake_referral_enabled()
        target = retake_referral_target()
        ref_req = retake_referral_req(s["id"], exam["id"])
        gate_body = ["✦ لا يمكن إعادة الاختبار مباشرة بعد محاولة سابقة — حسب سياسة الأكاديمية.",
                     "✦ اختر مسار الإعادة المناسب لك من الأزرار أدناه."]
        kb = []
        if ref_req:
            joined = referral_joined_count(s["id"])
            if joined >= target:
                kb.append([InlineKeyboardButton("🚀 افتح الإعادة — مهمتك اكتملت", style="primary",
                                                callback_data=f"exrefopen:{ref_req['id']}")])
            else:
                gate_body.append(f"✦ مهمة السفير جارية: {joined}/{target} دعوة — أكملها لفتح الإعادة.")
                kb.append([InlineKeyboardButton("🤝 متابعة مهمة السفير", style="success", callback_data=f"exref:{exam['id']}")])
        else:
            if ref_on:
                gate_body.append(f"✦ مهمة السفير: ادعُ {target} أصدقاء للانضمام عبر رابطك ويُفتح الإعادة فوراً.")
                kb.append([InlineKeyboardButton(f"🤝 مهمة السفير — دعوة {target} صديقاً", style="primary",
                                                callback_data=f"exref:{exam['id']}")])
        gate_body.append("✦ أو أرسل طلب إعادة وستصلك موافقة الإدارة هنا فور الاعتماد.")
        kb.append([InlineKeyboardButton("📨 طلب موافقة الإدارة", style="primary", callback_data=f"exrq:{exam['id']}")])
        if fee > 0:
            gate_body.append(f"✦ أو ابدأ الإعادة فوراً بدفع رسوم {fmt_amt(fee)} {pricing_currency()} من محفظتك.")
            kb.append([InlineKeyboardButton(
                f"💎 إعادة فورية — رسوم {fmt_amt(fee)} {pricing_currency()}", style="success",
                callback_data=f"expay:{exam['id']}")])
        kb.append([InlineKeyboardButton("🏆 الترتيب", style="primary", callback_data=f"exl:{exam['id']}")])
        kb.append([InlineKeyboardButton("🔙 رجوع", style="primary", callback_data="exback")])
        await qry.message.reply_text(elite_card(
            "بوابة إعادة الاختبار الملكية",
            "اختر مسار الإعادة: مهمة السفير، موافقة الإدارة، أو الرسوم",
            [elite_stat("محاولاتك المكتملة", used, "🔁"),
             elite_stat("درجة النجاح", f"{exam['pass_score']}%", "🎯")],
            gate_body, "أكاديمية لمحة التعليمية • قاعة الاختبارات", icon="🔐"),
            parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb))
        return
    credit = retake_credit(s["id"], exam["id"]) if used >= att_limit else None
    # V15.0.0 — البدء الذري: فحص المحاولة المفتوحة + استهلاك الاعتماد + إدراج المحاولة
    # داخل معاملة واحدة (كانوا ثلاث خطوات متفرقة): الضغطة المزدوجة/الجهازان لا يعودان
    # يفتحان محاولتين ولا يستهلكان اعتماد الإعادة مرتين.
    att_id = None
    resumed = None
    try:
        with tx() as con:
            re_open = con.execute("""SELECT * FROM exam_attempts WHERE exam_id=? AND student_id=?
                                 AND finished_at IS NULL ORDER BY id DESC LIMIT 1""",
                                 (exam["id"], s["id"])).fetchone()
            if re_open:
                resumed = dict(re_open)
            else:
                if credit:
                    curc = con.execute("""UPDATE exam_retake_requests SET used=1
                                       WHERE id=? AND used=0""", (credit["id"],))
                    if curc.rowcount == 0:
                        raise _StartRace()
                nq2 = con.execute("SELECT COUNT(*) AS c FROM exam_questions WHERE exam_id=?",
                                  (exam["id"],)).fetchone()["c"]
                order = list(range(nq2))
                if exam["shuffle"]:
                    random.shuffle(order)
                cur = con.execute("""INSERT INTO exam_attempts(exam_id,student_id,telegram_id,started_at,order_json)
                    VALUES(?,?,?,?,?)""", (exam["id"], s["id"], uid, now(), json.dumps(order)))
                att_id = cur.lastrowid
    except _StartRace:
        await qry.answer("يبدو أن محاولتك بدأت للتو من جهاز آخر — افتح بطاقة الاختبار للاستئناف.", show_alert=True)
        return
    if resumed is not None:
        try:
            answers = json.loads(resumed["answers"] or "{}")
        except Exception:
            answers = {}
        idx = len(answers)
        context.user_data[f"exam{exam['id']}"] = {"att": resumed["id"], "idx": idx, "answers": answers}
        await qry.message.reply_text("↩️ لديك محاولة جارية — استأنفناها من حيث توقفت، بالتوفيق!")
        await _send_exam_question(context.bot, qry.message.chat_id, exam, idx, resumed["id"])
        return
    context.user_data[f"exam{exam['id']}"] = {"att": att_id, "idx": 0, "answers": {}}
    if used >= 1:
        if credit:
            await qry.message.reply_text("🚀 بدأت إعادة الاختبار المعتمدة — بالتوفيق!")
        else:
            await qry.message.reply_text("🚀 بدأت محاولتك الجديدة من الحد المضبوط — بالتوفيق!")
    await _send_exam_question(context.bot, qry.message.chat_id, exam, 0, att_id)


# ------------------------- بوابة إعادة الاختبار (V14.2.0) -------------------------
class _StartRace(Exception):
    """V15.0.0: سُرقت اعتماد الإعادة بين الفحص والكتابة (ضغط مزدوج) — لا يُفتح شيء."""


def exam_retake_fee_amt():
    """رسوم إعادة الاختبار التي ضبطتها الإدارة (0 = المسار المدفوع معطّل)."""
    try:
        v = float(str(get_setting("exam_retake_fee", "0") or "0").replace(",", "."))
    except (TypeError, ValueError):
        v = 0.0
    return max(0.0, v)


def retake_referral_enabled():
    """هل مسار مهمة الدعوات مفعّل من الإدارة (افتراضياً نعم)."""
    return (get_setting("retake_referral_enabled", "1") or "1").strip() not in ("0", "off", "false", "no")


def retake_referral_target():
    """عدد الدعوات الذي ضبطته الإدارة لفتح الإعادة عبر مهمة السفير."""
    try:
        v = int(str(get_setting("retake_referral_target", "10") or "10").strip())
    except (TypeError, ValueError):
        v = 10
    return max(1, min(500, v))


def referral_joined_count(sid):
    """عدد الأصدقاء المنضمين للأكاديمية عبر رابط هذا الطالب (التسجيل فقط يكفي)."""
    try:
        return int(q("SELECT COUNT(*) AS c FROM students WHERE referred_by=? AND COALESCE(role,'student')!='deleted'",
                     (sid,), "one")["c"] or 0)
    except Exception:
        return 0


def retake_referral_req(sid, eid):
    """طلب مهمة الدعوات القائم لهذا الطالب في هذا الاختبار (إن وجد)."""
    return q("""SELECT * FROM exam_retake_requests WHERE exam_id=? AND student_id=?
             AND status='referral' ORDER BY id DESC LIMIT 1""", (eid, sid), "one")


async def exref_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """🤝 مهمة السفير — الطالب يفتح مهمة دعوة الأصدقاء لفتح إعادة اختباره.
    العرض فاخر بروح التحدي: كل صديق ينضم عبر رابطه يرفع تقدم المهمة،
    وعند اكتمال العدد المطلوب يُفتح زر الإعادة فوراً بلا انتظار."""
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    exam = q("SELECT * FROM exams WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not exam or not s or not is_enrolled(s["id"], exam["course_id"]):
        await qry.answer("غير متاح", show_alert=True)
        return
    if retake_credit(s["id"], exam["id"]):
        await qry.answer("إعادة اختبارك مفتوحة بالفعل — ابدأ من بطاقة الاختبار", show_alert=True)
        return
    target = retake_referral_target()
    req = retake_referral_req(s["id"], exam["id"])
    if not req:
        rid = q("""INSERT INTO exam_retake_requests(exam_id,student_id,telegram_id,status,created_at,note)
            VALUES(?,?,?,?,?,?)""", (exam["id"], s["id"], uid, "referral", now(), f"referral:{target}"))
        alog(uid, "retake_mission_started", f"exam:{exam['id']}", f"target={target}")
    else:
        rid = req["id"]
    joined = referral_joined_count(s["id"])
    done = joined >= target
    bu = bot_username(context)
    link = f"https://t.me/{bu}?start=ref_{ensure_ref_code(s)}" if bu else None
    pct = min(100, round(joined * 100 / target))
    bar_txt = ui.bar(pct)
    facts = [elite_stat("تقدم المهمة", f"{bar_txt} {pct}%", "📊"),
             elite_stat("أصدقاء انضموا عبر رابطك", f"{joined} من {target}", "🤝"),
             elite_stat("المتبقي للإنجاز", max(0, target - joined), "⏱")]
    body = ["✦ شارك رابط أكاديمية لمحة التعليمية مع أصدقائك وزملائك.",
            "✦ كل صديق ينضم إلى الأكاديمية عبر رابطك يكمل خطوة في مهمتك.",
            "✦ الدعوة هدية لأصدقائك: تعليم فاخر مجاني للانضمام.",
            "✦ عند اكتمال العدد المطلوب يُفتح زر إعادة اختبارك فوراً بلا انتظار."]
    if link:
        body.insert(2, "🔗 رابطك الخاص: " + link)
    kb = []
    if done:
        kb.append([InlineKeyboardButton("🚀 فتح إعادة الاختبار الآن", style="primary", callback_data=f"exrefopen:{rid}")])
    else:
        kb.append([InlineKeyboardButton("🔄 تحديث تقدم المهمة", style="primary", callback_data=f"exref:{exam['id']}")])
    kb.append([InlineKeyboardButton("📨 بدلاً من ذلك: طلب موافقة الإدارة", style="primary", callback_data=f"exrq:{exam['id']}")])
    kb.append([InlineKeyboardButton("🔙 بطاقة الاختبار", style="primary", callback_data=f"exi:{exam['id']}")])
    await qry.message.reply_text(elite_card(
        "🤝 مهمة السفير", f"افتح إعادة «{exam['title']}» عبر دعوة أصدقائك للأكاديمية",
        facts, body,
        "أكاديمية لمحة التعليمية • مهمة السفير", icon="🤝"),
        parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb), protect_content=False)


async def exrefopen_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """فتح الإعادة عند اكتمال مهمة الدعوات — تحقق صارم من العدد فعلياً."""
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    try:
        rid = int(qry.data.split(":")[1])
    except (ValueError, IndexError):
        return
    req = q("SELECT * FROM exam_retake_requests WHERE id=?", (rid,), "one")
    if not req or not s or int(req["student_id"]) != int(s["id"]):
        await qry.answer("الطلب غير متاح", show_alert=True)
        return
    target = retake_referral_target()
    joined = referral_joined_count(s["id"])
    if joined < target:
        await qry.answer(f"مهمتك لم تكتمل بعد: {joined}/{target} دعوة", show_alert=True)
        return
    if req["status"] != "approved":
        q("""UPDATE exam_retake_requests SET status='approved', used=0, note=?, decided_at=?
            WHERE id=?""", (f"مفتوحة بمهمة السفير ({joined}/{target})", now(), rid))
        alog(uid, "retake_mission_completed", f"exam:{req['exam_id']}", f"count={joined}")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(
        "🚀 ابدأ إعادة الاختبار الآن", style="success", callback_data=f"exs:{req['exam_id']}")]])
    await qry.message.reply_text(elite_card(
        "🎉 اكتملت مهمتك — إعادة الاختبار مفتوحة",
        "أنت سفير حقيقي لأكاديمية لمحة التعليمية",
        [elite_stat("الأصدقاء المنضمين", joined, "🤝"),
         elite_stat("حالة الإعادة", "مفتوحة الآن", "🔓")],
        ["✦ اضغط الزر أدناه وابدأ إعادة اختبارك فوراً — بالتوفيق!"],
        "أكاديمية لمحة التعليمية • مهمة السفير", icon="🎉"),
        parse_mode=ParseMode.HTML, reply_markup=kb)


async def exrref_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """⚙️ إعدادات مهمة الدعوات من الإدارة: تفعيل/تعطيل + عدد الدعوات المطلوب."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    enabled = retake_referral_enabled()
    target = retake_referral_target()
    n_ref = q("SELECT COUNT(*) AS c FROM exam_retake_requests WHERE status='referral'", (), "one")["c"]
    kb = [[InlineKeyboardButton("🛑 تعطيل مهمة الدعوات" if enabled else "🟢 تفعيل مهمة الدعوات", style="danger",
                                callback_data="exrreftoggle")],
          [InlineKeyboardButton(f"🔢 تعيين عدد الدعوات المطلوب (الحالي: {target})", style="primary", callback_data="exrrefnum")],
          [InlineKeyboardButton("🔙 مركز الاختبارات", style="primary", callback_data="exadm")]]
    await qry.message.reply_text(elite_card(
        "🤝 شروط إعادة الاختبار — مهمة الدعوات",
        "شرط يضبطه الإدارة ويحققه الطالب قبل فتح إعادة اختباره",
        [elite_stat("الحالة", "مفعّلة ✅" if enabled else "معطّلة ⛔", "◆"),
         elite_stat("عدد الدعوات المطلوب", target, "🔢"),
         elite_stat("مهام قائمة لدى الطلاب", n_ref, "📨")],
        ["✦ الطالب يختار «مهمة السفير»: يدعو أصدقاءه للانضمام للأكاديمية عبر رابطه الخاص.",
         "✦ يكفي أن ينضم الصديق للتسجيل — لا يشترط التحاقه بأي دورة.",
         "✦ عند اكتمال العدد يُفتح زر الإعادة للطالب تلقائياً دون مراجعتك.",
         "✦ مسار موافقة الإدارة ومسار الرسوم المدفوعة يظلان متاحين دائماً."],
        "أكاديمية لمحة التعليمية • إعدادات الاختبارات", icon="🤝"),
        parse_mode=ParseMode.HTML, reply_markup=kb)


async def exrreftoggle_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    new_val = "0" if retake_referral_enabled() else "1"
    set_setting("retake_referral_enabled", new_val)
    await qry.answer("🟢 فُعّلت المهمة" if new_val == "1" else "🛑 عُطّلت المهمة", show_alert=False)
    qry.data = "exrref"
    await exrref_cb(update, context)


async def exrrefnum_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    context.user_data["ps:retake_refnum"] = True
    await qry.message.reply_text(elite_card(
        "🔢 عدد الدعوات المطلوبة",
        "كم صديقاً يجب أن ينضم عبر رابط الطالب ليفتح إعادة اختباره؟",
        [elite_stat("القيمة الحالية", retake_referral_target(), "🔢")],
        ["✦ أرسل الآن رقماً واحداً من 1 إلى 500 — مثال: 10",
         "✦ أرسل «إلغاء» للخروج دون تغيير."],
        "أكاديمية لمحة التعليمية • إعدادات الاختبارات", icon="🔢"),
        parse_mode=ParseMode.HTML)


async def ps_retake_refnum(update, context, payload):
    """استلام عدد الدعوات المطلوب وحفظه."""
    context.user_data.pop("ps:retake_refnum", None)
    raw = (update.message.text or "").strip().replace(",", "").replace("٬", "")
    if raw in CANCEL_WORDS:
        await update.message.reply_text("أُلغي التغيير — لم يُحفظ شيء.")
        return
    try:
        v = int(raw)
        if not 1 <= v <= 500:
            raise ValueError
    except ValueError:
        context.user_data["ps:retake_refnum"] = True
        await update.message.reply_text("رقم غير صحيح. أرسل رقماً من 1 إلى 500:")
        return
    set_setting("retake_referral_target", str(v))
    await update.message.reply_text(elite_card(
        "✅ حُفظ عدد الدعوات المطلوبة",
        "الشرط الجديد يعمل فوراً على كل الاختبارات",
        [elite_stat("العدد الجديد", v, "🔢")],
        ["✦ الطلاب الموجودون في مهمة قائمة يكملون على القيمة الجديدة."],
        "أكاديمية لمحة التعليمية • إعدادات الاختبارات", icon="✅"),
        parse_mode=ParseMode.HTML)


def retake_credit(sid, eid):
    """اعتماد إعادة صالح غير مستهلك لهذا الطالب في هذا الاختبار."""
    return q("""SELECT * FROM exam_retake_requests WHERE exam_id=? AND student_id=?
             AND status IN ('approved','paid') AND used=0
             ORDER BY id DESC LIMIT 1""", (eid, sid), "one")


def retake_pending(sid, eid):
    """طلب إعادة قيد المراجعة لهذا الطالب في هذا الاختبار."""
    return q("""SELECT * FROM exam_retake_requests WHERE exam_id=? AND student_id=?
             AND status='pending' ORDER BY id DESC LIMIT 1""", (eid, sid), "one")


async def exrq_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """الطالب يطلب إعادة الاختبار — يصل الطلب للإدارة فوراً بموافقة/رفض بضغطة."""
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    exam = q("SELECT * FROM exams WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not exam or not s or not is_enrolled(s["id"], exam["course_id"]):
        await qry.answer("غير متاح", show_alert=True)
        return
    if retake_credit(s["id"], exam["id"]):
        await qry.answer("لديك اعتماد إعادة جاهز — ابدأ من بطاقة الاختبار", show_alert=True)
        return
    if retake_pending(s["id"], exam["id"]):
        await qry.answer("طلبك قيد المراجعة بالفعل — انتظر قرار الإدارة", show_alert=True)
        return
    used = q("""SELECT COUNT(*) AS c FROM exam_attempts WHERE exam_id=? AND student_id=?
             AND finished_at IS NOT NULL""", (exam["id"], s["id"]), "one")["c"]
    rid = q("""INSERT INTO exam_retake_requests(exam_id,student_id,telegram_id,status,created_at)
        VALUES(?,?,?,?,?)""", (exam["id"], s["id"], uid, "pending", now()))
    best = q("""SELECT MAX(score) AS sc FROM exam_attempts WHERE exam_id=? AND student_id=?
             AND finished_at IS NOT NULL""", (exam["id"], s["id"]), "one")["sc"]
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ موافقة على الإعادة", style="success", callback_data=f"exrr:{rid}:ok"),
         InlineKeyboardButton("❌ رفض الطلب", style="danger", callback_data=f"exrr:{rid}:no")]])
    await notify_admins(context.bot, elite_card(
        "📨 طلب إعادة اختبار جديد",
        "بحاجة إلى قرار الإدارة — موافقة أو رفض",
        [elite_stat("الطالب", s["full_name"], "🎓"),
         elite_stat("الاختبار", exam["title"], "🧠"),
         elite_stat("محاولاته المكتملة", used, "🔁"),
         elite_stat("أفضل نتيجة", f"{fmt_amt(best)}%" if best is not None else "—", "🏅")],
        ["✦ الموافقة تفتح للطالب إعادة واحدة فوراً من بطاقة الاختبار.",
         "✦ الرفض يغلق الطلب ويُبلّغ الطالب بلطف."],
        "أكاديمية لمحة التعليمية • طلبات الإعادة", icon="📨"), kb)
    await qry.message.reply_text(elite_card(
        "وصل طلب إعادة الاختبار للإدارة",
        "سيصلك القرار هنا فور مراجعة الإدارة",
        [elite_stat("الاختبار", exam["title"], "🧠"),
         elite_stat("حالة الطلب", "⏳ قيد المراجعة", "🕐")],
        ["✦ راجع الدروس أثناء الانتظار — الوقت ذهب.",
         "✦ عند الموافقة سيظهر زر «ابدأ إعادة الاختبار» في بطاقة الاختبار."],
        "أكاديمية لمحة التعليمية • قاعة الاختبارات", icon="📨"), parse_mode=ParseMode.HTML)


async def exrr_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """قرار الإدارة في طلب الإعادة: موافقة تفتح إعادة واحدة، أو رفض مهذب."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    try:
        _, rid_raw, decision = qry.data.split(":")
        rid = int(rid_raw)
    except (ValueError, IndexError):
        return
    req = q("SELECT * FROM exam_retake_requests WHERE id=?", (rid,), "one")
    if not req:
        await qry.answer("الطلب غير موجود", show_alert=True)
        return
    if req["status"] != "pending":
        await qry.answer("تمت معالجة هذا الطلب مسبقاً", show_alert=True)
        return
    exam = q("SELECT * FROM exams WHERE id=?", (req["exam_id"],), "one")
    stu = student_by_id(req["student_id"])
    if not exam or not stu:
        await qry.answer("بيانات الطلب ناقصة", show_alert=True)
        return
    if decision == "ok":
        q("""UPDATE exam_retake_requests SET status='approved', used=0, decided_by=?, decided_at=?
            WHERE id=?""", (qry.from_user.id, now(), rid))
        kb = InlineKeyboardMarkup([[InlineKeyboardButton(
            "🚀 ابدأ إعادة الاختبار الآن", style="success", callback_data=f"exs:{exam['id']}")]])
        await notify(context.bot, req["telegram_id"], elite_card(
            "✅ وافقت الإدارة على إعادة اختبارك",
            "اعتماد رسمي — إعادة واحدة جاهزة الآن",
            [elite_stat("الاختبار", exam["title"], "🧠"),
             elite_stat("حالة الاعتماد", "جاهز للاستخدام", "🔓")],
            ["✦ اضغط الزر أدناه لبدء الإعادة فوراً.",
             "✦ الاعتماد يُستهلك عند بدء الإعادة — جهّز نفسك أولاً."],
            "أكاديمية لمحة التعليمية • طلبات الإعادة", icon="✅"), kb)
        await qry.message.reply_text(f"✅ وافقت على إعادة «{exam['title']}» للطالب {stu['full_name']} — وصلته الموفقة.")
    else:
        q("""UPDATE exam_retake_requests SET status='rejected', decided_by=?, decided_at=?
            WHERE id=?""", (qry.from_user.id, now(), rid))
        await notify(context.bot, req["telegram_id"], elite_card(
            "لم تتم الموافقة على إعادة الاختبار",
            "قرار الإدارة في طلبك — راجع وستنجح",
            [elite_stat("الاختبار", exam["title"], "🧠"),
             elite_stat("حالة الطلب", "مرفوض", "⛔")],
            ["✦ راجع دروس الدورة جيداً ثم أعد تقديم الطلب لاحقاً.",
             "✦ يمكنك التواصل مع الإدارة من «☎️ الدعم الفني» لأي استفسار."],
            "أكاديمية لمحة التعليمية • طلبات الإعادة", icon="❌"))
        await qry.message.reply_text(f"❌ رفضت الطلب — أُبلغ الطالب بلطف.")


async def expay_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إعادة فورية بدفع رسوم الإعادة من محفظة الطالب (إن فعّلت الإدارة الرسوم)."""
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    exam = q("SELECT * FROM exams WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not exam or not s or not is_enrolled(s["id"], exam["course_id"]):
        await qry.answer("غير متاح", show_alert=True)
        return
    fee = exam_retake_fee_amt()
    if fee <= 0:
        await qry.answer("الرسوم غير مفعّلة — اطلب الإعادة من الإدارة", show_alert=True)
        return
    if retake_credit(s["id"], exam["id"]):
        await qry.answer("لديك اعتماد إعادة جاهز بالفعل", show_alert=True)
        return
    if retake_pending(s["id"], exam["id"]):
        await qry.answer("طلبك قيد المراجعة — انتظر قرار الإدارة", show_alert=True)
        return
    available, _, cur = wallet_summary(s["id"])
    if available < fee:
        await qry.answer(f"رصيدك {fmt_amt(available)} {cur} أقل من الرسوم {fmt_amt(fee)} {cur}", show_alert=True)
        return
    wallet_add(s["id"], "adjust", -fee, "available",
               note=f"رسوم إعادة الاختبار: {exam['title']}")
    rid = q("""INSERT INTO exam_retake_requests(exam_id,student_id,telegram_id,status,created_at,note)
        VALUES(?,?,?,?,?,?)""", (exam["id"], s["id"], uid, "paid", now(),
                                 f"مدفوعة {fmt_amt(fee)} {cur}"))
    finance_log("exam_retake_fee", fee, cur, "exam", exam["id"],
                note=f"رسوم إعادة اختبار من {s['full_name']}")
    await notify_admins(context.bot, elite_card(
        "💎 إعادة اختبار مدفوعة",
        "دفع الطالب رسوم الإعادة — الإعادة مفتوحة له الآن",
        [elite_stat("الطالب", s["full_name"], "🎓"),
         elite_stat("الاختبار", exam["title"], "🧠"),
         elite_stat("الرسوم", f"{fmt_amt(fee)} {cur}", "💳")],
        ["✦ سُجّلت العملية في المحفظة والسجل المالي."],
        "أكاديمية لمحة التعليمية • طلبات الإعادة", icon="💎"))
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(
        "🚀 ابدأ إعادة الاختبار الآن", style="success", callback_data=f"exs:{exam['id']}")]])
    await qry.message.reply_text(elite_card(
        "تم دفع رسوم الإعادة بنجاح",
        "إعادة فورية مفتوحة — انطلق الآن",
        [elite_stat("الاختبار", exam["title"], "🧠"),
         elite_stat("الرسوم المدفوعة", f"{fmt_amt(fee)} {cur}", "💳"),
         elite_stat("الرصيد المتبقي", f"{fmt_amt(available - fee)} {cur}", "◆")],
        ["✦ اضغط الزر أدناه لبدء الإعادة فوراً."],
        "أكاديمية لمحة التعليمية • قاعة الاختبارات", icon="💎"),
        parse_mode=ParseMode.HTML, reply_markup=kb)


def _exam_question_view(qs, order, idx, exam, att_id):
    """V14.8.0 — عرض موحد للسؤال بين الإرسال والإجابة: يعيد (السؤال، الخيارات الظاهرة).
    عند تفعيل العشوائية تُخلط الخيارات أيضاً بترتيب حتمي ثابت للمحاولة نفسها
    (بذرة من att_id + السؤال + الموضع) — فلا تُكرّب المعرفة عبر إعادات الاختبار
    ولا يفقد الطالب ترتيبه عند استئناف المحاولة."""
    question = qs[order[idx]] if order and idx < len(order) else (qs[idx] if idx < len(qs) else None)
    if question is None:
        return None, []
    opts = (question["options"] or "").splitlines()
    visible = [(i, o.strip()) for i, o in enumerate(opts) if o.strip()]
    if exam["shuffle"]:
        rng = random.Random(f"{att_id}:{question['id']}:{idx}")
        perm = list(range(len(visible)))
        rng.shuffle(perm)
        visible = [visible[i] for i in perm]
    return question, visible


async def _send_exam_question(bot, chat_id, exam, idx, att_id, qs=None):
    # V15.0.0 — qs مُمرّر مسبقاً من معالج الإجابة: كان يعيد تحميل كل الأسئلة مع كل سؤال
    if qs is None:
        qs = q("SELECT * FROM exam_questions WHERE exam_id=? ORDER BY position,id", (exam["id"],), "all")
    total = len(qs)
    if idx >= total:
        await _finish_exam(bot, chat_id, exam, att_id)
        return
    att = q("SELECT * FROM exam_attempts WHERE id=?", (att_id,), "one")
    order = _attempt_order(att) if att else None
    question, visible_opts = _exam_question_view(qs, order, idx, exam, att_id)
    raw_opts = (question["options"] or "").splitlines() if question else []
    if (len(visible_opts) < 2 or int(question["correct"] or 0) < 0
            or int(question["correct"] or 0) >= len(raw_opts)
            or not raw_opts[int(question["correct"] or 0)].strip()):
        log.error("Invalid exam question configuration: exam=%s question=%s", exam["id"], question["id"])
        await bot.send_message(chat_id,
            "⚠️ يوجد سؤال غير مكتمل في هذا الاختبار. أوقفنا المحاولة لحماية نتيجتك، وأبلغنا الإدارة لإصلاح السؤال.")
        q("UPDATE exam_attempts SET finished_at=?, timed_out=1 WHERE id=? AND finished_at IS NULL", (now(), att_id))
        return
    qtype = "صح أم خطأ" if question["qtype"] == "tf" else "اختيار من متعدد"
    filled = "▰" * (idx + 1) + "▱" * max(0, total - idx - 1)
    head = (f"🎓 {exam['title']}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"السؤال {idx + 1} من {total}  •  {qtype}\n"
            f"{filled}\n\n"
            f"{question['question']}\n\n"
            "اختر إجابة واحدة من البطاقات التالية:")
    kb = [[InlineKeyboardButton(f"{display_no:02d}  {opt[:48]}", callback_data=f"exa:{exam['id']}:{att_id}:{idx}:{display_no - 1}")]
          for display_no, (option_idx, opt) in enumerate(visible_opts, start=1)]
    kb.append([InlineKeyboardButton("📤 مراجعة وتسليم الاختبار", style="success", callback_data=f"exf:{att_id}")])
    await bot.send_message(chat_id, head, reply_markup=InlineKeyboardMarkup(kb))


async def exam_answer_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    _, eid, att_raw, idx_raw, opt_raw = qry.data.split(":")
    eid, att_id, idx, opt = int(eid), int(att_raw), int(idx_raw), int(opt_raw)
    session = context.user_data.get(f"exam{eid}")
    att = q("SELECT * FROM exam_attempts WHERE id=?", (att_id,), "one")
    if (not att or int(att["telegram_id"]) != int(uid) or int(att["exam_id"]) != int(eid)
            or not session or session["att"] != att_id):
        return  # زر قديم أو محاولة لا تعود للطالب
    if session["idx"] != idx:
        await qry.answer("أجبت على هذا السؤال مسبقاً", show_alert=True)
        return
    exam = q("SELECT * FROM exams WHERE id=?", (eid,), "one")
    if not exam:
        await qry.answer("الاختبار غير موجود", show_alert=True)
        return
    qs = q("SELECT * FROM exam_questions WHERE exam_id=? ORDER BY position,id", (eid,), "all")
    order = _attempt_order(att)
    question, visible_opts = _exam_question_view(qs, order, idx, exam, att_id)
    # opt هنا موضع الخيار الظاهر على الشاشة (يختلف عن الفهرس الحقيقي مع الخلط)
    if question is None or not visible_opts or opt < 0 or opt >= len(visible_opts):
        await qry.answer("هذه الإجابة غير متاحة، حدّث السؤال وحاول مجدداً", show_alert=True)
        return
    real_opt, chosen_txt0 = visible_opts[opt]
    if not chosen_txt0.strip():
        await qry.answer("هذه الإجابة غير متاحة، حدّث السؤال وحاول مجدداً", show_alert=True)
        return
    opt = real_opt  # من هنا فصاعداً نتعامل مع الفهرس الحقيقي للخيار كما في السابق
    # التحقق من الوقت
    if exam["duration_minutes"]:
        started = parse_ts(att["started_at"])
        if started and (datetime.now() - started).total_seconds() > exam["duration_minutes"] * 60 + 90:
            context.user_data.pop(f"exam{eid}", None)
            await qry.message.reply_text("⌛ انتهى وقت الاختبار، جارٍ التسليم بما أجبت عليه…")
            await _finish_exam(context.bot, qry.message.chat_id, exam, att_id, timed_out=True)
            return
    session["answers"][str(idx)] = opt
    session["idx"] = idx + 1
    q("UPDATE exam_attempts SET answers=? WHERE id=?", (json.dumps(session["answers"]), att_id))
    # تغذية فورية فاخرة دون كشف الإجابة الصحيحة أبداً (توجيه المالك V14.2.0):
    # عند الخطأ لا يرى الطالب الإجابة الصحيحة ولا أي تلميح إليها في أي وقت.
    # V14.8.0 — إغلاق «أوراكل صح/خطأ» نهائياً: في أسئلة صح/خطأ وجود «إجابة
    # غير صحيحة» يكشف الإجابة منطقياً (الخيار الآخر هو الصحيح) — فصارت
    # التغذية الفورية لأسئلة صح/خطأ محايدة تماماً بلا إشارة صح/خطأ إطلاقاً،
    # والنتيجة والمراجعة بعد التسليم بلا أي علامة صح/خطأ لأسئلة صح/خطأ.
    try:
        correct_idx = int(question["correct"] or 0)
        chosen_txt = (question["options"] or "").splitlines()[opt].strip()
        if question["qtype"] == "tf":
            fb = elite_card("سُجّلت إجابتك", "بتركيز وهدوء — أكمل باقي الأسئلة",
                            [elite_stat("إجابتك", chosen_txt, "📌")],
                            ["✦ إجاباتك محفوظة تلقائياً، ودرجتك تظهر في بطاقة النتيجة النهائية فقط.",
                             "✦ سياسة الأكاديمية: الإجابة الصحيحة لا تُظهر أثناء الاختبار ولا بعده."],
                            "أكاديمية لمحة التعليمية • قاعة الاختبارات", icon="📝")
        elif opt == correct_idx:
            fb = elite_card("إجابة صحيحة — أحسنت!", "استمر بنفس التميز حتى نهاية الاختبار",
                            [elite_stat("إجابتك", chosen_txt, "✅")],
                            ["✦ إجاباتك محفوظة تلقائياً، والنتيجة تظهر في بطاقة النتيجة النهائية."],
                            "أكاديمية لمحة التعليمية • قاعة الاختبارات", icon="✅")
        else:
            fb = elite_card("إجابة غير صحيحة", "لا تقلق — أكمل الاختبار وركز في الأسئلة القادمة",
                            [elite_stat("إجابتك", chosen_txt, "❌")],
                            ["✦ سياسة الأكاديمية: الإجابة الصحيحة لا تُظهر أثناء الاختبار ولا بعده.",
                             "✦ أكمل باقي الأسئلة بهدوء — درجتك تُحسب من إجاباتك الصحيحة."],
                            "أكاديمية لمحة التعليمية • قاعة الاختبارات", icon="❌")
        await qry.message.reply_text(fb, parse_mode=ParseMode.HTML)
    except Exception:
        log.warning("تعذر إظهار تغذية الإجابة الفورية (الإجابة نفسها محفوظة)")
    await _send_exam_question(context.bot, qry.message.chat_id, exam, session["idx"], att_id, qs=qs)


async def exam_finish_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """عرض بطاقة مراجعة قبل التسليم النهائي لتقليل التسليم بالخطأ."""
    qry = update.callback_query
    await qry.answer()
    try:
        att_id = int(qry.data.split(":", 1)[1])
    except (ValueError, IndexError):
        return
    att = q("SELECT * FROM exam_attempts WHERE id=?", (att_id,), "one")
    if not att or int(att["telegram_id"]) != int(qry.from_user.id):
        await qry.answer("هذه المحاولة لا تخص حسابك", show_alert=True)
        return
    eid = att["exam_id"]
    session = context.user_data.get(f"exam{eid}")
    if not session or session.get("att") != att_id:
        await qry.answer("المحاولة غير نشطة", show_alert=True)
        return
    exam = q("SELECT * FROM exams WHERE id=?", (eid,), "one")
    total = q("SELECT COUNT(*) AS c FROM exam_questions WHERE exam_id=?", (eid,), "one")["c"]
    answered = len(session.get("answers", {}))
    remaining = max(0, total - answered)
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ نعم، تسليم نهائي", style="success", callback_data=f"exfc:{att_id}")],
        [InlineKeyboardButton("↩️ العودة لإكمال الإجابات", style="success", callback_data=f"excont:{att_id}")]
    ])
    await qry.message.reply_text(
        "📋 مراجعة الاختبار قبل التسليم\n━━━━━━━━━━━━━━━━━━\n"
        f"📝 {exam['title']}\n"
        f"✅ تمت الإجابة عن: {answered} من {total}\n"
        f"⭕ أسئلة بلا إجابة: {remaining}\n\n"
        "بعد التسليم لن تتمكن من تعديل إجاباتك. هل تريد إنهاء الاختبار الآن؟", reply_markup=kb)


async def exam_finish_confirm_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try:
        att_id = int(qry.data.split(":", 1)[1])
    except (ValueError, IndexError):
        return
    att = q("SELECT * FROM exam_attempts WHERE id=?", (att_id,), "one")
    if not att or int(att["telegram_id"]) != int(qry.from_user.id):
        await qry.answer("غير مصرح", show_alert=True)
        return
    eid = att["exam_id"]
    session = context.user_data.get(f"exam{eid}")
    if not session or session.get("att") != att_id or att["finished_at"]:
        await qry.answer("المحاولة غير نشطة", show_alert=True)
        return
    exam = q("SELECT * FROM exams WHERE id=?", (eid,), "one")
    context.user_data.pop(f"exam{eid}", None)
    await _finish_exam(context.bot, qry.message.chat_id, exam, att_id)


async def exam_continue_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try:
        att_id = int(qry.data.split(":", 1)[1])
    except (ValueError, IndexError):
        return
    att = q("SELECT * FROM exam_attempts WHERE id=?", (att_id,), "one")
    if not att or int(att["telegram_id"]) != int(qry.from_user.id):
        await qry.answer("غير مصرح", show_alert=True)
        return
    eid = att["exam_id"]
    session = context.user_data.get(f"exam{eid}")
    exam = q("SELECT * FROM exams WHERE id=?", (eid,), "one")
    if not session or session.get("att") != att_id or not exam:
        await qry.answer("المحاولة غير نشطة", show_alert=True)
        return
    await _send_exam_question(context.bot, qry.message.chat_id, exam, session.get("idx", 0), att_id)

async def _finish_exam(bot, chat_id, exam, att_id, timed_out=False):
    att = q("SELECT * FROM exam_attempts WHERE id=?", (att_id,), "one")
    qs = q("SELECT * FROM exam_questions WHERE exam_id=? ORDER BY position,id", (exam["id"],), "all")
    order = _attempt_order(att) if att else None
    try:
        answers = json.loads(att["answers"] or "{}")
    except Exception:
        answers = {}
    def q_at(i):
        return qs[order[i]] if order and i < len(order) else (qs[i] if i < len(qs) else None)
    correct = 0
    review_rows = []
    for i in range(len(qs)):
        question = q_at(i)
        if question is None:
            continue
        ans = answers.get(str(i))
        ok = ans is not None and ans == question["correct"]
        if ok:
            correct += 1
        review_rows.append((i, question, ans, ok))
    total = len(qs)
    score = round(correct * 100 / total, 1) if total else 0
    if not timed_out and exam["duration_minutes"]:
        started = parse_ts(att["started_at"])
        timed_out = bool(started and (datetime.now() - started).total_seconds() > exam["duration_minutes"] * 60 + 90)
    # V15.0.0 — المؤقت صارم: التسليم بعد الوقت (مهما زاد) يُحفظ بسجلك لكنه لا
    # يُحتسب ناجحاً ولا يمنح شهادة — كان يُقبل ويمرّ ويمنح شهادات كالمسلّم في الوقت.
    passed = int(score >= exam["pass_score"]) and not timed_out
    q("""UPDATE exam_attempts SET score=?, total=?, correct_count=?, passed=?, finished_at=?, timed_out=?
        WHERE id=?""", (score, total, correct, passed, now(), int(timed_out), att_id))
    s = student_by_id(att["student_id"])
    emoji = "🎉" if passed else "💪"
    unanswered = max(0, total - len(answers))
    if timed_out:
        body_note = ["⌛ سُلّمت محاولتك بعد انتهاء الوقت — تُحفظ درجتك في سجلك لكنها لا تُحتسب ناجحة.",
                     "افتح مسار الإعادة المناسب من الأزرار أدناه وأعد المحاولة في الوقت المحدد."]
    else:
        body_note = ([f"🏅 مبروك! لقد اجتزت الاختبار — استمر في التألق."] if passed else
                     ["لم تجتز هذه المرة — راجع الدروس جيداً ثم افتح إعادة اختبارك عبر المسار المناسب لك: "
                      "مهمة السفير بالدعوات، أو موافقة الإدارة، أو رسوم الإعادة."])
    result_card = elite_card(
        f"{emoji} نتيجتك في «{exam['title']}»",
        "تقييم معرفتك — خطوة نحو التميز",
        [elite_stat("الدرجة", f"{fmt_amt(score)}%", "📊"),
         elite_stat("رسم النتيجة", ui.bar(score), "📈"),
         elite_stat("الإجابات الصحيحة", f"{correct} من {total}", "✅")]
        + ([elite_stat("أسئلة بلا إجابة", unanswered, "⭕")] if unanswered else [])
        + [elite_stat("النجاح عند", f"{exam['pass_score']}%", "🎯")],
        body_note,
        "أكاديمية لمحة التعليمية • نتيجتك محفوظة دائماً", icon="🧠")
    if timed_out:
        result_card = EliteHTML(str(result_card) + "\n⌛ الحالة: تسليم متأخر بعد انتهاء الوقت — غير محتسب ناجحاً.")
    await send_long(bot, chat_id, result_card)
    # مراجعة إجابات الطالب بعد الانتهاء — بلا كشف الإجابات الصحيحة إطلاقاً (توجيه المالك V14.2.0)
    # V14.8.0: أسئلة صح/خطأ بلا علامة صح/خطأ في المراجعة أيضاً — الاعتراف
    # بالخطأ في سؤال بخيارين يكشف الإجابة منطقياً، فتصبح العلامة نقطة محايدة.
    if exam["show_answers"]:
        rv = ["", "📋 مراجعة إجاباتك (الإجابات الصحيحة لا تُعرض حسب سياسة الأكاديمية):"]
        for i, question, ans, ok in review_rows:
            opts = question["options"].splitlines()
            your = opts[ans] if ans is not None and ans < len(opts) else "— لم تُجب —"
            mark = "•" if question["qtype"] == "tf" else ("✅" if ok else "❌")
            rv.append(f"\n{i + 1}. {question['question'][:120]}")
            rv.append(f"   {mark} إجابتك: {your}")
        await send_long(bot, chat_id, "\n".join(rv))
    kb = _retake_result_kb(att, exam)
    if exam["course_id"]:
        kb.append([InlineKeyboardButton("🔙 بطاقة الدورة", style="primary", callback_data=f"crs:{exam['course_id']}")])
    await bot.send_message(chat_id,
                           "🔁 مسارات الإعادة: مهمة السفير بالدعوات، أو موافقة الإدارة، أو دفع الرسوم — تفضل:",
                           reply_markup=InlineKeyboardMarkup(kb))
    if passed and exam["course_id"] and exam["is_final"]:
        await maybe_issue_certificate(bot, att["student_id"], exam["course_id"], bot_username_from_bot(bot))


def _retake_result_kb(att, exam):
    """أزرار ما بعد النتيجة وفق بوابة الإعادة (V14.4.0): مهمة السفير، اعتماد الإدارة، أو الرسوم."""
    eid = exam["id"]
    sid = att["student_id"]
    rows = []
    credit = retake_credit(sid, eid)
    pending = retake_pending(sid, eid)
    ref_req = retake_referral_req(sid, eid)
    target = retake_referral_target()
    if credit:
        rows.append([InlineKeyboardButton("🚀 ابدأ إعادة الاختبار (معتمدة)", style="success", callback_data=f"exs:{eid}")])
    elif pending:
        rows.append([InlineKeyboardButton("⏳ طلبك قيد مراجعة الإدارة", style="primary", callback_data="noop")])
    elif ref_req and referral_joined_count(sid) >= target:
        rows.append([InlineKeyboardButton("🚀 افتح الإعادة — مهمتك اكتملت", style="primary",
                                          callback_data=f"exrefopen:{ref_req['id']}")])
    else:
        if retake_referral_enabled():
            rows.append([InlineKeyboardButton(
                f"🤝 مهمة السفير — دعوة {target} صديقاً", style="primary", callback_data=f"exref:{eid}")])
        rows.append([InlineKeyboardButton("📨 طلب موافقة الإدارة", style="primary", callback_data=f"exrq:{eid}")])
        fee = exam_retake_fee_amt()
        if fee > 0:
            rows.append([InlineKeyboardButton(
                f"💎 إعادة فورية — رسوم {fmt_amt(fee)} {pricing_currency()}", style="success",
                callback_data=f"expay:{eid}")])
    rows.append([InlineKeyboardButton("🏆 الترتيب", style="primary", callback_data=f"exl:{eid}")])
    return rows


def bot_username_from_bot(bot):
    try:
        return bot.username or get_setting("bot_username", "")
    except Exception:
        return get_setting("bot_username", "")


async def exam_lb_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    eid = int(qry.data.split(":")[1])
    # V15.0.0 — خصوصية الترتيب: مسموح للمسجلين في الدورة والإدارة والمدرب المالك فقط
    exam = q("SELECT * FROM exams WHERE id=?", (eid,), "one")
    if not exam:
        await qry.answer("الاختبار غير موجود", show_alert=True)
        return
    uid = qry.from_user.id
    s = get_student(uid)
    allowed = is_admin(uid) or _can_manage_course(uid, exam["course_id"]) or \
        bool(s and is_enrolled(s["id"], exam["course_id"]))
    if not allowed:
        await qry.answer("لوحة الترتيب للمسجلين في الدورة فقط", show_alert=True)
        return
    rows = q("""SELECT a.*, s.full_name FROM exam_attempts a JOIN students s ON s.id=a.student_id
             WHERE a.exam_id=? AND a.finished_at IS NOT NULL
             AND a.id = (SELECT a2.id FROM exam_attempts a2
                         WHERE a2.exam_id=a.exam_id AND a2.student_id=a.student_id
                         AND a2.finished_at IS NOT NULL
                         ORDER BY a2.score DESC, a2.id ASC LIMIT 1)
             ORDER BY a.score DESC, a.finished_at ASC LIMIT 10""",
             (eid,), "all")
    lines = [f"🏆 ترتيب «{exam['title']}»:", ""]
    if rows:
        for i, r in enumerate(rows, 1):
            medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(i, f"{i}.")
            lines.append(f"{medal} {r['full_name']} — {fmt_amt(r['score'])}%")
    else:
        lines.append("لا توجد نتائج بعد — كن أول المتسابقين!")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 بطاقة الاختبار", style="primary", callback_data=f"exi:{eid}")]])
    await swap(qry, "\n".join(lines), kb)


async def exback_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    await swap(qry, "📝 اختر اختباراً من زر «🧠 قاعة الاختبارات» في القائمة.")


async def liv_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    cid = int(qry.data.split(":")[1])
    if not s or not is_enrolled(s["id"], cid):
        await qry.answer("يلتحق بالدورة أولاً", show_alert=True)
        return
    rows = q("SELECT * FROM live_classes WHERE course_id=? ORDER BY id DESC LIMIT 15", (cid,), "all")
    if not rows:
        # V15.0.0 — حالة فارغة أنيقة + عودة للدورة
        await swap(qry, elite_card(
            "قاعة المحاضرات المباشرة", "لقاءات حية مع مدربك",
            [elite_stat("الجلسات المجدولة", 0, "🎬")],
            ["✦ لا جلسات مباشرة مجدولة لهذه الدورة حالياً.",
             "✦ تابع إشعارات الدورة — سيصلك رابط القاعة عند أول بث."],
            "أكاديمية لمحة التعليمية • القاعة", icon="🎥"),
               InlineKeyboardMarkup([[InlineKeyboardButton("🔙 بطاقة الدورة", style="primary", callback_data=f"crs:{cid}")]]))
        return
    lines = ["🎥 قاعة المحاضرات المباشرة", "━━━━━━━━━━━━━━━━━━"]
    kb=[]
    for r in rows:
        lines.append(f"🎬 {r['title']}\n🕒 {r['starts_at'] or 'سيُعلن الوقت'}\nاضغط زر دخول القاعة عند موعد المحاضرة.")
        kb.append([InlineKeyboardButton(f"🚀 دخول: {r['title'][:28]}", style="primary",url=r['link'])])
    lines.append("\n🗓 لتسجيل حضورك، أدخل كود الحضور الذي يرسله المدرب عند بدء الجلسة من زر «الحضور».")
    await swap(qry, "\n\n".join(lines),InlineKeyboardMarkup(kb))


async def asgl_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    cid = int(qry.data.split(":")[1])
    if not s or not is_enrolled(s["id"], cid):
        await qry.answer("يلتحق بالدورة أولاً", show_alert=True)
        return
    rows = q("SELECT * FROM assignments WHERE course_id=? ORDER BY id DESC LIMIT 15", (cid,), "all")
    if not rows:
        # V15.0.0 — حالة فارغة أنيقة + عودة للدورة
        await swap(qry, elite_card(
            "الواجبات والمهام", "تطبيق عملي يقيس فهمك خطوة بخطوة",
            [elite_stat("الواجبات المتاحة", 0, "📋")],
            ["✦ لا واجبات منشورة لهذه الدورة حالياً.",
             "✦ عند نشر أول واجب سيظهر هنا فوراً مع موعد التسليم."],
            "أكاديمية لمحة التعليمية • الواجبات", icon="📋"),
               InlineKeyboardMarkup([[InlineKeyboardButton("🔙 بطاقة الدورة", style="primary", callback_data=f"crs:{cid}")]]))
        return
    kb = []
    for a in rows:
        done = q("SELECT 1 FROM assignment_subs WHERE assignment_id=? AND student_id=?",
                 (a["id"], s["id"]), "one")
        mark = "✓ سُلّم" if done else "جديد"
        kb.append([InlineKeyboardButton(f"{mark} {a['title'][:32]}", callback_data=f"asgv:{a['id']}")])
    await swap(qry, "📋 واجبات الدورة:", InlineKeyboardMarkup(kb))


async def asgv_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    a = q("SELECT * FROM assignments WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not a or not s or not is_enrolled(s["id"], a["course_id"]):
        await qry.answer("غير متاح", show_alert=True)
        return
    sub = q("SELECT * FROM assignment_subs WHERE assignment_id=? AND student_id=?",
            (a["id"], s["id"]), "one")
    lines = [f"📋 واجب: {a['title']}", "", a["instructions"] or "(بدون تعليمات إضافية)"]
    if a["due_at"]:
        lines.append(f"\n⏳ آخر موعد: {a['due_at']}")
    kb = []
    if sub:
        lines.append(f"\n✅ أرسلت حلك في {sub['submitted_at']}")
        if sub["grade"] is not None:
            lines.append(f"📊 الدرجة: {fmt_amt(sub['grade'])}\n💬 ملاحظات المدرب: {sub['feedback'] or '—'}")
        else:
            lines.append("⏳ بانتظار تقييم المدرب.")
        # V14.8.0 — الطالب يرى نسخة ملفه مرة أخرى (كان مفقوداً بالكامل):
        sfid, sftype = (sub["file_id"] or "").strip(), (sub["file_type"] or "").strip()
        if sfid:
            lines.append("📎 ملف حلك مرفق — أرسلناه لك في الرسالة التالية للمراجعة.")
            try:
                cap = f"📎 ملفك المرفق لواجب «{a['title']}»"
                if sftype == "photo":
                    await context.bot.send_photo(qry.message.chat_id, sfid, caption=cap)
                elif sftype == "video":
                    await context.bot.send_video(qry.message.chat_id, sfid, caption=cap)
                elif sftype == "audio":
                    await context.bot.send_audio(qry.message.chat_id, sfid, caption=cap)
                else:
                    await context.bot.send_document(qry.message.chat_id, sfid, caption=cap)
            except Exception:
                lines.append("⚠️ تعذر إرسال الملف الآن (ربما حُذف من تيليجرام).")
    else:
        kb.append([InlineKeyboardButton("✍️ إرسال الحل", style="success", callback_data=f"asub:{a['id']}")])
    kb.append([InlineKeyboardButton("🔙 الواجبات", style="primary", callback_data=f"asgl:{a['course_id']}")])
    await swap(qry, "\n".join(lines), InlineKeyboardMarkup(kb))


async def asub_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    context.user_data["ps:asub"] = int(qry.data.split(":")[1])
    await qry.message.reply_text(
        "✍️ اكتب حل الواجب في رسالة واحدة (نصاً أو رابط ملف على السحابة)، أو اكتب «إلغاء»:")


async def ps_asub(update, context, aid):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:asub", None)
    s = get_student(update.effective_user.id)
    a = q("SELECT * FROM assignments WHERE id=?", (aid,), "one")
    if not a or not s:
        return
    try:
        q("""INSERT INTO assignment_subs(assignment_id,student_id,text,submitted_at)
            VALUES(?,?,?,?)""", (aid, s["id"], text[:4000], now()))
    except Exception:
        await update.message.reply_text("أرسلت حلاً لهذا الواجب مسبقاً.")
        return
    context.user_data["ps:asub_file"] = aid
    await update.message.reply_text(
        "✅ استلم المدرب حلك.\n📎 إن أردت إرفاق ملف (مستند/صورة) مع الحل أرسله الآن، أو اكتب «تم».")
    ins = student_by_id(a["created_by"]) if a["created_by"] else None
    if ins:
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("📥 عرض الحلول", style="primary", callback_data=f"asgg:{a['id']}")]])
        await notify(context.bot, ins["telegram_id"],
               f"📋 حل جديد لواجب «{a['title']}» من {s['full_name']}", kb)

# ------------------------- مساعد لمحة (محادثة) -------------------------
async def ai_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if AI_BASE and AI_KEY:
        intro = "🤖 أهلاً بك في مساعد لمحة الذكي. خدمة الذكاء الاصطناعي الخارجية مهيأة حالياً."
    else:
        intro = ("🤖 أهلاً بك في مساعد لمحة.\n"
                 "خدمة الذكاء الاصطناعي الخارجية غير مفعّلة حالياً؛ سأستخدم البحث المحلي في محتوى الأكاديمية "
                 "ولا أدّعي أنني متصل بنموذج ذكاء اصطناعي.")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("❌ إنهاء المساعد", style="success", callback_data="aiend")],
                               [InlineKeyboardButton("🏠 القائمة الرئيسية", style="primary", callback_data="aihome")]])
    await update.message.reply_text(
        intro + "\n\nاسأل عن الدورات والمقررات وطريقة التعلم في الأكاديمية.\n"
        "اكتب سؤالك 👇",
        reply_markup=kb)
    return AI_CHAT


async def ai_end_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    await swap(qry, "👋 تم إنهاء جلسة مساعد لمحة. يمكنك العودة إليه متى شئت.", None)
    return ConversationHandler.END


async def ai_home_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    context.user_data.pop("ai_history", None)
    await swap(qry, "🏠 تم إنهاء جلسة المساعد. استخدم القائمة الرئيسية أسفل المحادثة.",
               None)
    return ConversationHandler.END


_AI_DAILY = {}  # telegram_id -> (today, count) — عدّ استهلاك بسيط بلا أي مساس بالتجربة


async def ai_chat_step(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (update.message.text or "").strip()
    if text in CANCEL_WORDS or text in {"إنهاء", "انهاء", "خروج"}:
        await update.message.reply_text("إلى اللقاء! أنا هنا عندما تحتاجني.",
                                        reply_markup=_menu_keyboard_for(update.effective_user.id, get_student(update.effective_user.id)))
        return ConversationHandler.END
    # سقف يومي لكل مستخدم: حماية التكلفة والإساءة معاً
    uid = update.effective_user.id
    try:
        daily_limit = int(get_setting("ai_daily_limit", "40"))
    except ValueError:
        daily_limit = 40
    if daily_limit > 0 and AI_BASE and AI_KEY:
        _t, _c = _AI_DAILY.get(uid, (today(), 0))
        if _t != today():
            _t, _c = today(), 0
        if _c >= daily_limit:
            await update.message.reply_text(
                f"وصلت حد استخدام المساعد الذكي لليوم ({daily_limit} سؤالاً).\n"
                "سيتجدد الحد تلقائياً غداً — أنا في انتظارك.")
            return AI_CHAT
        _AI_DAILY[uid] = (_t, _c + 1)
    await update.message.chat.send_action("typing")
    answer = await asyncio.to_thread(ai_answer, text)
    await send_long(update.message, update.effective_user.id, answer)
    return AI_CHAT
# =====================================================================
#  نظام المدربين + مسارات الإنشاء المشتركة (إضافة دورة/درس/اختبار/واجب/فصل)
# =====================================================================

def _can_manage_course(uid, course_or_id):
    """صلاحية موحدة: المدير يدير الجميع والمدرب يدير دوراته المسندة إليه فقط."""
    course = course_or_id if hasattr(course_or_id, "keys") else course_by_id(int(course_or_id))
    if not course:
        return False
    if is_admin(uid):
        return True
    student = get_student(uid)
    return bool(student and role_of(uid) == "instructor" and
                int(course["instructor_id"] or 0) == int(student["id"]))


def _course_for_lesson(lesson_id):
    return q("SELECT c.* FROM courses c JOIN lessons l ON l.course_id=c.id WHERE l.id=?",
             (int(lesson_id),), "one")


def _begin_content_edit(context, uid, kind, course_id, object_id=None):
    if not _can_manage_course(uid, course_id):
        return False
    context.user_data["lamhah_content_edit"] = {
        "kind": kind, "course_id": int(course_id),
        "object_id": int(object_id) if object_id is not None else None,
        "telegram_id": int(uid)
    }
    return True


async def _content_edit_text(update, context):
    """حفظ النص التالي الذي أرسله المدرب بعد إعادة فحص الملكية."""
    state = context.user_data.get("lamhah_content_edit")
    if not state:
        return False
    uid = update.effective_user.id
    if int(state.get("telegram_id", 0)) != int(uid) or not _can_manage_course(uid, state["course_id"]):
        context.user_data.pop("lamhah_content_edit", None)
        await update.message.reply_text("⛔ انتهت صلاحية التعديل أو لم تعد تملك هذه الدورة.")
        return True
    value = (update.message.text or "").strip()
    if value in CANCEL_WORDS or value == "إلغاء":
        context.user_data.pop("lamhah_content_edit", None)
        await update.message.reply_text("تم إلغاء التعديل.")
        return True
    kind, oid, cid = state["kind"], state.get("object_id"), state["course_id"]
    try:
        if kind == "module_title":
            if len(value) < 2 or len(value) > 120:
                await update.message.reply_text("اكتب عنوان وحدة من حرفين إلى 120 حرفاً.")
                return True
            q("UPDATE course_modules SET title=? WHERE id=? AND course_id=?", (value, oid, cid))
        elif kind == "lesson_title":
            if len(value) < 2 or len(value) > 200:
                await update.message.reply_text("اكتب عنوان درس من حرفين إلى 200 حرف.")
                return True
            q("UPDATE lessons SET title=? WHERE id=? AND course_id=?", (value, oid, cid))
        elif kind == "lesson_content":
            if len(value) > 12000:
                await update.message.reply_text("النص طويل جداً. الحد الأقصى 12000 حرف.")
                return True
            q("UPDATE lessons SET content=? WHERE id=? AND course_id=?", (value, oid, cid))
        elif kind == "course_title":
            if len(value) < 2 or len(value) > 180:
                await update.message.reply_text("اكتب عنوان دورة من حرفين إلى 180 حرفاً.")
                return True
            q("UPDATE courses SET title=? WHERE id=?", (value, cid))
        elif kind == "course_description":
            if len(value) > 5000:
                await update.message.reply_text("الوصف طويل جداً. الحد الأقصى 5000 حرف.")
                return True
            q("UPDATE courses SET description=? WHERE id=?", (value, cid))
        elif kind == "course_goals":
            if len(value) > 3000:
                await update.message.reply_text("الأهداف طويلة جداً. الحد الأقصى 3000 حرف.")
                return True
            q("UPDATE courses SET goals=? WHERE id=?", (value, cid))
        elif kind == "course_hours":
            hours = float(value.replace(",", "."))
            if not 0 <= hours <= 10000:
                raise ValueError
            q("UPDATE courses SET duration_hours=? WHERE id=?", (hours, cid))
        elif kind == "course_price":
            price = float(value.replace(",", "."))
            if not 0 <= price <= 100000000:
                raise ValueError
            q("UPDATE courses SET price=? WHERE id=?", (price, cid))
        elif kind == "module_new":
            if len(value) < 2 or len(value) > 120:
                await update.message.reply_text("اكتب اسم وحدة من حرفين إلى 120 حرفاً.")
                return True
            q("INSERT INTO course_modules(course_id,title,position) VALUES(?,?,?)",
              (cid, value, next_module_position(cid)))
        else:
            await update.message.reply_text("نوع تعديل غير معروف.")
            context.user_data.pop("lamhah_content_edit", None)
            return True
        context.user_data.pop("lamhah_content_edit", None)
        await update.message.reply_text("✅ تم حفظ التعديل بنجاح.")
    except (ValueError, TypeError):
        await update.message.reply_text("القيمة غير صحيحة. أعد إرسال قيمة رقمية صالحة.")
    except Exception:
        log.exception("فشل حفظ تعديل المحتوى")
        await update.message.reply_text("تعذر حفظ التعديل. لم يتم اعتماد تغيير جزئي.")
    return True


def _teachable_courses(uid):
    """الدورات التي يديرها المستخدم (الإدارة تدير الكل)."""
    if is_admin(uid):
        return courses_all()
    s = get_student(uid)
    if not s:
        return []
    return q("SELECT * FROM courses WHERE instructor_id=? ORDER BY id DESC", (s["id"],), "all")


async def ins_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        await update.message.reply_text("⛔ هذه اللوحة للمدربين فقط.")
        return
    s = get_student(uid)
    mine = _teachable_courses(uid)
    n_pending = sum(1 for c in mine if c["approval"] == "pending")
    n_live = sum(1 for c in mine if c["is_published"] and c["approval"] == "approved")
    course_ids = [int(c["id"]) for c in mine]
    n_learners = 0
    n_lessons = 0
    if course_ids:
        marks = ",".join("?" for _ in course_ids)
        n_learners = q(f"SELECT COUNT(DISTINCT student_id) AS c FROM enrollments WHERE status='active' AND course_id IN ({marks})", tuple(course_ids), "one")["c"]
        n_lessons = q(f"SELECT COUNT(*) AS c FROM lessons WHERE course_id IN ({marks})", tuple(course_ids), "one")["c"]
    facts = [elite_stat("برامجك التعليمية", len(mine), "📚"),
             elite_stat("برامج منشورة", n_live, "📢"),
             elite_stat("بانتظار الاعتماد", n_pending, "⏳"),
             elite_stat("المتعلمون", n_learners, "🎓")]
    # V14.8.0 — فخر يستحق العرض (من طلب المالك: «حضّرت أكثر من X طالباً»):
    if n_learners:
        pride = n_learners if n_learners < 10 else (n_learners // 5) * 5
        facts.insert(4, elite_stat("أثرك التعليمي", f"حضّرت أكثر من {pride} طالباً 🌟", "🏆"))
    facts.append(elite_stat("إجمالي الدروس", n_lessons, "📖"))
    await send_branded_panel(
        update.message,
        elite_card("مركز قيادة المدرب", s["full_name"] if s else "مرحباً بك في مساحة المدربين",
                   facts, ["✦ من هنا تدير برامجك التعليمية ومحتواك وطلابك.",
                           "✦ تابع التقييمات والجلسات والمستحقات من الأدوات أدناه."],
                   "نصنع المعرفة معاً — أكاديمية لمحة التعليمية", icon="🧑‍🏫"),
        INSTRUCTOR_KB)


async def ins_courses(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        return
    mine = _teachable_courses(uid)
    if not mine:
        await update.message.reply_text("لا توجد دورات لك بعد. اضغط «✨ دورة جديدة».")
        return
    kb = []
    for c in mine:
        icon = {"approved": "✅", "pending": "⏳", "rejected": "❌"}.get(c["approval"], "•")
        pub = "📢" if c["is_published"] else "🔒"
        kb.append([InlineKeyboardButton(f"{icon}{pub} {c['title'][:34]}",
                                        callback_data=f"icrs:{c['id']}")])
    await lux_screen(
        update,
        elite_card("استوديو البرامج التعليمية", "إدارة دوراتك من مساحة واحدة",
                   [elite_stat("إجمالي البرامج", len(mine), "▤"),
                    elite_stat("معتمدة", sum(1 for c in mine if c["approval"] == "approved"), "◆"),
                    elite_stat("بانتظار الاعتماد", sum(1 for c in mine if c["approval"] == "pending"), "◷")],
                   ["اضغط على اسم البرنامج لفتح أدوات الإدارة والتطوير."],
                   "إبداعك يصنع تجربة التعلم"),
        kb=InlineKeyboardMarkup(kb))


async def icrs_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    course = course_by_id(int(qry.data.split(":")[1]))
    if not course or not can_teach(uid):
        await qry.answer("غير متاح", show_alert=True)
        return
    if not is_admin(uid) and course["instructor_id"] != (get_student(uid) or {"id": 0})["id"]:
        await qry.answer("هذه الدورة ليست لك", show_alert=True)
        return
    viewed_note = f"\n👨‍🏫 المدرب: {instructor_name(course)}"
    kb = [[InlineKeyboardButton("📖 إدارة الوحدات والدروس", style="primary", callback_data=f"ales:{course['id']}")],
          [InlineKeyboardButton("✏️ تعديل عنوان الدورة", style="primary", callback_data=f"icedit:{course['id']}:title"),
           InlineKeyboardButton("📝 تعديل الوصف", style="primary", callback_data=f"icedit:{course['id']}:description")],
          [InlineKeyboardButton("🎯 تعديل الأهداف", style="primary", callback_data=f"icedit:{course['id']}:goals"),
           InlineKeyboardButton("⏱ تعديل الساعات", style="primary", callback_data=f"icedit:{course['id']}:hours")],
          [InlineKeyboardButton("💰 تعديل السعر", style="primary", callback_data=f"icedit:{course['id']}:price")],
          [InlineKeyboardButton("👥 طلاب الدورة", style="primary", callback_data=f"crstu:{course['id']}")],
          [InlineKeyboardButton("🎥 فصول مباشرة", style="primary", callback_data=f"liv:{course['id']}")],
          [InlineKeyboardButton("⭐ التقييمات", style="primary", callback_data=f"insrev:{course['id']}")]]
    if is_admin(uid):
        kb.append([InlineKeyboardButton("🛠 إدارة كاملة (لوحة الإدارة)", style="primary", callback_data=f"acrs:{course['id']}")])
    status = {"approved": "معتمدة ✅", "pending": "بانتظار اعتماد الإدارة ⏳",
              "rejected": "مرفوضة ❌"}.get(course["approval"], course["approval"])
    await swap(qry,
               course_card_text(course) + f"\n\nالحالة: {status}" + (" (منشورة 📢)" if course["is_published"] else " (غير منشورة 🔒)") + viewed_note,
               InlineKeyboardMarkup(kb))


async def icedit_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try:
        _, cid, field = qry.data.split(":", 2)
        cid = int(cid)
    except Exception:
        await qry.answer("طلب تعديل غير صالح", show_alert=True); return
    if not _can_manage_course(qry.from_user.id, cid):
        await qry.answer("لا تملك صلاحية تعديل هذه الدورة", show_alert=True); return
    kinds = {"title":"course_title", "description":"course_description", "goals":"course_goals",
             "hours":"course_hours", "price":"course_price"}
    prompts = {"title":"أرسل العنوان الجديد للدورة:", "description":"أرسل الوصف الجديد:",
               "goals":"أرسل أهداف الدورة الجديدة:", "hours":"أرسل عدد الساعات بالأرقام:",
               "price":"أرسل السعر بالأرقام (0 للمجانية):"}
    if field not in kinds or not _begin_content_edit(context, qry.from_user.id, kinds[field], cid):
        await qry.answer("تعذر بدء التعديل", show_alert=True); return
    await qry.message.reply_text(prompts[field] + "\n\nاكتب «إلغاء» للتراجع.")


async def crstu_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    course = course_by_id(int(qry.data.split(":")[1]))
    if not course or not can_teach(uid):
        await qry.answer("غير متاح", show_alert=True)
        return
    if not is_admin(uid) and course["instructor_id"] != (get_student(uid) or {"id": 0})["id"]:
        await qry.answer("غير مصرح", show_alert=True)
        return
    rows = q("""SELECT s.full_name, s.telegram_id FROM enrollments e
             JOIN students s ON s.id=e.student_id
             WHERE e.course_id=? AND e.status='active' ORDER BY e.id DESC LIMIT 50""",
             (course["id"],), "all")
    lines = [f"👥 طلاب دورة «{course['title']}» ({len(rows)}):", ""]
    for i, r in enumerate(rows, 1):
        sid = q("SELECT id FROM students WHERE telegram_id=?", (r["telegram_id"],), "one")
        pct = course_progress(sid["id"], course["id"])[2] if sid else 0
        lines.append(f"{i}. {r['full_name']} — {pct}%")
    await swap(qry, "\n".join(lines))


async def insrev_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    course = course_by_id(int(qry.data.split(":")[1]))
    if not course or not can_teach(uid) or not _can_manage_course(uid, course["id"]):
        await qry.answer("غير متاح", show_alert=True)
        return
    rows = q("""SELECT r.*, s.full_name FROM reviews r JOIN students s ON s.id=r.student_id
             WHERE r.course_id=? ORDER BY r.id DESC LIMIT 10""", (course["id"],), "all")
    avg, cnt = course_rating(course["id"])
    lines = [f"⭐ تقييمات «{course['title']}»", f"المتوسط: {avg} من 5 ({cnt} تقييم)", ""]
    for r in rows:
        lines.append(f"{'⭐' * r['rating']} {r['full_name']}: {r['comment'] or '—'}")
    await swap(qry, "\n".join(lines))


async def ins_exams(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        return
    mine = {c["id"] for c in _teachable_courses(uid)}
    rows = q("""SELECT e.*, c.title AS ctitle FROM exams e JOIN courses c ON c.id=e.course_id
             ORDER BY e.id DESC""", fetch="all")
    rows = [r for r in rows if r["course_id"] in mine]
    if not rows:
        await update.message.reply_text("لا توجد اختبارات لك. اضغط «✨ إنشاء اختبار».")
        return
    kb = [[InlineKeyboardButton(f"📝 #{r['id']} {r['title'][:28]}", callback_data=f"exi:{r['id']}")]
          for r in rows]
    await lux_screen(update, "📝 اختباراتي:", kb=InlineKeyboardMarkup(kb))


async def ins_assignments(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        return
    mine = {c["id"] for c in _teachable_courses(uid)}
    rows = q("SELECT * FROM assignments ORDER BY id DESC", fetch="all")
    rows = [r for r in rows if r["course_id"] in mine]
    if not rows:
        await lux_screen(
            update,
            elite_card(
                "📋 استوديو الواجبات",
                "مركز واجبات دوراتك — أكاديمية لمحة التعليمية",
                [elite_stat("الواجبات", 0, "📋"),
                 elite_stat("الحالة", "لا واجبات بعد", "◆")],
                ["✦ اضغط «➕ واجب جديد» من لوحتك لإنشاء أول واجب بالأزرار.",
                 "✦ يصل الواجب فوراً لطلاب الدورة بإشعار فاخر.",
                 "✦ تجد حلول الطلاب هنا وقيّمها من نفس البطاقة."],
                "أكاديمية لمحة التعليمية • استوديو الواجبات", icon="📋", footer_icon="👑"),
            kb=None)
        return
    kb = []
    total_subs = 0
    pending_grade = 0
    for a in rows:
        n = q("SELECT COUNT(*) AS c FROM assignment_subs WHERE assignment_id=?", (a["id"],), "one")["c"]
        np = q("SELECT COUNT(*) AS c FROM assignment_subs WHERE assignment_id=? AND grade IS NULL",
               (a["id"],), "one")["c"]
        total_subs += n
        pending_grade += np
        badge = f" · {np} بانتظار تقييمك ✍️" if np else (f" · {n} حل" if n else "")
        kb.append([InlineKeyboardButton(f"📋 {a['title'][:24]}{badge}",
                                        callback_data=f"asgg:{a['id']}")])
    await lux_screen(
        update,
        elite_card(
            "📋 واجباتي",
            "متابعة واجبات دوراتك وتقييم حلول طلابك",
            [elite_stat("الواجبات", len(rows), "📋"),
             elite_stat("الحلول المرسلة", total_subs, "📄"),
             elite_stat("بانتظار التقييم", pending_grade, "✍️")],
            ["اضغط على أي واجب لعرض حلول الطلاب وتقييمها."],
            "أكاديمية لمحة التعليمية • استوديو الواجبات", icon="📋", footer_icon="👑"),
        kb=InlineKeyboardMarkup(kb))


async def asgg_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    a = q("SELECT * FROM assignments WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not a or not can_teach(uid) or not _can_manage_course(uid, a["course_id"]):
        await qry.answer("غير متاح", show_alert=True)
        return
    rows = q("""SELECT sub.*, s.full_name FROM assignment_subs sub
             JOIN students s ON s.id=sub.student_id
             WHERE sub.assignment_id=? ORDER BY sub.id DESC""", (a["id"],), "all")
    if not rows:
        await swap(qry, f"📋 «{a['title']}»: لا توجد حلول بعد.")
        return
    kb = [[InlineKeyboardButton(f"📄 {r['full_name'][:22]}" + (" 📎" if (r["file_id"] or "").strip() else "")
                                + (f" — {fmt_amt(r['grade'])}" if r["grade"] is not None else ""),
                                callback_data=f"asgs:{r['id']}")] for r in rows]
    await swap(qry, f"📋 حلول واجب «{a['title']}» ({len(rows)}):", InlineKeyboardMarkup(kb))


async def asgs_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    sub = q("""SELECT sub.*, s.full_name, a.title AS atitle, a.created_by, a.course_id AS acourse FROM assignment_subs sub
             JOIN students s ON s.id=sub.student_id
             JOIN assignments a ON a.id=sub.assignment_id WHERE sub.id=?""",
            (int(qry.data.split(":")[1]),), "one")
    if not sub or not can_teach(uid) or not _can_manage_course(uid, sub["acourse"]):
        await qry.answer("غير متاح", show_alert=True)
        return
    kb = [[InlineKeyboardButton("📝 تقييم الحل", style="primary", callback_data=f"asgrade:{sub['id']}")],
          [InlineKeyboardButton("🔙 الحلول", style="primary", callback_data=f"asgg:{sub['assignment_id']}")]]
    # V14.8.0 — العدالة الكاملة: ملف الحل يصل للمدرب فعلياً (كان البوت يوعد
    # الطالب بأن المدرب سيرى الملف بينما لم يكن هناك أي كود يرسله).
    ftype, fid = (sub["file_type"] or "").strip(), (sub["file_id"] or "").strip()
    file_note = ""
    if fid:
        try:
            cap = f"📎 ملف حل {sub['full_name']} لواجب «{sub['atitle']}»"
            if ftype == "photo":
                await context.bot.send_photo(qry.message.chat_id, fid, caption=cap)
            elif ftype == "video":
                await context.bot.send_video(qry.message.chat_id, fid, caption=cap)
            elif ftype == "audio":
                await context.bot.send_audio(qry.message.chat_id, fid, caption=cap)
            else:
                await context.bot.send_document(qry.message.chat_id, fid, caption=cap)
            file_note = "📎 ملف الحل مرفق في الرسالة أعلاه."
        except Exception as exc:
            log.warning("تعذر إرسال ملف حل واجب %s للمدرب: %s", sub["id"], exc)
            file_note = "⚠️ تعذر إرسال ملف الحل (ربما حُذف من تيليجرام) — الطالب أعاد رفعه إن رغب."
    await swap(qry,
               f"📄 حل {sub['full_name']} لواجب «{sub['atitle']}»\n🕒 {sub['submitted_at']}\n\n"
               f"{sub['text']}\n\n"
               + (file_note + "\n\n" if file_note else "")
               + (f"📊 الدرجة الحالية: {fmt_amt(sub['grade'])}\n💬 {sub['feedback']}"
                  if sub["grade"] is not None else "لم يقيَّم بعد"),
               InlineKeyboardMarkup(kb))


async def asgrade_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    # V15.0.0 — حارس: كان أي حساب يفتح تقييم أي حل ولا يُتحقق من الملكية عند الحفظ
    if not can_teach(qry.from_user.id):
        await qry.answer("للمدربين والإدارة فقط", show_alert=True)
        return
    context.user_data["ps:grade"] = int(qry.data.split(":")[1])
    await qry.message.reply_text("📝 أرسل الدرجة والتعليق في سطر واحد:\nمثال: 85 عمل ممتاز، انتبه للتنسيق")


async def ps_grade(update, context, sub_id):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:grade", None)
    sub = q("SELECT * FROM assignment_subs WHERE id=?", (sub_id,), "one")
    if not sub:
        await update.message.reply_text("الحل غير موجود.")
        return
    parts = text.split(None, 1)
    try:
        grade = float(parts[0].replace(",", "."))
        if grade < 0 or grade > 100:
            raise ValueError
    except ValueError:
        await update.message.reply_text("ابدأ الرسالة بالدرجة (0-100) ثم التعليق. حاول مجدداً من زر التقييم.")
        return
    feedback = parts[1] if len(parts) > 1 else ""
    q("UPDATE assignment_subs SET grade=?, feedback=?, graded_at=? WHERE id=?",
      (grade, feedback[:800], now(), sub_id))
    a = q("SELECT title, course_id FROM assignments WHERE id=?", (sub["assignment_id"],), "one")
    if not a or not _can_manage_course(update.effective_user.id, a["course_id"]):
        await update.message.reply_text("⛔ لا تملك صلاحية تقييم هذا الحل.")
        return
    st = student_by_id(sub["student_id"])
    await update.message.reply_text("✅ حُفظ التقييم وأُبلغ الطالب.")
    if st:
        await notify(context.bot, st["telegram_id"],
               f"📊 تم تقييم حل واجب «{a['title'] if a else ''}»\nالدرجة: {fmt_amt(grade)}\n💬 {feedback or '—'}")


async def ins_lives(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        return
    mine = {c["id"] for c in _teachable_courses(uid)}
    rows = q("SELECT l.*, c.title AS ctitle FROM live_classes l JOIN courses c ON c.id=l.course_id ORDER BY l.id DESC",
             fetch="all")
    rows = [r for r in rows if r["course_id"] in mine]
    if not rows:
        await update.message.reply_text("🎥 لا توجد فصول مباشرة. اضغط «➕ فصل مباشر» لجدولة محاضرة.")
        return
    lines = ["🎥 استوديو الفصول المباشرة", "━━━━━━━━━━━━━━━━━━",
             "الفصل المباشر = موعد المحاضرة ورابط دخول القاعة (Zoom / Meet).\n"
             "فتح الحضور = تسجيل إثبات حضور الطلاب بكود مؤقت؛ يفيد في متابعة الالتزام وتقارير وشهادات الحضور، ولا يفتح رابط القاعة.", ""]
    kb=[]
    for r in rows[:15]:
        lines.append(f"🎬 {r['ctitle']} · {r['title']}\n🕒 {r['starts_at'] or 'لم يحدد الموعد'}\n🔗 {r['link']}")
        kb.append([InlineKeyboardButton(f"🗓 فتح حضور: {r['title'][:24]}", style="success",callback_data=f"attlive:{r['id']}")])
    await lux_screen(update, "\n\n".join(lines), kb=InlineKeyboardMarkup(kb) if kb else None)


async def ins_attend_open(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        await update.message.reply_text("⛔ افتتاح الحضور للمدربين والإدارة فقط.")
        return
    mine = _teachable_courses(uid)
    if not mine:
        await update.message.reply_text("أضف دورة أولاً.")
        return
    kb = [[InlineKeyboardButton(f"🗓 {c['title'][:34]}", style="primary", callback_data=f"attc:{c['id']}")] for c in mine[:20]]
    await update.message.reply_text("🗓 مركز تسجيل الحضور\n\nفتح الحضور ينشئ كوداً مؤقتاً للطلاب لتأكيد وجودهم في المحاضرة. يسجل النظام الحضور في سجل الدورة ويستخدمه في تقارير الالتزام وشهادات الحضور.\n\nملاحظة: هذا لا يفتح قاعة Zoom/Meet؛ رابط القاعة موجود داخل «الفصول المباشرة».\n\nاختر الدورة:", reply_markup=InlineKeyboardMarkup(kb))


async def attc_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    course = course_by_id(int(qry.data.split(":")[1]))
    if not course or not can_teach(uid) or not _can_manage_course(uid, course["id"]):
        await qry.answer("غير متاح", show_alert=True)
        return
    code = str(random.randint(100000, 999999))
    q("""INSERT INTO attendance_sessions(course_id,code,opened_by,opened_at,expires_at,active)
        VALUES(?,?,?,?,?,1)""",
      (course["id"], code, uid, now(),
       (datetime.now() + timedelta(minutes=45)).strftime(TS_FMT)))
    old = q("""SELECT s.id FROM attendance_sessions s WHERE s.active=1 AND s.course_id=? AND s.code<>?
             AND s.opened_by=?""", (course["id"], code, uid), "all")
    for o in old:
        q("UPDATE attendance_sessions SET active=0 WHERE id=?", (o["id"],))
    n = q("SELECT COUNT(*) AS c FROM enrollments WHERE course_id=? AND status='active'",
          (course["id"],), "one")["c"]
    await swap(qry,
               f"🗓 فُتحت جلسة حضور لدورة «{course['title']}»\n\n"
               f"🔑 كود الحضور: {code}\n⏳ صالح حتى: {(datetime.now() + timedelta(minutes=45)).strftime('%H:%M')}\n"
               f"👥 الطلاب المسجلون: {n}\n\n"
               "شارك الكود مع الطلاب الحاضرين؛ يسجلون حضورهم عبر زر «🗓 سجل الحضور».")


async def attlive_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry=update.callback_query; await qry.answer()
    uid=qry.from_user.id
    try: live=q("SELECT * FROM live_classes WHERE id=?",(int(qry.data.split(":")[1]),),"one")
    except Exception: live=None
    if not live or not can_teach(uid) or (not is_admin(uid) and live["course_id"] not in {c["id"] for c in _teachable_courses(uid)}):
        await qry.answer("هذا الفصل ليس ضمن صلاحياتك.",show_alert=True); return
    course=course_by_id(live["course_id"])
    code=str(random.randint(100000,999999)); expiry=(datetime.now()+timedelta(minutes=60)).strftime(TS_FMT)
    sid=q("INSERT INTO attendance_sessions(course_id,code,opened_by,opened_at,expires_at,active,live_class_id) VALUES(?,?,?,?,?,1,?)",
          (live["course_id"],code,uid,now(),expiry,live["id"]))
    q("UPDATE attendance_sessions SET active=0 WHERE course_id=? AND id<>? AND active=1 AND opened_by=?",(live["course_id"],sid,uid))
    students=q("SELECT s.telegram_id FROM enrollments e JOIN students s ON s.id=e.student_id WHERE e.course_id=? AND e.status='active' AND s.role='student'",(live["course_id"],),"all")
    for st in students:
        await notify(context.bot,st["telegram_id"],f"🗓 بدأ تسجيل الحضور لمحاضرة «{live['title']}» في دورة «{course['title'] if course else ''}».\n🔑 كود الحضور: {code}\n⏳ صالح لمدة 60 دقيقة. افتح زر الحضور في الأكاديمية وأدخل الكود.")
    await swap(qry,f"✅ تم فتح حضور المحاضرة «{live['title']}».\n🔑 الكود: {code}\n⏳ الصلاحية: 60 دقيقة\n📨 تم إرسال الكود إلى الطلاب المسجلين.")

async def attrep_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    # V15.0.0 — حارس: كان تقرير الحضور بأسماء الطلاب وكود الجلسة متاحاً لأي زائر مزيف
    if not (is_admin(qry.from_user.id) or can_teach(qry.from_user.id)):
        await qry.answer("للمدربين والإدارة فقط", show_alert=True)
        return
    sess = q("SELECT * FROM attendance_sessions WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not sess:
        return
    if not is_admin(qry.from_user.id) and not _can_manage_course(qry.from_user.id, sess["course_id"]):
        await qry.answer("تقرير جلسة ليست لدورتك", show_alert=True)
        return
    course = course_by_id(sess["course_id"])
    rows = q("""SELECT s.full_name, a.date FROM attendance a JOIN students s ON s.id=a.student_id
             WHERE a.session_id=? ORDER BY a.id""", (sess["id"],), "all")
    lines = [f"🗓 حضور جلسة «{course['title'] if course else sess['course_id']}»",
             f"🕒 فُتحت: {sess['opened_at']} | الكود: {sess['code']}", ""]
    lines += [f"✅ {r['full_name']} — {r['date']}" for r in rows] or ["لا أحد سجّل بعد."]
    await swap(qry, "\n".join(lines))


async def ins_students(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        return
    mine = {c["id"]: c for c in _teachable_courses(uid)}
    rows = q("""SELECT e.student_id, e.course_id FROM enrollments e WHERE e.status='active'""",
             fetch="all")
    rows = [r for r in rows if r["course_id"] in mine]
    if not rows:
        await update.message.reply_text("لا يوجد طلاب مسجلون في دوراتك بعد.")
        return
    lines = ["👥 طلاب دوراتك:", ""]
    by_course = {}
    for r in rows:
        by_course.setdefault(r["course_id"], []).append(r["student_id"])
    for cid, sids in list(by_course.items())[:10]:
        c = mine[cid]
        lines.append(f"📚 {c['title']} ({len(sids)} طالب):")
        for sid in sids[:10]:
            s = student_by_id(sid)
            pct = course_progress(sid, cid)[2]
            lines.append(f"   • {s['full_name'] if s else '؟'} — {pct}%")
    await lux_screen(update, "\n".join(lines[:80]))


async def ins_ratings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        return
    mine = {c["id"] for c in _teachable_courses(uid)}
    rows = q("""SELECT r.*, c.title AS ctitle, s.full_name FROM reviews r
             JOIN courses c ON c.id=r.course_id JOIN students s ON s.id=r.student_id
             ORDER BY r.id DESC LIMIT 20""", fetch="all")
    rows = [r for r in rows if r["course_id"] in mine]
    if not rows:
        await update.message.reply_text("لا توجد تقييمات لدوراتك بعد.")
        return
    lines = ["⭐ آخر تقييمات دوراتك:", ""]
    for r in rows:
        lines.append(f"{'⭐' * r['rating']} [{r['ctitle'][:20]}] {r['full_name']}: {r['comment'] or '—'}")
    await lux_screen(update, "\n".join(lines))

# =====================================================================
#  محادثة إنشاء دورة فاخرة (V14.0.0) — الهوية الحقيقية بلا أي إيموجي
#  * بطاقات خطوات موحدة عبر ui.studio_step_html — نص قليل وفاخر.
#  * إلغاء موحد وخروج أنيق في كل الخطوات، حتى في شاشة التأكيد النهائي.
#  * ضغطة أي زر قائمة داخل المحادثة تخرج بأمان فوري ولا تُبتلع أبداً.
# =====================================================================
CC_CANCEL_KB = ReplyKeyboardMarkup([[KeyboardButton("إلغاء", style="danger")]], resize_keyboard=True, one_time_keyboard=True)


def _role_menu_kb(uid):
    """لوحة الدور الصحيحة لكل حساب — تُستخدم في كل مخارج المحادثات."""
    return ADMIN_KB if is_admin(uid) else _menu_keyboard_for(uid, get_student(uid))


def _cc_guard(update, context):
    """بوابة أمان لكل خطوة نصية: إلغاء فوري، أو خروج أنيق عند الضغط على زر قائمة.
    تعيد (None) للمتابعة الطبيعية، أو حالة محادثة للإنهاء."""
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return "cancel"
    if t in LUX_MENU_PRESS_TEXTS:
        return "menu"
    return None


async def _cc_guard_exit(update, context, mode):
    """الخروج الموحد من محادثة الإنشاء: تفريغ الجلسة كاملاً مع لوحة الدور الصحيحة."""
    uid = update.effective_user.id
    context.user_data.pop("cc", None)
    kb = ADMIN_KB if is_admin(uid) else _menu_keyboard_for(uid, get_student(uid))
    text = ("تم إلغاء إنشاء الدورة — لم يُحفظ شيء.\nكيف أخدمك؟" if mode == "cancel"
            else "خرجت من محادثة إنشاء الدورة بأمان — لم يُحفظ شيء.\nاضغط الزر من جديد متى أردت البدء.")
    await update.message.reply_text(text, reply_markup=kb)
    return ConversationHandler.END


async def cc_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        await update.message.reply_text("إنشاء الدورات للمدربين المعتمدين والإدارة. قدّم طلبك من «حسابي».",
                                        reply_markup=_role_menu_kb(uid))
        return ConversationHandler.END
    try:
        await update.message.delete()  # ضغطة الزر تختفي فوراً (انتقال نظيف)
    except Exception:
        pass
    clear_pseudo(context)
    context.user_data["cc"] = {"by": "admin" if is_admin(uid) else "instructor"}
    who = "الإدارة" if is_admin(uid) else "المدرب"
    await update.message.reply_text(
        ui.studio_step_html("استوديو إنشاء دورة جديدة",
            [f"<html><i>جلسة {who} · الخطوة ١ من ٦</i>",
             "",
             "اكتب الآن اسم الدورة.",
             "مثال: أساسيات التصميم الجرافيكي الاحترافي"],
            footer="اكتب «إلغاء» أو اضغط زر الإلغاء في أي لحظة"),
        reply_markup=CC_CANCEL_KB, parse_mode=ParseMode.HTML)
    return C_TITLE


async def cc_title(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = _cc_guard(update, context)
    if mode:
        return await _cc_guard_exit(update, context, mode)
    d = context.user_data.get("cc") or {}
    title = (update.message.text or "").strip()
    if len(title) < 3:
        await update.message.reply_text(
            "الاسم قصير جداً — اكتب اسماً أوضح للدورة (٣ أحرف على الأقل):",
            reply_markup=CC_CANCEL_KB)
        return C_TITLE
    d["title"] = title[:150]
    context.user_data["cc"] = d
    await update.message.reply_text(
        ui.studio_step_html("الخطوة ٢ من ٦ — الوصف",
            [f"<html>✓ الاسم: <b>{ui.esc(title[:80])}</b>",
             "",
             "اكتب وصفاً مختصراً يوضح فائدة الدورة،",
             "أو اضغط التخطي بالأسفل."],
            footer="اكتب «إلغاء» في أي لحظة للخروج"),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("تخطي الوصف", style="primary", callback_data="ccdesc:skip")],
                                           [InlineKeyboardButton("إلغاء الإنشاء", style="danger", callback_data="cccancel")]]),
        parse_mode=ParseMode.HTML)
    return C_DESC


async def cc_desc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = _cc_guard(update, context)
    if mode:
        return await _cc_guard_exit(update, context, mode)
    d = (update.message.text or "").strip()
    context.user_data["cc"]["description"] = "" if d in {"-", "تخطي"} else d[:3000]
    await update.message.reply_text(
        ui.studio_step_html("الخطوة ٣ من ٦ — الأهداف",
            ["اكتب أهداف الدورة — هدف واحد في كل سطر،",
             "أو اضغط التخطي بالأسفل.",
             "مثال: إتقان أدوات التصميم الحديثة"],
            footer="اكتب «إلغاء» في أي لحظة للخروج"),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("تخطي الأهداف", style="primary", callback_data="ccgoals:skip")],
                                           [InlineKeyboardButton("إلغاء الإنشاء", style="danger", callback_data="cccancel")]]),
        parse_mode=ParseMode.HTML)
    return C_GOALS


async def cc_desc_skip_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    d = context.user_data.get("cc")
    if not d:
        await qry.message.reply_text("انتهت جلسة إنشاء الدورة. ابدأ من جديد.")
        return ConversationHandler.END
    d["description"] = ""
    await qry.message.reply_text(
        ui.studio_step_html("الخطوة ٣ من ٦ — الأهداف",
            ["اكتب أهداف الدورة — هدف واحد في كل سطر، أو اضغط التخطي."],
            footer="اكتب «إلغاء» في أي لحظة للخروج"),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("تخطي الأهداف", style="primary", callback_data="ccgoals:skip")],
                                           [InlineKeyboardButton("إلغاء الإنشاء", style="danger", callback_data="cccancel")]]),
        parse_mode=ParseMode.HTML)
    return C_GOALS


async def _cc_ask_level(target):
    kb = ReplyKeyboardMarkup([[KeyboardButton("مبتدئ", style="primary"), KeyboardButton("متوسط", style="primary"), KeyboardButton("متقدم", style="primary")], [KeyboardButton("إلغاء", style="danger")]],
                             resize_keyboard=True, one_time_keyboard=True)
    await target.reply_text(ui.studio_step_html("الخطوة ٥ من ٦ — المستوى",
        ["اختر مستوى الدورة المناسب لجمهورها:"]),
        reply_markup=kb, parse_mode=ParseMode.HTML)


async def cc_price_choice_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    d = context.user_data.get("cc")
    if not d:
        await qry.message.reply_text("انتهت جلسة إنشاء الدورة. ابدأ من جديد.")
        return ConversationHandler.END
    choice = qry.data.split(":", 1)[1]
    if choice == "free":
        d["price"] = 0
        await qry.message.reply_text("تم اختيار دورة مجانية.")
        await _cc_ask_level(qry.message)
        return C_LEVEL
    if choice == "paid":
        await qry.message.reply_text(
            ui.studio_step_html("الخطوة ٤ من ٦ — السعر",
                [f"أرسل قيمة الدورة بعملة التسعير ({currency_display(pricing_currency())}):"],
                footer="اكتب «إلغاء» في أي لحظة للخروج"),
            reply_markup=CC_CANCEL_KB, parse_mode=ParseMode.HTML)
        return C_PRICE
    return C_PRICE


def _cc_ask_price(target):
    return target.reply_text(
        ui.studio_step_html("الخطوة ٤ من ٦ — التسعير",
            ["كيف تريد تسعير هذه الدورة؟"],
            footer="اكتب «إلغاء» في أي لحظة للخروج"),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("دورة مجانية", style="primary", callback_data="ccprice:free")],
            [InlineKeyboardButton("دورة مدفوعة", style="primary", callback_data="ccprice:paid")],
            [InlineKeyboardButton("إلغاء الإنشاء", style="danger", callback_data="cccancel")],
        ]), parse_mode=ParseMode.HTML)


async def cc_goals_skip_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    d = context.user_data.get("cc")
    if not d:
        await qry.message.reply_text("انتهت جلسة إنشاء الدورة. ابدأ من جديد.")
        return ConversationHandler.END
    d["goals"] = ""
    await _cc_ask_price(qry.message)
    return C_PRICE


async def cc_goals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = _cc_guard(update, context)
    if mode:
        return await _cc_guard_exit(update, context, mode)
    g = (update.message.text or "").strip()
    context.user_data["cc"]["goals"] = "" if g == "-" else g[:3000]
    await _cc_ask_price(update.message)
    return C_PRICE


async def cc_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = _cc_guard(update, context)
    if mode:
        return await _cc_guard_exit(update, context, mode)
    raw = (update.message.text or "").strip().replace(",", ".")
    try:
        price = float(raw)
        if not math.isfinite(price) or price < 0 or price > 100000000:
            raise ValueError
    except ValueError:
        await update.message.reply_text("أرسل سعراً صحيحاً موجباً، أو 0 للدورة المجانية:",
                                        reply_markup=CC_CANCEL_KB)
        return C_PRICE
    context.user_data["cc"]["price"] = price
    await _cc_ask_level(update.message)
    return C_LEVEL


async def cc_level(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return await _cc_guard_exit(update, context, "cancel")
    if t in LUX_MENU_PRESS_TEXTS:
        return await _cc_guard_exit(update, context, "menu")
    level = {"مبتدئ": "beginner", "متوسط": "intermediate", "متقدم": "advanced"}.get(t)
    if not level:
        await update.message.reply_text("اختر المستوى من الأزرار (مبتدئ/متوسط/متقدم):")
        return C_LEVEL
    context.user_data["cc"]["level"] = level
    await update.message.reply_text(
        ui.studio_step_html("الخطوة ٦ من ٦ — الغلاف",
            ["أرسل صورة غلاف للدورة (تبدو فاخرة في كتالوج الطلاب)،",
             "أو تخطَّ الخطوة بالأسفل."],
            footer="اكتب «إلغاء» في أي لحظة للخروج"),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("تخطي الغلاف", style="primary", callback_data="cccover:skip")],
            [InlineKeyboardButton("إلغاء الإنشاء", style="danger", callback_data="cccancel")],
        ]), parse_mode=ParseMode.HTML)
    return C_COVER


async def cc_cover_skip_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    return await _cc_preview(update, context)


async def cc_cover_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.photo:
        context.user_data["cc"]["cover_file_id"] = update.message.photo[-1].file_id
    return await _cc_preview(update, context)


async def cc_cover_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return await _cc_guard_exit(update, context, "cancel")
    if t in LUX_MENU_PRESS_TEXTS:
        return await _cc_guard_exit(update, context, "menu")
    return await _cc_preview(update, context)


async def cc_confirm_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """حارس شاشة التأكيد: نص غير متوقع أو زر قائمة أو إلغاء = خروج نظيف
    يفرغ الجلسة كاملة — لا يبقى زر «حفظ» قادراً على الإنشاء بعد الإلغاء."""
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS or t in LUX_MENU_PRESS_TEXTS:
        return await _cc_guard_exit(update, context,
                                    "cancel" if t in CANCEL_WORDS else "menu")
    await update.message.reply_text(
        "لإنهاء المحادثة اكتب «إلغاء»، أو أكمل الحفظ من أزرار المعاينة بالأعلى.",
        reply_markup=CC_CANCEL_KB)
    return C_CONFIRM


async def _cc_preview(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معاينة فاخرة للدورة كما ستظهر للطلاب قبل الحفظ + خيار النشر أو المسودة.
    (الحماية المزدوجة: كل مفاتيح الحقول مكتملة — لا انهيار KeyError بعد اليوم)."""
    d = context.user_data.get("cc")
    target = update.message or (update.callback_query.message if update.callback_query else None)
    if not d or target is None:
        if target:
            await target.reply_text("انتهت جلسة الإنشاء، ابدأ من جديد.")
        return ConversationHandler.END
    preview_course = {
        "id": 0, "title": d.get("title", ""), "description": d.get("description", ""),
        "goals": d.get("goals", ""), "level": d.get("level", "beginner"),
        "price": d.get("price", 0), "duration_hours": d.get("duration_hours", 0),
        "sub_tier": None, "cover_file_id": d.get("cover_file_id"), "is_published": 1,
        # المفاتيح التي كانت ناقصة وكانت سبب توقف إنشاء الدورات نهائياً:
        "instructor_id": None, "seats": 0, "reg_from": "", "reg_to": "", "archived": 0,
    }
    kb = [[InlineKeyboardButton("حفظ ونشر الآن", style="success", callback_data="ccfin:save")]]
    if is_admin(update.effective_user.id):
        kb.append([InlineKeyboardButton("حفظ كمسودة (غير منشورة)", style="success", callback_data="ccfin:draft")])
    kb.append([InlineKeyboardButton("إلغاء", style="danger", callback_data="cccancel")])
    try:
        ctx = dict(_course_ctx(preview_course))
        if d.get("by") == "instructor":
            ctx["instructor"] = "أنت (المدرب)"
        html = ui.course_card_html(preview_course, ctx)
        body = f"<b>معاينة الدورة</b> — هكذا ستظهر للطلاب:\n\n{html}"
        mode = ParseMode.HTML
    except Exception as exc:
        # حماية نهائية: المعاينة لا تُوقف الإنشاء أبداً مهما حدث
        log.warning("تعذر بناء معاينة الدورة: %s", exc)
        goals = "\n".join(f"✓ {g.strip()}" for g in (d.get("goals") or "").splitlines() if g.strip()) or "—"
        body = ("<b>معاينة الدورة</b>\n\n"
                f"<b>{ui.esc(d.get('title', ''))}</b>\n"
                f"◆ المستوى: {LEVELS.get(d.get('level', 'beginner'), 'مبتدئ')}\n"
                f"◇ الاستثمار: {'مجانية' if not d.get('price') else money(d.get('price', 0))}\n\n"
                f"<b>الوصف:</b>\n{ui.esc(d.get('description', '') or '—')}\n\n"
                f"<b>الأهداف:</b>\n{ui.esc(goals)}")
        mode = ParseMode.HTML
    await target.reply_text(body, reply_markup=InlineKeyboardMarkup(kb), parse_mode=mode)
    return C_CONFIRM


async def cc_cancel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إلغاء فوري من أزرار المحادثة نفسها — خروج نظيف في أي خطوة."""
    qry = update.callback_query
    await qry.answer()
    context.user_data.pop("cc", None)
    uid = update.effective_user.id
    kb = _role_menu_kb(uid)
    try:
        await qry.message.delete()
    except Exception:
        pass
    await qry.message.reply_text("أُلغي إنشاء الدورة — لم يُحفظ شيء.\nكيف أخدمك؟", reply_markup=kb)
    return ConversationHandler.END


async def cc_finish_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """الحفظ النهائي بعد المعاينة: نشر فوري أو مسودة — بنفس قواعد الصلاحيات والاعتماد.
    رسالة الإتمام: هوية نظيفة 100% بلا أي رموز نصية أو إيموجي."""
    qry = update.callback_query
    await qry.answer()
    d = context.user_data.pop("cc", None)
    if not d:
        await qry.message.reply_text("انتهت جلسة الإنشاء، ابدأ من جديد.")
        return ConversationHandler.END
    uid = update.effective_user.id
    by = d.get("by", "admin" if is_admin(uid) else "instructor")
    mode = qry.data.split(":", 1)[1]
    s = get_student(uid)
    instructor_id = None if by == "admin" else (s["id"] if s else None)
    trainer_setting = q("SELECT auto_approve_courses FROM instructor_settings WHERE instructor_id=?",
                         (instructor_id,), "one") if instructor_id else None
    trainer_auto = bool(trainer_setting and trainer_setting["auto_approve_courses"])
    if mode == "draft" and by == "admin":
        is_pub, approval = 0, "approved"
    else:
        is_pub = 1 if (by == "admin" or trainer_auto) else 0
        approval = "approved" if (by == "admin" or trainer_auto) else "pending"
    try:
        cid = q("""INSERT INTO courses(title,description,created_at,price,is_published,cover_file_id,
            goals,level,start_date,end_date,duration_hours,instructor_id,approval)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (d["title"], d.get("description", ""), now(), d.get("price", 0), is_pub,
                 d.get("cover_file_id"), d.get("goals", ""), d.get("level", "beginner"),
                 d.get("start_date", ""), d.get("end_date", ""), d.get("duration_hours", 0),
                 instructor_id, approval))
    except Exception as exc:
        log.error("فشل حفظ الدورة: %s", exc)
        context.user_data["cc"] = d  # نحفظ الجلسة حتى لا يفقد المستخدم مدخلاته
        kb_retry = InlineKeyboardMarkup([[InlineKeyboardButton("إعادة محاولة الحفظ", style="success", callback_data="ccfin:" + mode)],
                                         [InlineKeyboardButton("إلغاء", style="danger", callback_data="cccancel")]])
        await qry.message.reply_text(
            "تعذر حفظ الدورة مؤقتاً (مشكلة اتصال بالقاعدة).\nمدخلاتك محفوظة — اضغط إعادة المحاولة:",
            reply_markup=kb_retry)
        return C_CONFIRM
    kb = ADMIN_KB if by == "admin" else INSTRUCTOR_KB
    state_txt = ("✅ الحالة: منشورة ومتاحة للطلاب فوراً." if is_pub
                 else "🗂 الحالة: محفوظة كمسودة — انشرها من إدارة الدورات عند الجاهزية.")
    n_goals = len([g for g in (d.get("goals") or "").splitlines() if g.strip()])
    panel = elite_card("تم إنشاء الدورة بنجاح", "استوديو الدورات — أكاديمية لمحة",
                       [elite_stat("الاسم", d["title"], "🎓"),
                        elite_stat("المستوى", LEVELS.get(d.get("level", "beginner"), "مبتدئ"), "🎯"),
                        elite_stat("التسعير", "مجانية" if not d.get("price") else money(d.get("price", 0)), "💎"),
                        elite_stat("الأهداف", f"{n_goals} هدف", "✨")],
                       [state_txt,
                        "📖 افتح «إدارة الدورات» ثم «استوديو المحتوى» لإضافة الوحدات والدروس الآن."],
                       "أكاديمية لمحة التعليمية • استوديو الدورات", icon="🎉", footer_icon="👑")
    try:
        await send_branded_panel(qry.message, panel, kb)
    except Exception:
        await qry.message.reply_text(panel, reply_markup=kb, parse_mode=ParseMode.HTML)
    course = course_by_id(cid)
    if by != "admin" and not trainer_auto:
        kb2 = InlineKeyboardMarkup([[InlineKeyboardButton("✅ اعتماد ونشر", style="success", callback_data=f"cappr:{cid}:ok"),
                                     InlineKeyboardButton("❌ رفض", style="danger", callback_data=f"cappr:{cid}:no")]])
        # V14.5.0: بطاقة اعتماد ملكية نظيفة — صفر رموز برمجية مهما كان عنوان الدورة
        note = elite_card(
            "دورة جديدة بانتظار الاعتماد",
            "استوديو الاعتماد — أكاديمية لمحة التعليمية",
            [elite_stat("المدرب", (s["full_name"] if s else str(uid)), "🧑‍🏫"),
             elite_stat("الدورة", course["title"][:80] if course else f"#{cid}", "📚"),
             elite_stat("التسعير", "مجانية" if not course["price"] else money(course["price"]), "💎"),
             elite_stat("الدروس", f"{lessons_count(cid)} درس", "📖")],
            ["✦ راجع البرنامج ثم اختر القرار من الأزرار أدناه.",
             "✦ الاعتماد ينشر الدورة فوراً لطلاب الأكاديمية."],
            "أكاديمية لمحة التعليمية • اعتماد الدورات", icon="⏳", footer_icon="👑")
        await notify_admins(context.bot, note, kb2)
    elif by != "admin" and trainer_auto and s:
        await notify_staff(context.bot, f"نشر تلقائي لدورة جديدة للمدرب {s['full_name']}: {d['title']}", key="courses")
    return ConversationHandler.END


async def _cc_create(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """مسار الحفظ القديم — يمر الآن عبر المعاينة أولاً (سلوك موحد لكل المسارات)."""
    return await _cc_preview(update, context)


# =====================================================================
#  محادثة إضافة درس (مع الوحدات/الفصول) — V14.0.0 هوية فاخرة بلا إيموجي
#  * إلغاء موحد بالكتابة أو الأزرار في كل الخطوات — لا يُحفظ «إلغاء» كبيانات أبداً.
#  * دخول مباشر من زر «إضافة درس لهذه الوحدة» في استوديو المحتوى (laquick:).
#  * ضغطة أي زر قائمة داخل المحادثة = خروج آمن فوري ولا تُبتلع أبداً.
# =====================================================================
LA_CANCEL_KB = ReplyKeyboardMarkup([[KeyboardButton("إلغاء", style="danger")]], resize_keyboard=True)
LA_FINISH_KB = ReplyKeyboardMarkup([[KeyboardButton("إنهاء وإضافة الدرس", style="success")], [KeyboardButton("إلغاء", style="danger")]], resize_keyboard=True)


def _la_guard(update, context):
    """بوابة موحدة لكل خطوات الدروس: إلغاء أو زر قائمة = خروج نظيف."""
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return "cancel"
    if t in LUX_MENU_PRESS_TEXTS:
        return "menu"
    return None


async def _la_guard_exit(update, context, mode):
    """الخروج الموحد من محادثة الدروس: تفريغ الجلسة مع لوحة الدور الصحيحة."""
    uid = update.effective_user.id
    context.user_data.pop("la", None)
    text = ("تم إلغاء إضافة الدروس — لم يُحفظ شيء.\nكيف أخدمك؟" if mode == "cancel"
            else "خرجت من محادثة إضافة الدروس بأمان — لم يُحفظ شيء.\nاضغط الزر من جديد متى أردت البدء.")
    await update.message.reply_text(text, reply_markup=_role_menu_kb(uid))
    return ConversationHandler.END


async def _la_show_modules(target, cid):
    course = course_by_id(cid)
    if not course:
        await target.reply_text("الدورة غير موجودة. ابدأ إضافة الدرس من جديد.")
        return
    mods = modules_of(cid)
    kb = [[InlineKeyboardButton(f"▤ {m['title'][:34]}", style="primary", callback_data=f"la:module:{m['id']}")]
          for m in mods[:40]]
    kb.append([InlineKeyboardButton("إنشاء وحدة جديدة", style="primary", callback_data="la:module:new")])
    kb.append([InlineKeyboardButton("إضافة الدرس دون وحدة", style="primary", callback_data="la:module:none")])
    await elite_reply(target,
        elite_card("استوديو المحتوى", "إضافة درس جديد",
                   [elite_stat("الدورة", course["title"], "◆")],
                   ["اختر الوحدة التي سيضاف إليها الدرس:"],
                   "أكاديمية لمحة التعليمية • استوديو المحتوى"),
        reply_markup=InlineKeyboardMarkup(kb))


async def la_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        await update.message.reply_text("إضافة الدروس للمدربين المعتمدين والإدارة.",
                                        reply_markup=_role_menu_kb(uid))
        return ConversationHandler.END
    try:
        await update.message.delete()  # ضغطة الزر تختفي فوراً
    except Exception:
        pass
    clear_pseudo(context)
    mine = _teachable_courses(uid)
    if not mine:
        await update.message.reply_text("أضف دورة أولاً.", reply_markup=_role_menu_kb(uid))
        return ConversationHandler.END
    context.user_data["la"] = {"assets": [], "content_parts": []}
    kb = [[InlineKeyboardButton(f"{c['title'][:38]}", callback_data=f"la:course:{c['id']}")]
          for c in mine[:30]]
    await elite_reply(update.message,
        elite_card("استوديو إنشاء الدروس", "اختر الدورة أولاً", [],
                   ["اختر الدورة التي تريد إضافة الدرس إليها:",
                    "اكتب «إلغاء» في أي لحظة للخروج."],
                   "أكاديمية لمحة التعليمية • استوديو المحتوى"),
        reply_markup=InlineKeyboardMarkup(kb))
    return L_COURSE


async def la_start_module_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """دخول مباشر: «إضافة درس لهذه الوحدة» من استوديو المحتوى (laquick:<cid>:<mid>)."""
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    try:
        _, cid, mid = qry.data.split(":")
        cid, mid = int(cid), int(mid)
    except Exception:
        return
    course = course_by_id(cid)
    if not course or not _can_manage_course(uid, course):
        await qry.answer("لا تملك صلاحية هذه الدورة", show_alert=True)
        return
    clear_pseudo(context)
    context.user_data["la"] = {"course_id": cid, "module_id": mid if mid else None,
                               "assets": [], "content_parts": []}
    label = "دروس بلا وحدة" if not mid else ""
    if mid:
        mrow = q("SELECT title FROM course_modules WHERE id=? AND course_id=?", (mid, cid), "one")
        label = mrow["title"] if mrow else ""
    await elite_reply(qry.message,
        elite_card("استوديو إنشاء الدروس", "إضافة درس جديد",
                   [elite_stat("الدورة", course["title"], "◆"),
                    elite_stat("الوحدة", label or "دروس بلا وحدة", "▤")],
                   ["اكتب الآن عنوان الدرس.",
                    "اكتب «إلغاء» في أي لحظة للخروج."],
                   "أكاديمية لمحة التعليمية • استوديو المحتوى"),
        reply_markup=LA_CANCEL_KB)
    return L_TITLE


async def la_again_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    cid = context.user_data.get("la_last_course")
    course = course_by_id(cid) if cid else None
    if not can_teach(uid) or not course or (not is_admin(uid) and course["instructor_id"] != (get_student(uid) or {"id": 0})["id"]):
        await update.message.reply_text("اختر «إضافة درس» لبدء جلسة جديدة.",
                                        reply_markup=_role_menu_kb(uid))
        return ConversationHandler.END
    context.user_data["la"] = {"course_id": cid, "assets": [], "content_parts": []}
    await _la_show_modules(update.message, cid)
    return L_MODULE


async def la_course_pick_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try:
        cid = int(qry.data.rsplit(":", 1)[1])
    except (ValueError, IndexError):
        await qry.message.reply_text("تعذر قراءة اختيار الدورة. حاول مرة أخرى.")
        return L_COURSE
    uid = qry.from_user.id
    course = course_by_id(cid)
    if not course or not can_teach(uid):
        await qry.message.reply_text("الدورة غير متاحة أو لا تملك صلاحية إدارتها.")
        return L_COURSE
    if not is_admin(uid) and course["instructor_id"] != (get_student(uid) or {"id": 0})["id"]:
        await qry.message.reply_text("هذه الدورة ليست ضمن دوراتك.")
        return L_COURSE
    context.user_data["la"] = {"course_id": cid, "assets": [], "content_parts": []}
    await _la_show_modules(qry.message, cid)
    return L_MODULE


async def _la_ask_title(target):
    await elite_reply(target,
        elite_card("إعداد الدرس", "عنوان الدرس", [],
                   ["اكتب عنوان الدرس الآن،",
                    "أو اختر من الأزرار: عنوان تلقائي أو عدة دروس دفعة واحدة.",
                    "اكتب «إلغاء» في أي لحظة للخروج."],
                   "أكاديمية لمحة التعليمية • استوديو المحتوى"),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("عنوان تلقائي", style="primary", callback_data="la:title:auto")],
            [InlineKeyboardButton("عدة دروس دفعة واحدة", style="primary", callback_data="la:batch:start")]
        ]))


async def la_batch_titles_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    d = context.user_data.get("la") or {}
    uid = qry.from_user.id
    cid = d.get("course_id")
    course = course_by_id(cid) if cid else None
    if not d or not course or not can_teach(uid) or (not is_admin(uid) and course["instructor_id"] != (get_student(uid) or {"id": 0})["id"]):
        await qry.answer("انتهت الجلسة أو لا تملك صلاحية هذه الدورة", show_alert=True)
        return ConversationHandler.END
    await elite_reply(qry.message,
        elite_card("إضافة عدة دروس دفعة واحدة", "قائمة العناوين", [],
                   ["أرسل عناوين الدروس، كل عنوان في سطر مستقل.",
                    "مثال:",
                    "01 مقدمة الدورة",
                    "02 المفاهيم الأساسية",
                    "03 التطبيق العملي",
                    "سيُنشأ كل عنوان كدرس مستقل بترتيبه ومحتواه الخاص (حتى 30 درساً).",
                    "اكتب «إلغاء» في أي لحظة للخروج."],
                   "أكاديمية لمحة التعليمية • استوديو المحتوى"),
        reply_markup=LA_CANCEL_KB)
    return L_BATCH_TITLES


async def la_batch_titles(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = _la_guard(update, context)
    if mode:
        return await _la_guard_exit(update, context, mode)
    d = context.user_data.get("la") or {}
    if not d:
        await update.message.reply_text("انتهت جلسة إضافة الدروس. ابدأ من جديد.")
        return ConversationHandler.END
    raw = (update.message.text or "").splitlines()
    titles = []
    for line in raw:
        title = re.sub(r"^\s*(?:[-•*]\s*|\d+\s*(?:[.)،\-–—]\s*|[ \t]+))", "", line).strip()
        if title:
            titles.append(title[:200])
    if len(titles) < 2:
        await update.message.reply_text("أرسل عنوانين على الأقل، كل عنوان في سطر مستقل.")
        return L_BATCH_TITLES
    if len(titles) > 30:
        await update.message.reply_text("الحد الأقصى 30 درساً في الدفعة الواحدة. أعد إرسال القائمة بعد تقليلها.")
        return L_BATCH_TITLES
    seen, unique = set(), []
    for title in titles:
        key = title.casefold()
        if key not in seen:
            seen.add(key); unique.append(title)
    if len(unique) < 2:
        await update.message.reply_text("العناوين متكررة. أرسل عنوانين مختلفين على الأقل.")
        return L_BATCH_TITLES
    d["batch_remaining"] = unique[1:]
    d["batch_total"] = len(unique)
    d["batch_index"] = 1
    d["title"] = unique[0]
    d["assets"] = []
    d["content_parts"] = []
    context.user_data["la"] = d
    await elite_reply(update.message,
        elite_card("جاهز للبناء", f"{len(unique)} دروس مستقلة",
                   [elite_stat("الدرس", f"1 من {len(unique)}", "◆"),
                    elite_stat("العنوان", unique[0], "▤")],
                   ["سيُحفظ كل درس منفصلاً مع مرفقاته."],
                   "أكاديمية لمحة التعليمية • استوديو المحتوى"))
    await _la_ask_type(update.message)
    return L_TYPE


async def _la_ask_type(target):
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("فيديو", style="primary", callback_data="la:type:video"),
         InlineKeyboardButton("صوت", style="primary", callback_data="la:type:audio")],
        [InlineKeyboardButton("صور", style="primary", callback_data="la:type:photo"),
         InlineKeyboardButton("PDF", style="primary", callback_data="la:type:pdf")],
        [InlineKeyboardButton("نصوص", style="primary", callback_data="la:type:text")],
    ])
    await elite_reply(target,
        elite_card("نوع محتوى الدرس", "اختر النوع المناسب", [],
                   ["يمكنك إرفاق عدة ملفات من النوع المختار داخل الدرس الواحد،",
                    "ثم الضغط على «إنهاء وإضافة الدرس»."],
                   "أكاديمية لمحة التعليمية • استوديو المحتوى"),
        reply_markup=kb)


async def la_title_auto_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    d = context.user_data.get("la") or {}
    cid = d.get("course_id")
    if not cid or not can_teach(qry.from_user.id):
        await qry.answer("انتهت الجلسة أو لا توجد صلاحية", show_alert=True)
        return ConversationHandler.END
    course = course_by_id(cid)
    if not course or (not is_admin(qry.from_user.id) and course["instructor_id"] != (get_student(qry.from_user.id) or {"id": 0})["id"]):
        await qry.answer("لا تملك صلاحية هذه الدورة", show_alert=True)
        return ConversationHandler.END
    count = q("SELECT COUNT(*) AS c FROM lessons WHERE course_id=?", (cid,), "one")
    d["title"] = f"الدرس {(count['c'] if count else 0) + 1}"
    context.user_data["la"] = d
    await qry.message.reply_text(f"العنوان المقترح: {d['title']}")
    await _la_ask_type(qry.message)
    return L_TYPE


async def la_type_pick_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    d = context.user_data.get("la") or {}
    if not d or not d.get("title") or not can_teach(qry.from_user.id):
        await qry.answer("انتهت جلسة إضافة الدرس. ابدأ من جديد.", show_alert=True)
        return ConversationHandler.END
    mode = qry.data.rsplit(":", 1)[1]
    d["asset_mode"] = mode
    d.setdefault("assets", [])
    d.setdefault("content_parts", [])
    context.user_data["la"] = d
    labels = {"video": "الفيديو", "audio": "الملفات الصوتية", "photo": "الصور", "pdf": "ملفات PDF", "text": "النصوص"}
    prompt = {
        "video": "أرسل الفيديو الأول، ويمكنك إرسال عدة فيديوهات متتابعة.",
        "audio": "أرسل الملف الصوتي الأول، ويمكنك إرسال عدة ملفات صوتية أو رسائل صوتية.",
        "photo": "أرسل الصورة الأولى، ويمكنك إرسال عدة صور متتابعة.",
        "pdf": "أرسل ملف PDF الأول، ويمكنك إرفاق عدة ملفات PDF.",
        "text": "أرسل نص الدرس. يمكنك تقسيمه إلى عدة رسائل نصية.",
    }[mode]
    await elite_reply(qry.message,
        elite_card("محتوى الدرس", labels[mode], [],
                   [prompt,
                    "بعد الانتهاء اضغط «إنهاء وإضافة الدرس» من لوحة المفاتيح.",
                    "اكتب «إلغاء» في أي لحظة للخروج."],
                   "أكاديمية لمحة التعليمية • استوديو المحتوى"),
        reply_markup=LA_FINISH_KB)
    return L_CONTENT


async def la_add_type_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    d = context.user_data.get("la") or {}
    if not d or not d.get("title") or not can_teach(qry.from_user.id):
        await qry.answer("انتهت جلسة الدرس.", show_alert=True)
        return ConversationHandler.END
    await _la_ask_type(qry.message)
    return L_TYPE


async def la_module_pick_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    d = context.user_data.get("la") or {}
    cid = d.get("course_id")
    if not cid:
        await qry.message.reply_text("انتهت جلسة الإضافة. ابدأ من جديد.")
        return ConversationHandler.END
    uid = qry.from_user.id
    course = course_by_id(cid)
    if (not course or not can_teach(uid) or
        (not is_admin(uid) and course["instructor_id"] != (get_student(uid) or {"id": 0})["id"])):
        await qry.message.reply_text("لم تعد تملك صلاحية إدارة هذه الدورة.")
        return ConversationHandler.END
    choice = qry.data.split(":", 2)[2]
    if choice == "new":
        await elite_reply(qry.message,
            elite_card("وحدة جديدة", "اسم الوحدة", [],
                       ["اكتب اسم الوحدة الجديدة:",
                        "اكتب «إلغاء» للخروج دون إنشاء."],
                       "أكاديمية لمحة التعليمية • استوديو المحتوى"),
            reply_markup=LA_CANCEL_KB)
        return L_MODULE_TITLE
    if choice == "none":
        d["module_id"] = None
        await _la_ask_title(qry.message)
        return L_TITLE
    try:
        mid = int(choice)
    except ValueError:
        await qry.message.reply_text("تعذر قراءة اختيار الوحدة. حاول مرة أخرى.")
        return L_MODULE
    mod = q("SELECT id FROM course_modules WHERE id=? AND course_id=?", (mid, cid), "one")
    if not mod:
        await qry.message.reply_text("هذه الوحدة لا تتبع الدورة المختارة.")
        return L_MODULE
    d["module_id"] = mid
    await _la_ask_title(qry.message)
    return L_TITLE


async def la_course(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = _la_guard(update, context)
    if mode:
        return await _la_guard_exit(update, context, mode)
    try:
        cid = int((update.message.text or "").strip())
    except ValueError:
        await update.message.reply_text("أرسل رقم الدورة بالأرقام فقط:")
        return L_COURSE
    course = course_by_id(cid)
    uid = update.effective_user.id
    if not course or (not is_admin(uid) and course["instructor_id"] != (get_student(uid) or {"id": 0})["id"]):
        await update.message.reply_text("رقم الدورة غير موجود أو ليست لك. حاول مجدداً:")
        return L_COURSE
    context.user_data.setdefault("la", {})["course_id"] = cid
    await _la_show_modules(update.message, cid)
    return L_MODULE


async def la_module(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = _la_guard(update, context)
    if mode:
        return await _la_guard_exit(update, context, mode)
    t = (update.message.text or "").strip()
    d = context.user_data.get("la") or {}
    if not d:
        await update.message.reply_text("انتهت الجلسة، ابدأ من «إضافة درس».")
        return ConversationHandler.END
    cid = d["course_id"]
    if t in {"جديد", "جديد."}:
        await update.message.reply_text("اكتب عنوان الوحدة الجديدة:", reply_markup=LA_CANCEL_KB)
        return L_MODULE_TITLE
    if t == "0":
        d["module_id"] = None
        await _la_ask_title(update.message)
        return L_TITLE
    try:
        mid = int(t)
    except ValueError:
        await update.message.reply_text("اختر الوحدة من الأزرار أو أرسل رقمها، أو اكتب «جديد» أو 0:")
        return L_MODULE
    mod = q("SELECT * FROM course_modules WHERE id=? AND course_id=?", (mid, cid), "one")
    if not mod:
        await update.message.reply_text("رقم الوحدة غير موجود لهذه الدورة. حاول مجدداً:")
        return L_MODULE
    d["module_id"] = mid
    await _la_ask_title(update.message)
    return L_TITLE


async def la_module_title(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = _la_guard(update, context)
    if mode:
        return await _la_guard_exit(update, context, mode)
    t = (update.message.text or "").strip()
    d = context.user_data.get("la") or {}
    if not d:
        await update.message.reply_text("انتهت الجلسة، ابدأ من «إضافة درس».")
        return ConversationHandler.END
    if len(t) < 2:
        await update.message.reply_text("عنوان قصير، أعد الكتابة:")
        return L_MODULE_TITLE
    mid = q("INSERT INTO course_modules(course_id,title,position) VALUES(?,?,?)",
            (d["course_id"], t[:120], next_module_position(d["course_id"])))
    d["module_id"] = mid
    context.user_data["la"] = d
    await update.message.reply_text(f"أُنشئت الوحدة «{t}».")
    await _la_ask_title(update.message)
    return L_TITLE


async def la_title(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = _la_guard(update, context)
    if mode:
        return await _la_guard_exit(update, context, mode)
    t = (update.message.text or "").strip()
    d = context.user_data.get("la") or {}
    if not d:
        await update.message.reply_text("انتهت الجلسة، ابدأ من «إضافة درس».")
        return ConversationHandler.END
    if len(t) < 2:
        await update.message.reply_text("عنوان قصير، أعد الكتابة:")
        return L_TITLE
    d["title"] = t[:200]
    context.user_data["la"] = d
    await _la_ask_type(update.message)
    return L_TYPE


async def la_content_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = context.user_data.get("la") or {}
    if not d or d.get("asset_mode") == "text":
        await update.message.reply_text("اختر نوع الدرس أولاً من البطاقات.")
        return L_CONTENT
    msg = update.message
    mode = d.get("asset_mode")
    asset = None
    if mode == "video" and msg.video:
        asset = {"media_type": "video", "file_id": msg.video.file_id,
                 "caption": (msg.caption or "").strip(), "file_name": getattr(msg.video, "file_name", "") or "",
                 "mime_type": getattr(msg.video, "mime_type", "") or ""}
    elif mode == "audio" and (msg.audio or msg.voice):
        obj = msg.audio or msg.voice
        asset = {"media_type": "audio" if msg.audio else "voice", "file_id": obj.file_id,
                 "caption": (msg.caption or "").strip(), "file_name": getattr(obj, "file_name", "") or "",
                 "mime_type": getattr(obj, "mime_type", "") or ""}
    elif mode == "photo" and msg.photo:
        asset = {"media_type": "photo", "file_id": msg.photo[-1].file_id,
                 "caption": (msg.caption or "").strip(), "file_name": "", "mime_type": "image/*"}
    elif mode == "pdf" and msg.document:
        name = getattr(msg.document, "file_name", "") or ""
        mime = getattr(msg.document, "mime_type", "") or ""
        if not (name.lower().endswith(".pdf") or mime.lower() == "application/pdf"):
            await msg.reply_text("هذا الملف ليس PDF. أرسل ملفاً بامتداد .pdf.")
            return L_CONTENT
        asset = {"media_type": "pdf", "file_id": msg.document.file_id,
                 "caption": (msg.caption or "").strip(), "file_name": name, "mime_type": mime}
    if not asset:
        await msg.reply_text("نوع الملف لا يطابق نوع الدرس المختار. أرسل النوع المحدد أعلاه أو اضغط إنهاء.")
        return L_CONTENT
    d.setdefault("assets", []).append(asset)
    if len(d["assets"]) > 30:
        d["assets"].pop()
        await msg.reply_text("وصلت إلى الحد الأقصى 30 مرفقاً للدرس الواحد.")
        return L_CONTENT
    context.user_data["la"] = d
    await elite_reply(msg,
        elite_card("تم استلام المرفق", f"المرفق رقم {len(d['assets'])}", [],
                   ["أرسل مرفقاً آخر، أو أضف نوع محتوى آخر، أو اضغط «إنهاء وإضافة الدرس»."],
                   "أكاديمية لمحة التعليمية • استوديو المحتوى"),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("إضافة نوع محتوى آخر", style="primary", callback_data="la:addtype")]]))
    return L_CONTENT


async def la_content_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (update.message.text or "").strip()
    mode = _la_guard(update, context)
    if mode:
        return await _la_guard_exit(update, context, mode)
    d = context.user_data.get("la") or {}
    if not d:
        await update.message.reply_text("انتهت جلسة إضافة الدرس. ابدأ من جديد.")
        return ConversationHandler.END
    if text in {"إنهاء وإضافة الدرس", "تم", "إنهاء", "انهاء"}:
        return await _la_save(update, context)
    if d.get("asset_mode") != "text":
        await update.message.reply_text("أرسل المرفق من النوع المختار، أو اضغط «إنهاء وإضافة الدرس».")
        return L_CONTENT
    if len(text) < 1:
        await update.message.reply_text("أرسل نص الدرس.")
        return L_CONTENT
    d.setdefault("content_parts", []).append(text)
    context.user_data["la"] = d
    await elite_reply(update.message,
        elite_card("تم استلام الجزء النصي", f"الجزء رقم {len(d['content_parts'])}", [],
                   ["أرسل جزءاً آخر، أو أضف نوع محتوى آخر، أو اضغط «إنهاء وإضافة الدرس»."],
                   "أكاديمية لمحة التعليمية • استوديو المحتوى"),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("إضافة نوع محتوى آخر", style="primary", callback_data="la:addtype")]]))
    return L_CONTENT


async def _la_save(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = context.user_data.get("la") or {}
    msg = update.message
    if not d or not d.get("course_id") or not d.get("title"):
        await msg.reply_text("انتهت جلسة إضافة الدرس أو فُقدت بياناتها. ابدأ من جديد.")
        return ConversationHandler.END
    mode = d.get("asset_mode")
    assets = d.get("assets") or []
    content = "\n\n".join(d.get("content_parts") or []).strip()
    if not content and not assets:
        await msg.reply_text("لم تضف أي محتوى بعد. أرسل نصاً أو مرفقاً واحداً على الأقل ثم اضغط إنهاء.")
        return L_CONTENT
    # سجل الدرس أولاً، ثم اربط جميع مرفقاته بمعاملة واحدة.
    with tx() as con:
        next_pos = con.execute("SELECT COALESCE(MAX(position),0)+1 FROM lessons WHERE course_id=?",
                               (d["course_id"],)).fetchone()[0]
        cur = con.execute("""INSERT INTO lessons(course_id,title,content,created_at,media_type,file_id,caption,module_id,position)
            VALUES(?,?,?,?,?,?,?,?,?)""",
            (d["course_id"], d["title"], content, now(), "text", None, "", d.get("module_id"), next_pos))
        lesson_id = cur.lastrowid
        for pos, asset in enumerate(assets, start=1):
            con.execute("""INSERT INTO lesson_assets(lesson_id,media_type,file_id,caption,file_name,mime_type,position,created_at)
                VALUES(?,?,?,?,?,?,?,?)""",
                (lesson_id, asset["media_type"], asset["file_id"], asset.get("caption", ""),
                 asset.get("file_name", ""), asset.get("mime_type", ""), pos, now()))
    course = course_by_id(d["course_id"])
    title = d["title"]
    cid = d["course_id"]
    context.user_data["la_last_course"] = cid
    batch_remaining = list(d.get("batch_remaining") or [])
    batch_total = int(d.get("batch_total") or 0)
    batch_index = int(d.get("batch_index") or 0)
    role_kb = ReplyKeyboardMarkup(
        [[KeyboardButton("إضافة درس آخر لنفس الدورة", style="primary"), KeyboardButton("إنهاء إضافة الدروس", style="success")],
         [KeyboardButton("👑 لوحة الإدارة" if is_admin(update.effective_user.id) else "🧑‍🏫 لوحة المدرب", style="primary")]],
        resize_keyboard=True)
    asset_types = {a["media_type"] for a in assets}
    type_labels = {"video": "فيديو", "audio": "صوت", "voice": "صوت", "photo": "صور", "pdf": "PDF", "document": "ملفات"}
    labels = [type_labels.get(t, t) for t in sorted(asset_types)]
    if content:
        labels.append("نصوص")
    type_summary = " + ".join(labels) if labels else "—"
    await elite_reply(msg,
        elite_card("تم نشر الدرس في مكتبة الدورة", "استوديو المحتوى — أكاديمية لمحة",
                   [elite_stat("الدرس", title, "◆"),
                    elite_stat("الدورة", course["title"] if course else cid, "▤"),
                    elite_stat("المرفقات", len(assets), "◈"),
                    elite_stat("نوع المحتوى", type_summary, "▤")],
                   ["تم حفظ هذا المحتوى كدرس مستقل بترتيبه ومرفقاته."],
                   "أكاديمية لمحة التعليمية • استوديو المحتوى"),
        reply_markup=ReplyKeyboardRemove() if batch_remaining else role_kb)
    if course and course["is_published"]:
        stus = q("""SELECT s.telegram_id FROM enrollments e JOIN students s ON s.id=e.student_id
                 WHERE e.course_id=? AND e.status='active' AND s.role='student'""", (cid,), "all")
        # V14.8.0 — أُزيل سقف الـ200 الصامت: كل طالب مسجل يستلم إشعار الدرس الجديد.
        n_sent = 0
        for st in stus:
            r = await notify(context.bot, st["telegram_id"],
                             f"درس جديد في «{course['title']}»: {title}\nافتح «دوراتي» لمتابعته.",
                             kind="lesson_new", dedup_minutes=30)
            if r:
                n_sent += 1
            await asyncio.sleep(0.04)
        if stus:
            await msg.reply_text(f"إشعار الطلاب المسجلين: {n_sent} من {len(stus)}.")
    if batch_remaining:
        next_title = batch_remaining.pop(0)
        d["batch_remaining"] = batch_remaining
        d["batch_index"] = batch_index + 1
        d["title"] = next_title
        d["assets"] = []
        d["content_parts"] = []
        d.pop("asset_mode", None)
        context.user_data["la"] = d
        await elite_reply(msg,
            elite_card("الدرس التالي", f"{batch_index} من {batch_total} اكتمل",
                       [elite_stat("العنوان", next_title, "◆")],
                       ["سيكون له محتوى ومرفقات مستقلة تماماً.",
                        "أرسل نوع المحتوى المناسب من الأزرار التالية."],
                       "أكاديمية لمحة التعليمية • استوديو المحتوى"))
        await _la_ask_type(msg)
        return L_TYPE
    context.user_data.pop("la", None)
    if batch_total:
        await msg.reply_text("اكتملت إضافة جميع الدروس المستقلة في الدفعة بنجاح.", reply_markup=role_kb)
    else:
        await msg.reply_text("تم حفظ الدرس بنجاح. يمكنك إضافة درس آخر للدورة نفسها.", reply_markup=role_kb)
    return ConversationHandler.END

# =====================================================================
#  محادثة إنشاء اختبار (أسئلة متعددة: اختيار متعدد / صح وخطأ)
# =====================================================================
async def ec_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        await update.message.reply_text("⛔ إنشاء الاختبارات للمدربين والإدارة.")
        return ConversationHandler.END
    clear_pseudo(context)
    mine = _teachable_courses(uid)
    if not mine:
        await update.message.reply_text("أضف دورة أولاً.", reply_markup=ADMIN_KB if is_admin(uid) else INSTRUCTOR_KB)
        return ConversationHandler.END
    context.user_data["ec"] = {}
    kb = [[InlineKeyboardButton(f"📚 {c['title'][:38]}", style="primary", callback_data=f"ec:course:{c['id']}")]
          for c in mine[:30]]
    await update.message.reply_text("✨ إنشاء اختبار جديد\n\nاختر الدورة التي سيضاف إليها الاختبار:",
                                    reply_markup=InlineKeyboardMarkup(kb))
    return E_COURSE


async def ec_course(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        cid = int((update.message.text or "").strip())
    except ValueError:
        await update.message.reply_text("أرسل رقم الدورة بالأرقام:")
        return E_COURSE
    course = course_by_id(cid)
    uid = update.effective_user.id
    if not course or (not is_admin(uid) and course["instructor_id"] != (get_student(uid) or {"id": 0})["id"]):
        await update.message.reply_text("الدورة غير موجودة أو ليست لك. حاول مجدداً:")
        return E_COURSE
    context.user_data["ec"].update({"course_id": cid, "questions": []})
    await update.message.reply_text("اكتب عنوان الاختبار (مثال: الاختبار النهائي — الوحدة الأولى):")
    return E_TITLE


async def ec_course_pick_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try:
        cid = int(qry.data.rsplit(":", 1)[1])
    except (ValueError, IndexError):
        await qry.message.reply_text("تعذر قراءة اختيار الدورة. حاول مجدداً.")
        return E_COURSE
    uid = qry.from_user.id
    course = course_by_id(cid)
    if not course or not can_teach(uid) or (not is_admin(uid) and course["instructor_id"] != (get_student(uid) or {"id": 0})["id"]):
        await qry.answer("هذه الدورة غير متاحة لحسابك", show_alert=True)
        return E_COURSE
    context.user_data.setdefault("ec", {}).update({"course_id": cid, "course_title": course["title"], "questions": []})
    await qry.message.reply_text(f"📚 الدورة: {course['title']}\n\nاكتب عنوان الاختبار، أو اختر اسماً جاهزاً:",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✨ اختبار قصير", style="primary", callback_data="ec:title:short"),
                                           InlineKeyboardButton("🏁 الاختبار النهائي", style="primary", callback_data="ec:title:final")]]))
    return E_TITLE


async def ec_title(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS or t in LUX_MENU_PRESS_TEXTS:
        context.user_data.pop("ec", None)
        await update.message.reply_text("تم إلغاء إنشاء الاختبار — لم يُحفظ شيء.",
                                        reply_markup=_role_menu_kb(update.effective_user.id))
        return ConversationHandler.END
    if len(t) < 3:
        await update.message.reply_text("عنوان قصير، أعد الكتابة:")
        return E_TITLE
    context.user_data["ec"]["title"] = t[:150]
    await _ec_settings_choice(update.message)
    return E_DURATION


async def _ec_settings_choice(target):
    await target.reply_text("⚙️ إعدادات الاختبار\n\nيمكنك اعتماد الإعدادات الاحترافية الافتراضية مباشرة، أو تخصيصها:",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("⚡ الإعدادات الذكية (موصى بها)", style="primary", callback_data="ec:settings:default")],
            [InlineKeyboardButton("🛠 تخصيص الإعدادات", style="primary", callback_data="ec:settings:custom")],
        ]))


async def ec_title_preset_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    d = context.user_data.get("ec") or {}
    course_title = d.get("course_title", "الدورة")
    choice = qry.data.rsplit(":", 1)[1]
    if choice == "short":
        d["title"] = f"اختبار قصير — {course_title}"[:150]
    else:
        d["title"] = f"الاختبار النهائي — {course_title}"[:150]
        d["is_final"] = 1
    await qry.message.reply_text(f"✅ عنوان الاختبار: {d['title']}")
    await _ec_settings_choice(qry.message)
    return E_DURATION


async def ec_settings_choice_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    d = context.user_data.get("ec") or {}
    choice = qry.data.rsplit(":", 1)[1]
    if choice == "default":
        d.update({"duration": 0, "pass_score": 60, "max_attempts": 0})
        if "is_final" not in d:
            d["is_final"] = 0
        await qry.message.reply_text("✨ تم اعتماد الإعدادات الذكية: دون حد زمني، نجاح 60%، ومحاولات غير محدودة.")
        await _ec_ask_question_type(qry.message)
        return E_QTYPE
    await qry.message.reply_text("⏱ أرسل مدة الاختبار بالدقائق، أو اضغط بلا حد زمني:",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("♾️ بلا حد زمني", style="primary", callback_data="ec:duration:0")]]))
    return E_DURATION


async def _ec_ask_question_type(target):
    await target.reply_text("❓ أضف أسئلة الاختبار\n\nاختر نوع السؤال الأول:",
        reply_markup=ReplyKeyboardMarkup([[KeyboardButton("اختيار من متعدد", style="primary"), KeyboardButton("صح أم خطأ", style="primary")], [KeyboardButton("إنهاء", style="success"), KeyboardButton("إلغاء", style="danger")]],
                                         resize_keyboard=True, one_time_keyboard=True))


async def ec_duration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        v = int((update.message.text or "0").strip())
        if v < 0 or v > 600:
            raise ValueError
    except ValueError:
        await update.message.reply_text("أرسل عدداً صحيحاً للدقائق أو 0:")
        return E_DURATION
    context.user_data["ec"]["duration"] = v
    await update.message.reply_text("🎯 اختر درجة النجاح:", reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("50%", style="primary", callback_data="ec:pass:50"), InlineKeyboardButton("60% (موصى بها)", style="primary", callback_data="ec:pass:60")],
        [InlineKeyboardButton("70%", style="primary", callback_data="ec:pass:70"), InlineKeyboardButton("80%", style="primary", callback_data="ec:pass:80")],
    ]))
    return E_PASS


async def ec_duration_pick_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    context.user_data.setdefault("ec", {})["duration"] = 0
    await qry.message.reply_text("🎯 اختر درجة النجاح:", reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("50%", style="primary", callback_data="ec:pass:50"), InlineKeyboardButton("60% (موصى بها)", style="primary", callback_data="ec:pass:60")],
        [InlineKeyboardButton("70%", style="primary", callback_data="ec:pass:70"), InlineKeyboardButton("80%", style="primary", callback_data="ec:pass:80")],
    ]))
    return E_PASS


async def ec_pass_pick_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    v = int(qry.data.rsplit(":", 1)[1])
    context.user_data.setdefault("ec", {})["pass_score"] = v
    await qry.message.reply_text("🔁 اختر عدد المحاولات:", reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("♾️ غير محدودة", style="primary", callback_data="ec:attempts:0")],
        [InlineKeyboardButton("محاولة واحدة", style="primary", callback_data="ec:attempts:1"), InlineKeyboardButton("3 محاولات", style="primary", callback_data="ec:attempts:3")],
        [InlineKeyboardButton("5 محاولات", style="primary", callback_data="ec:attempts:5")],
    ]))
    return E_ATTEMPTS


async def ec_attempts_pick_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    v = int(qry.data.rsplit(":", 1)[1])
    context.user_data.setdefault("ec", {})["max_attempts"] = v
    await qry.message.reply_text("🏁 هل الاختبار نهائي؟", reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("نعم، اختبار نهائي", style="primary", callback_data="ec:final:1")],
        [InlineKeyboardButton("لا، اختبار تدريبي", style="primary", callback_data="ec:final:0")],
    ]))
    return E_FINAL


async def ec_final_pick_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    context.user_data.setdefault("ec", {})["is_final"] = int(qry.data.rsplit(":", 1)[1])
    await _ec_ask_question_type(qry.message)
    return E_QTYPE


async def ec_pass(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        v = int((update.message.text or "60").strip())
        if v < 1 or v > 100:
            raise ValueError
    except ValueError:
        await update.message.reply_text("أرسل نسبة من 1 إلى 100:")
        return E_PASS
    context.user_data["ec"]["pass_score"] = v
    await update.message.reply_text("🔁 اختر عدد المحاولات:", reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("♾️ غير محدودة", style="primary", callback_data="ec:attempts:0")],
        [InlineKeyboardButton("محاولة واحدة", style="primary", callback_data="ec:attempts:1"), InlineKeyboardButton("3 محاولات", style="primary", callback_data="ec:attempts:3")],
        [InlineKeyboardButton("5 محاولات", style="primary", callback_data="ec:attempts:5")],
    ]))
    return E_ATTEMPTS


async def ec_attempts(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        v = int((update.message.text or "0").strip())
        if v < 0 or v > 50:
            raise ValueError
    except ValueError:
        await update.message.reply_text("أرسل رقماً صحيحاً أو 0:")
        return E_ATTEMPTS
    context.user_data["ec"]["max_attempts"] = v
    await update.message.reply_text("🏁 هل الاختبار نهائي أم تدريبي؟", reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("🏆 اختبار نهائي", style="primary", callback_data="ec:final:1")],
        [InlineKeyboardButton("📝 اختبار تدريبي", style="primary", callback_data="ec:final:0")],
    ]))
    return E_FINAL


async def ec_final(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return await conv_cancel_text(update, context)
    if t not in {"نعم", "لا"}:
        await update.message.reply_text("أجب بنعم أو لا:")
        return E_FINAL
    context.user_data["ec"]["is_final"] = 1 if t == "نعم" else 0
    await _ec_ask_question_type(update.message)
    return E_QTYPE


async def ec_qtype(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    d = context.user_data.get("ec") or {}
    if t in CANCEL_WORDS:
        return await conv_cancel_text(update, context)
    if t == "إنهاء":
        return await _ec_save(update, context)
    qtype = "mcq" if t == "اختيار من متعدد" else ("tf" if t == "صح أم خطأ" else None)
    if not qtype:
        await update.message.reply_text("اختر من الأزرار: اختيار من متعدد / صح أم خطأ / إنهاء:")
        return E_QTYPE
    d["qtype"] = qtype
    await update.message.reply_text("اكتب نص السؤال:")
    return E_QTEXT


async def ec_qtext(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS or t in LUX_MENU_PRESS_TEXTS:
        context.user_data.pop("ec", None)
        await update.message.reply_text("تم إلغاء إنشاء الاختبار — لم يُحفظ شيء.",
                                        reply_markup=_role_menu_kb(update.effective_user.id))
        return ConversationHandler.END
    if len(t) < 3:
        await update.message.reply_text("اكتب سؤالاً أوضح:")
        return E_QTEXT
    context.user_data["ec"]["question"] = t[:1000]
    if context.user_data["ec"]["qtype"] == "tf":
        context.user_data["ec"]["options"] = ["صح", "خطأ"]
        await update.message.reply_text("حدد الإجابة الصحيحة:", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ صح", style="success", callback_data="ec:correct:0"), InlineKeyboardButton("❌ خطأ", style="danger", callback_data="ec:correct:1")]]))
        return E_QCORRECT
    await update.message.reply_text("أرسل الخيارات، كل خيار في سطر مستقل (من خيارين إلى ستة خيارات).\nمثال:\nالخيار الأول\nالخيار الثاني\nالخيار الثالث\nالخيار الرابع")
    return E_QOPTS


async def ec_qopts(update: Update, context: ContextTypes.DEFAULT_TYPE):
    opts = [x.strip() for x in (update.message.text or "").splitlines() if x.strip()]
    if not 2 <= len(opts) <= 6:
        await update.message.reply_text("أرسل من خيارين إلى ستة خيارات، كل خيار في سطر:")
        return E_QOPTS
    context.user_data["ec"]["options"] = opts
    kb_rows = [opts[i:i + 2] for i in range(0, len(opts), 2)]
    kb = [[InlineKeyboardButton(o[:28], callback_data=f"ec:correct:{i * 2 + j}")
           for j, o in enumerate(row)] for i, row in enumerate(kb_rows)]
    await update.message.reply_text("اضغط على الإجابة الصحيحة:", reply_markup=InlineKeyboardMarkup(kb))
    return E_QCORRECT


async def ec_qcorrect(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        correct = int((update.message.text or "").strip())
        n = len(context.user_data["ec"]["options"])
        if correct < 1 or correct > n:
            raise ValueError
    except ValueError:
        await update.message.reply_text("أرسل رقماً صحيحاً ضمن نطاق الخيارات:")
        return E_QCORRECT
    d = context.user_data["ec"]
    _norm = " ".join(d["question"].split()).lower()
    if any(" ".join(x["question"].split()).lower() == _norm for x in d["questions"]):
        await update.message.reply_text("⚠️ هذا السؤال مكرر في جلسة الإنشاء — أعد كتابته أو اختر «حفظ الاختبار».")
        return E_QTEXT
    d["questions"].append({"qtype": d["qtype"], "question": d["question"],
                           "options": d["options"], "correct": correct - 1})
    kb = ReplyKeyboardMarkup([[KeyboardButton("سؤال آخر", style="primary"), KeyboardButton("حفظ الاختبار", style="success")], [KeyboardButton("إلغاء", style="danger")]],
                             resize_keyboard=True, one_time_keyboard=True)
    await update.message.reply_text(
        f"✅ حُفظ السؤال {len(d['questions'])}.\nأضف سؤالاً آخر أم نحفظ الاختبار؟", reply_markup=kb)
    return E_MOREQ


async def ec_correct_pick_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try:
        correct = int(qry.data.rsplit(":", 1)[1])
        d = context.user_data.get("ec") or {}
        n = len(d.get("options") or [])
        if correct < 0 or correct >= n:
            raise ValueError
    except (ValueError, TypeError):
        await qry.answer("تعذر تحديد الإجابة", show_alert=True)
        return E_QCORRECT
    # V15.0.0 — فحص التكرار في مسار الأزرار أيضاً: كان المسار النصي يمنع التكرار
    # والمسار بالأزرار يتجاهله فيتسرب أسئلة مكررة إلى الاختبار.
    _norm = " ".join((d.get("question") or "").split()).lower()
    if not _norm or any(" ".join(x["question"].split()).lower() == _norm for x in d.get("questions", [])):
        await qry.answer("⚠️ هذا السؤال مكرر في الجلسة — أعد كتابته", show_alert=True)
        return E_QCORRECT
    d["questions"].append({"qtype": d["qtype"], "question": d["question"],
                           "options": d["options"], "correct": correct})
    await qry.message.reply_text(f"✅ تم حفظ السؤال {len(d['questions'])}. أضف سؤالاً آخر أو احفظ الاختبار:",
        reply_markup=ReplyKeyboardMarkup([[KeyboardButton("سؤال آخر", style="primary"), KeyboardButton("حفظ الاختبار", style="success")], [KeyboardButton("إلغاء", style="danger")]],
                                         resize_keyboard=True, one_time_keyboard=True))
    return E_MOREQ


async def ec_moreq(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    d = context.user_data.get("ec") or {}
    if t in CANCEL_WORDS:
        return await conv_cancel_text(update, context)
    if t == "سؤال آخر":
        kb = ReplyKeyboardMarkup([[KeyboardButton("اختيار من متعدد", style="primary"), KeyboardButton("صح أم خطأ", style="primary")], [KeyboardButton("إنهاء", style="success")], [KeyboardButton("إلغاء", style="danger")]],
                                 resize_keyboard=True, one_time_keyboard=True)
        await update.message.reply_text("اختر نوع السؤال التالي:", reply_markup=kb)
        return E_QTYPE
    if t == "حفظ الاختبار":
        return await _ec_save(update, context)
    await update.message.reply_text("اختر: سؤال آخر / حفظ الاختبار:")
    return E_MOREQ


async def _ec_save(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = context.user_data.pop("ec", None)
    if not d or not d.get("course_id"):
        await update.message.reply_text("انتهت جلسة الإنشاء، ابدأ من «✨ إنشاء اختبار».",
                                        reply_markup=ADMIN_KB if is_admin(update.effective_user.id) else INSTRUCTOR_KB)
        return ConversationHandler.END
    if not d.get("questions"):
        await update.message.reply_text("لم يُضف أي سؤال — أُلغيت العملية، ابدأ من جديد.",
                                        reply_markup=ADMIN_KB if is_admin(update.effective_user.id) else INSTRUCTOR_KB)
        return ConversationHandler.END
    uid = update.effective_user.id
    eid = q("""INSERT INTO exams(course_id,title,duration_minutes,pass_score,max_attempts,is_final,created_by,created_at)
        VALUES(?,?,?,?,?,?,?,?)""",
            (d["course_id"], d["title"], d.get("duration", 0), d.get("pass_score", 60),
             d.get("max_attempts", 0), d.get("is_final", 0), uid, now()))
    for i, question in enumerate(d["questions"]):
        q("""INSERT INTO exam_questions(exam_id,qtype,question,options,correct,position)
            VALUES(?,?,?,?,?,?)""",
          (eid, question["qtype"], question["question"], "\n".join(question["options"]),
           question["correct"], i))
    if d.get("is_final"):
        q("UPDATE courses SET require_exam=1 WHERE id=?", (d["course_id"],))
    kb = ADMIN_KB if is_admin(uid) else INSTRUCTOR_KB
    await update.message.reply_text(
        f"✅ أُنشئ الاختبار «{d['title']}» بـ {len(d['questions'])} سؤالاً بنجاح.\n"
        "سيظهر لطلاب الدورة من زر «🧠 قاعة الاختبارات».", reply_markup=kb)
    # إشعار الطلاب المسجلين باختبار جديد
    course = course_by_id(d["course_id"])
    if course and course["is_published"]:
        stus = q("""SELECT s.telegram_id FROM enrollments e JOIN students s ON s.id=e.student_id
                 WHERE e.course_id=? AND e.status='active' AND s.role='student'""", (d["course_id"],), "all")
        # V14.8.0 — أُزيل سقف الـ200 الصامت: كل طالب مسجل يستلم إشعار الاختبار الجديد.
        for st in stus:
            await notify(context.bot, st["telegram_id"],
                         f"📝 اختبار جديد أُضيف لدورة «{course['title']}»: {d['title']}\n"
                         "جرّبه من «🧠 قاعة الاختبارات» — حظاً موفقاً!", kind="exam_new", dedup_minutes=30)
            await asyncio.sleep(0.04)
    return ConversationHandler.END

# =====================================================================
#  محادثة فصل مباشر + واجب جديد + إضافة وحدة سريعة
# =====================================================================
async def lc_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        await update.message.reply_text("⛔ جدولة الفصول للمدربين والإدارة.")
        return ConversationHandler.END
    try:
        await update.message.delete()
    except Exception:
        pass
    clear_pseudo(context)
    mine = _teachable_courses(uid)
    if not mine:
        await update.message.reply_text("أضف دورة أولاً.", reply_markup=INSTRUCTOR_KB)
        return ConversationHandler.END
    context.user_data["lc"] = {}
    await update.message.reply_text(
        "🎥 <b>فصل مباشر جديد</b> — الخطوة ١ من ٤\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "أرسل رقم الدورة:\n" +
        "\n".join(f"▪ {c['id']} — {ui.esc(c['title'])}" for c in mine[:30]),
        reply_markup=CC_CANCEL_KB, parse_mode=ParseMode.HTML)
    return LIVE_COURSE


async def lc_course(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return await conv_cancel_text(update, context)
    try:
        cid = int(t)
    except ValueError:
        await update.message.reply_text("أرسل رقم الدورة بالأرقام:", reply_markup=CC_CANCEL_KB)
        return LIVE_COURSE
    course = course_by_id(cid)
    uid = update.effective_user.id
    if not course or (not is_admin(uid) and course["instructor_id"] != (get_student(uid) or {"id": 0})["id"]):
        await update.message.reply_text("الدورة غير موجودة أو ليست لك:")
        return LIVE_COURSE
    context.user_data["lc"]["course_id"] = cid
    await update.message.reply_text("اكتب عنوان المحاضرة (مثال: المحاضرة الأولى — مقدمة):")
    return LIVE_TITLE


async def lc_title(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return await conv_cancel_text(update, context)
    if len(t) < 3:
        await update.message.reply_text("عنوان قصير، أعد الكتابة:", reply_markup=CC_CANCEL_KB)
        return LIVE_TITLE
    context.user_data["lc"]["title"] = t[:150]
    await update.message.reply_text("🔗 أرسل رابط القاعة (Zoom / Google Meet):", reply_markup=CC_CANCEL_KB)
    return LIVE_LINK


async def lc_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return await conv_cancel_text(update, context)
    if not t.lower().startswith(("http://", "https://")):
        await update.message.reply_text("أرسل رابطاً صحيحاً يبدأ بـ http:// أو https://:", reply_markup=CC_CANCEL_KB)
        return LIVE_LINK
    context.user_data["lc"]["link"] = t[:500]
    await update.message.reply_text("🕒 أرسل موعد المحاضرة (مثال: 2026-01-15 20:00) أو «-»:", reply_markup=CC_CANCEL_KB)
    return LIVE_TIME


async def lc_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return await conv_cancel_text(update, context)
    d = context.user_data.pop("lc", None)
    if not d:
        await update.message.reply_text("انتهت الجلسة، ابدأ من جديد.")
        return ConversationHandler.END
    lid = q("""INSERT INTO live_classes(course_id,title,link,starts_at,created_by,created_at)
        VALUES(?,?,?,?,?,?)""", (d["course_id"], d["title"], d["link"], "" if t == "-" else t[:60],
                                 update.effective_user.id, now()))
    course = course_by_id(d["course_id"])
    kb = ADMIN_KB if is_admin(update.effective_user.id) else INSTRUCTOR_KB
    await update.message.reply_text("✅ جُدول الفصل المباشر وأُبلغ الطلاب المسجلون.", reply_markup=kb)
    students = q("""SELECT s.telegram_id FROM enrollments e JOIN students s ON s.id=e.student_id
                 WHERE e.course_id=? AND e.status='active' AND s.role='student'""", (d["course_id"],), "all")
    for st in students:
        await notify(context.bot, st["telegram_id"],
               f"🎥 فصل مباشر جديد في دورة «{course['title'] if course else ''}»\n"
               f"📌 {d['title']}\n🕒 {'' if t == '-' else t}\nافتح بطاقة الدورة ← 🎥 الفصول المباشرة")
    return ConversationHandler.END


async def asg_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not can_teach(uid):
        await update.message.reply_text("⛔ الواجبات للمدربين والإدارة.")
        return ConversationHandler.END
    try:
        await update.message.delete()
    except Exception:
        pass
    clear_pseudo(context)
    mine = _teachable_courses(uid)
    if not mine:
        await update.message.reply_text("لا توجد دورات لك بعد. أنشئ دورتك أولاً عبر «✨ دورة جديدة».",
                                        reply_markup=INSTRUCTOR_KB if not is_admin(uid) else ADMIN_KB)
        return ConversationHandler.END
    context.user_data["asg"] = {}
    # V14.5.0: اختيار الدورة بالأزرار — بلا كتابة أرقام إطلاقاً
    kb = [[InlineKeyboardButton(f"📚 {c['title'][:36]}", style="primary", callback_data=f"asgc:{c['id']}")]
          for c in mine[:30]]
    kb.append([InlineKeyboardButton("❌ إلغاء", style="danger", callback_data="asgcancel")])
    card = elite_card(
        "📋 واجب جديد",
        "استوديو الواجبات — أكاديمية لمحة التعليمية",
        [elite_stat("الخطوة", "١ من ٤ — اختر الدورة", "◆"),
         elite_stat("دوراتك", len(mine), "📚")],
        ["اضغط على الدورة التي تريد إضافة الواجب إليها."],
        "أكاديمية لمحة التعليمية • استوديو الواجبات", icon="📋", footer_icon="👑")
    try:
        await update.effective_chat.send_message(card, reply_markup=InlineKeyboardMarkup(kb),
                                                 parse_mode=ParseMode.HTML)
    except Exception:
        await update.effective_chat.send_message("📋 واجب جديد — اختر دورة الواجب:",
                                                 reply_markup=InlineKeyboardMarkup(kb))
    return ASG_COURSE


async def asg_course_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """اختيار دورة الواجب بضغطة زر (V14.5.0)."""
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    d = context.user_data.get("asg")
    if d is None:
        await swap(qry, "انتهت جلسة الإنشاء، ابدأ من جديد عبر «➕ واجب جديد».")
        return ConversationHandler.END
    try:
        cid = int(qry.data.split(":")[1])
    except Exception:
        await qry.answer("اختيار غير صالح", show_alert=True)
        return ASG_COURSE
    course = course_by_id(cid)
    if not course or (not is_admin(uid) and course["instructor_id"] != (get_student(uid) or {"id": 0})["id"]):
        await qry.answer("الدورة غير موجودة أو ليست لك", show_alert=True)
        return ASG_COURSE
    d["course_id"] = cid
    await swap(qry,
               elite_card("📋 واجب جديد",
                          f"الدورة: {course['title'][:60]}",
                          [elite_stat("الخطوة", "٢ من ٤ — العنوان", "◆")],
                          ["✍️ اكتب الآن عنوان الواجب في المحادثة."],
                          "أكاديمية لمحة التعليمية • استوديو الواجبات", icon="📋"),
               InlineKeyboardMarkup([[InlineKeyboardButton("❌ إلغاء", style="danger", callback_data="asgcancel")]]))
    return ASG_TITLE


async def asg_cancel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إلغاء إنشاء الواجب من زر المحادثة نفسها."""
    qry = update.callback_query
    await qry.answer()
    context.user_data.pop("asg", None)
    await swap(qry, "❌ أُلغي إنشاء الواجب — لم يُحفظ شيء.")
    return ConversationHandler.END


async def asg_course(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return await conv_cancel_text(update, context)
    try:
        cid = int(t)
    except ValueError:
        await update.message.reply_text("أرسل رقم الدورة بالأرقام:", reply_markup=CC_CANCEL_KB)
        return ASG_COURSE
    course = course_by_id(cid)
    uid = update.effective_user.id
    if not course or (not is_admin(uid) and course["instructor_id"] != (get_student(uid) or {"id": 0})["id"]):
        await update.message.reply_text("الدورة غير موجودة أو ليست لك:")
        return ASG_COURSE
    context.user_data["asg"]["course_id"] = cid
    await update.message.reply_text("اكتب عنوان الواجب:")
    return ASG_TITLE


async def asg_title(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return await conv_cancel_text(update, context)
    if len(t) < 3:
        await update.message.reply_text("عنوان قصير، أعد الكتابة:", reply_markup=CC_CANCEL_KB)
        return ASG_TITLE
    context.user_data["asg"]["title"] = t[:150]
    await update.message.reply_text("اكتب تعليمات الواجب بالتفصيل:", reply_markup=CC_CANCEL_KB)
    return ASG_INSTR


async def asg_instr(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return await conv_cancel_text(update, context)
    context.user_data["asg"]["instructions"] = t[:3000]
    await update.message.reply_text("⏳ آخر موعد للتسليم (مثال: 2026-01-20) أو «-»:", reply_markup=CC_CANCEL_KB)
    return ASG_DUE


async def asg_due(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        return await conv_cancel_text(update, context)
    d = context.user_data.pop("asg", None)
    if not d:
        await update.message.reply_text("انتهت الجلسة، ابدأ من جديد.")
        return ConversationHandler.END
    q("""INSERT INTO assignments(course_id,title,instructions,due_at,created_by,created_at)
        VALUES(?,?,?,?,?,?)""",
      (d["course_id"], d["title"], d["instructions"], "" if t == "-" else t[:40],
       update.effective_user.id, now()))
    course = course_by_id(d["course_id"])
    kb = ADMIN_KB if is_admin(update.effective_user.id) else INSTRUCTOR_KB
    await update.message.reply_text("✅ نُشر الواجب وأُبلغ الطلاب المسجلون.", reply_markup=kb)
    students = q("""SELECT s.telegram_id FROM enrollments e JOIN students s ON s.id=e.student_id
                 WHERE e.course_id=? AND e.status='active' AND s.role='student'""", (d["course_id"],), "all")
    for st in students:
        await notify(context.bot, st["telegram_id"],
               f"📋 واجب جديد في دورة «{course['title'] if course else ''}»\n📌 {d['title']}\n"
               f"⏳ الموعد النهائي: {t if t != '-' else 'غير محدد'}\nافتح بطاقة الدورة ← 📋 الواجبات")
    return ConversationHandler.END
# =====================================================================
#  لوحة الإدارة الكاملة
# =====================================================================

# ---------------------------------------------------------------------
# إدارة تشغيل البوت عبر المدير الرئيسي + مشرف تشغيل خارجي
# ---------------------------------------------------------------------
RESTART_REQUEST_FILE = os.path.abspath(
    os.getenv("LAMHAH_RESTART_FILE", os.path.join(_DATA_ROOT, "lamhah_restart.request"))
)
SUPERVISOR_PID_FILE = os.path.abspath(
    os.getenv("LAMHAH_SUPERVISOR_PID", os.path.join(_DATA_ROOT, "lamhah_supervisor.pid"))
)
SUPERVISOR_STARTED_FILE = os.path.abspath(
    os.getenv("LAMHAH_SUPERVISOR_STARTED", os.path.join(_DATA_ROOT, "lamhah_supervisor.started"))
)


async def ops_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """لوحة مراقبة التشغيل. إعادة التشغيل تُنفّذ بواسطة المشرف الخارجي."""
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("⛔ هذه الوظيفة للمدير الرئيسي فقط.")
        return
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 حالة التشغيل", style="primary", callback_data="ops:status")],
        [InlineKeyboardButton("🔄 إعادة تشغيل آمنة", style="success", callback_data="ops:restart_confirm")],
    ])
    await update.effective_message.reply_text(
        "مركز تشغيل أكاديمية لمحة\n"
        "يمكنك فحص حالة المشرف وطلب إعادة تشغيل آمنة.\n"
        "يجب تشغيل الأكاديمية عبر lamhah_supervisor.sh أولاً.",
        reply_markup=kb
    )


async def ops_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    if not is_admin(qry.from_user.id):
        await qry.answer("هذه الوظيفة للمدير الرئيسي فقط.", show_alert=True)
        return

    data = (qry.data or "")
    if data == "ops:status":
        await qry.answer()
        try:
            with open(SUPERVISOR_PID_FILE, "r", encoding="utf-8") as f:
                supervisor_pid = int(f.read().strip())
            os.kill(supervisor_pid, 0)
            supervisor_state = f"يعمل (PID: {supervisor_pid})"
        except Exception:
            supervisor_state = "غير متصل — شغّل lamhah_supervisor.sh من Termux"
        try:
            with open(SUPERVISOR_STARTED_FILE, "r", encoding="utf-8") as f:
                started = f.read().strip()
        except Exception:
            started = "غير متاح"
        try:
            with open(os.path.abspath(LOG_FILE), "r", encoding="utf-8") as f:
                lines = f.readlines()[-8:]
            recent = "".join(lines).strip()[-2500:] or "لا توجد رسائل مسجلة."
        except Exception:
            recent = "ملف السجل غير متاح."
        await qry.message.reply_text(
            f"📊 حالة تشغيل أكاديمية لمحة\\n"
            f"المشرف: {supervisor_state}\\n"
            f"بدأت آخر جلسة إشراف: {started}\\n\\n"
            f"📋 آخر السجل:\\n{recent}"
        )
        return

    if data == "ops:restart_confirm":
        await qry.answer()
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ نعم، أعد التشغيل", style="success", callback_data="ops:restart")],
            [InlineKeyboardButton("↩️ إلغاء", style="danger", callback_data="ops:back")],
        ])
        await qry.message.reply_text(
            "هل تؤكد إعادة تشغيل البوت؟\\n"
            "قد تنقطع الخدمة لثوانٍ قليلة، ثم يعيد المشرف تشغيلها.",
            reply_markup=kb
        )
        return

    if data == "ops:restart":
        # لا ننشئ طلباً إلا إذا كان مشرف التشغيل حياً.
        try:
            with open(SUPERVISOR_PID_FILE, "r", encoding="utf-8") as f:
                supervisor_pid = int(f.read().strip())
            os.kill(supervisor_pid, 0)
        except Exception:
            await qry.answer("مشرف التشغيل غير نشط. شغّل lamhah_supervisor.sh من Termux.", show_alert=True)
            return
        tmp = RESTART_REQUEST_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(f"restart requested by {qry.from_user.id} at {datetime.now().isoformat()}\\n")
        os.replace(tmp, RESTART_REQUEST_FILE)
        await qry.answer("تم إرسال طلب إعادة التشغيل.")
        await qry.message.reply_text(
            "🔄 وصل طلب إعادة التشغيل إلى مشرف التشغيل. "
            "سيعاد تشغيل البوت تلقائياً خلال لحظات."
        )
        return

    if data == "ops:back":
        await qry.answer("تم الإلغاء.")
        return

    await qry.answer()


async def admin_panel_msg(update, context):
    # عدادات اللوحة في استعلام واحد مخزّن مؤقتاً (كانت خمسة استعلامات كاملة كل فتح)
    def _panel_counts():
        row = q("""SELECT
              (SELECT COUNT(*) FROM students WHERE role!='admin' AND telegram_id!=?) AS n_users,
              (SELECT COUNT(*) FROM payment_requests WHERE status='pending') AS n_pend,
              (SELECT COUNT(*) FROM courses WHERE approval='pending') AS n_pcourse,
              (SELECT COUNT(*) FROM courses) AS n_courses,
              (SELECT COUNT(*) FROM courses WHERE approval='approved' AND is_published=1) AS n_live""",
            (ADMIN_ID,), "one")
        return (row["n_users"], row["n_pend"], row["n_pcourse"], row["n_courses"], row["n_live"])
    n, pend, pc, nc, live = cached_counter("admin_panel", _panel_counts)
    facts = [elite_stat("المستخدمون", n, "👥"),
             elite_stat("إجمالي البرامج", nc, "📚"),
             elite_stat("برامج منشورة", live, "📢"),
             elite_stat("مدفوعات تنتظر المراجعة", pend, "💳"),
             elite_stat("دورات تنتظر الاعتماد", pc, "⏳")]
    await send_menu_dashboard(
        update.message,
        elite_card("مركز القيادة والإدارة", "مرحباً بك في منظومة التحكم المركزية",
                   facts, ["✦ راقب الأداء وراجع الطلبات وأدر التجربة التعليمية من مكان واحد.",
                           "✦ اختر مساحة العمل من لوحة الإدارة أدناه."],
                   "التميز يبدأ من الإدارة — أكاديمية لمحة التعليمية", icon="👑", footer_icon="⚡"),
        ADMIN_KB, "admin")


async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ ليس لديك صلاحية دخول لوحة الإدارة.")
        return
    await admin_panel_msg(update, context)

# ------------------------- دليل المستخدمين الموحد -------------------------
async def admin_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not (is_admin(uid) or can(uid, "students")):
        await update.effective_message.reply_text("⛔ ليس لديك صلاحية.")
        return
    def _users_counts():
        row = q("""SELECT
              (SELECT COUNT(*) FROM students WHERE telegram_id!=? AND COALESCE(role,'student')!='admin') AS total,
              (SELECT COUNT(*) FROM students WHERE COALESCE(role,'student')='student' AND telegram_id!=?) AS students,
              (SELECT COUNT(*) FROM students WHERE role='instructor' AND telegram_id!=?) AS trainers,
              (SELECT COUNT(*) FROM students WHERE role='pending_instructor' AND telegram_id!=?) AS pending""",
            (ADMIN_ID, ADMIN_ID, ADMIN_ID, ADMIN_ID), "one")
        return (row["total"], row["students"], row["trainers"], row["pending"])
    total, students, trainers, pending = cached_counter("admin_users", _users_counts)
    rows = q("SELECT id,full_name,role,account_state,telegram_id,phone,created_at FROM students WHERE telegram_id!=? AND COALESCE(role,'student')!='admin' ORDER BY id DESC LIMIT 18", (ADMIN_ID,), "all")
    items=[]
    for r in rows:
        role_label={"student":"طالب","instructor":"مدرب","pending_instructor":"طلب مدرب","supervisor":"مشرف"}.get(r["role"],r["role"] or "مستخدم")
        state={"active":"نشط","banned":"محظور","suspended":"موقوف","review":"مراجعة"}.get(r["account_state"],r["account_state"] or "نشط")
        items.append(f"{r['full_name']}  •  {role_label}  •  {state}\n   🗂 سجل: #{r['id']}  |  🆔 Telegram: {r['telegram_id']}  |  ☎ {r['phone'] or '—'}")
    user_rows=[[InlineKeyboardButton(f"👤 {r['full_name'][:22]} · #{r['id']} · {r['telegram_id']}",callback_data=f"stu:{r['id']}")] for r in rows]
    kb=InlineKeyboardMarkup(user_rows+[[InlineKeyboardButton("🔍 البحث في المستخدمين", style="success", callback_data="stusearch")],
                             [InlineKeyboardButton("👥 الطلاب", style="primary", callback_data="admstu:refresh")]])
    await lux_screen(
        update,
        elite_card("مركز هوية المجتمع", "إدارة جميع الحسابات والأدوار من مكان واحد",
                   [elite_stat("إجمالي المستخدمين",total,"👥"),elite_stat("الطلاب",students,"🎓"),
                    elite_stat("المدربون",trainers,"🧑‍🏫"),elite_stat("طلبات التدريب",pending,"⏳")],
                   items or ["لا توجد حسابات مسجلة بعد."],
                   "أكاديمية لمحة التعليمية • إدارة الأشخاص", icon="👥"), kb=kb)


# ------------------------- الطلاب -------------------------
async def admin_students(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not (is_admin(update.effective_user.id) or can(update.effective_user.id, "students")):
        await update.effective_message.reply_text("⛔ ليس لديك صلاحية.")
        return
    rows = q("SELECT * FROM students WHERE COALESCE(role,'student')='student' AND telegram_id!=? ORDER BY id DESC LIMIT 30",
             (ADMIN_ID,), fetch="all")
    n = q("SELECT COUNT(*) AS c FROM students WHERE COALESCE(role,'student')='student' AND telegram_id!=?", (ADMIN_ID,), "one")["c"]
    n_ban = q("""SELECT COUNT(*) AS c FROM students
                 WHERE COALESCE(role,'student')='student' AND telegram_id!=? AND account_state IN ('banned','suspended')""",
              (ADMIN_ID,), "one")["c"]
    lines = [f"👥 الطلاب ({n} إجمالاً — آخر 30) | ممنوعون: {n_ban}:", ""]
    kb = []
    for display_no, r in enumerate(rows, start=1):
        st = r["account_state"] or "active"
        icon = "🚫" if st == "banned" else ("⏸" if st == "suspended" else ("🧑‍🏫" if r["role"] == "instructor" else "👤"))
        kb.append([InlineKeyboardButton(f"👤 فتح الملف · {r['full_name'][:20]} · #{r['id']} · {r['telegram_id']}", style="primary",callback_data=f"stu:{r['id']}")])
        if st == "review":
            icon = "🛡"
        lines.append(f"{icon} {display_no}. {r['full_name']} — {r['phone'] or '—'} | {r['country'] or '—'} | 🆔 {r['telegram_id']}")
    kb.append([InlineKeyboardButton("🔍 بحث عن طالب", style="success", callback_data="stusearch")])
    kb.append([InlineKeyboardButton("🚫 قائمة الممنوعين", style="primary", callback_data="banlist")])
    kb.append([InlineKeyboardButton("🔄 تحديث", style="primary", callback_data="admstu:refresh")])
    student_rows = []
    for display_no, r in enumerate(rows, start=1):
        st = r["account_state"] or "active"
        state_label = {"active": "نشط", "banned": "محظور", "suspended": "موقوف", "review": "مراجعة"}.get(st, st)
        role_label = "مدرب" if r["role"] == "instructor" else "طالب"
        student_rows.append(f"{display_no:02d} · {r['full_name']}  |  {role_label}  |  {state_label}\n   🗂 رقم السجل: #{r['id']}  •  🆔 Telegram ID: {r['telegram_id']}  •  ☎ {r['phone'] or '—'}")
    await lux_screen(
        update,
        elite_card("دليل مجتمع الأكاديمية", "إدارة حسابات المتعلمين والمدربين",
                   [elite_stat("إجمالي الحسابات", n, "♙"),
                    elite_stat("حسابات موقوفة", n_ban, "⛨"),
                    elite_stat("المعروض حالياً", len(rows), "▤")],
                   student_rows if student_rows else ["لا يوجد طلاب مسجلون حتى الآن."],
                   "استخدم البحث للوصول إلى الملف التفصيلي لأي عضو."),
        kb=InlineKeyboardMarkup(kb))


async def stusearch_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    context.user_data["ps:stu_search"] = True
    await qry.message.reply_text("🔍 أرسل اسم الطالب أو رقم هاتفه أو معرفه أو جزءاً منها:")


def _like_escape(term: str) -> str:
    """تحييد رموز البدل حتى لا توسّع المستخدم نمط البحث (أثر أداء ودقة فقط)."""
    return str(term).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def ps_stu_search(update, context, _payload):
    term = (update.message.text or "").strip()
    context.user_data.pop("ps:stu_search", None)
    like = f"%{_like_escape(term)}%"
    rows = q("""SELECT * FROM students
             WHERE role!='admin' AND telegram_id!=?
             AND (full_name LIKE ? OR phone LIKE ? OR CAST(telegram_id AS TEXT) LIKE ? OR CAST(id AS TEXT) LIKE ?)
             LIMIT 15""", (ADMIN_ID, like, like, like, like), "all")
    if not rows:
        await update.message.reply_text("لا نتائج مطابقة.")
        return
    kb = [[InlineKeyboardButton(f"{i}. 👤 {r['full_name'][:24]} | {r['telegram_id']}", callback_data=f"stu:{r['id']}")]
          for i, r in enumerate(rows, start=1)]
    await update.message.reply_text(f"🔍 النتائج ({len(rows)}):", reply_markup=InlineKeyboardMarkup(kb))


async def stu_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "students")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    s = student_by_id(int(qry.data.split(":")[1]))
    if not s:
        await qry.answer("غير موجود", show_alert=True)
        return
    n_enr = q("SELECT COUNT(*) AS c FROM enrollments WHERE student_id=? AND status='active'", (s["id"],), "one")["c"]
    n_done = q("""SELECT COUNT(*) AS c FROM enrollments e WHERE e.student_id=? AND e.status='active'
               AND (SELECT COUNT(*) FROM lessons WHERE course_id=e.course_id) > 0
               AND (SELECT COUNT(*) FROM lesson_progress lp WHERE lp.student_id=e.student_id
                    AND lp.course_id=e.course_id AND lp.completed_at IS NOT NULL) >= (SELECT COUNT(*) FROM lessons WHERE course_id=e.course_id)""",
               (s["id"],), "one")["c"]
    n_cert = q("SELECT COUNT(*) AS c FROM certificates WHERE telegram_id=?", (s["telegram_id"],), "one")["c"]
    n_exam = q("SELECT COUNT(*) AS c FROM exam_attempts WHERE student_id=? AND finished_at IS NOT NULL", (s["id"],), "one")["c"]
    n_paid = q("SELECT COUNT(*) AS c FROM payment_requests WHERE telegram_id=? AND status='approved'",
               (s["telegram_id"],), "one")["c"]
    paid_sum = q("""SELECT COALESCE(SUM(COALESCE(pay_amount,amount)),0) AS s FROM payment_requests
                WHERE telegram_id=? AND status='approved'""", (s["telegram_id"],), "one")["s"]
    avail, pending, cur = wallet_summary(s["id"])
    ref = student_by_id(s["referred_by"]) if s["referred_by"] else None
    role = {"student": "طالب", "instructor": "مدرب 🧑‍🏫", "admin": "إدارة 👑",
            "supervisor": "مشرف 🛡", "pending_instructor": "بانتظار اعتماد المدربية ⏳"}.get(s["role"], s["role"])
    st = s["account_state"] or "active"
    st_txt = {"active": "نشط ✅", "banned": "محظور 🚫", "suspended": "موقوف مؤقتاً ⏸",
              "review": "قيد المراجعة 🛡"}.get(st, st)
    kb = []
    if st in ("banned", "suspended"):
        kb.append([InlineKeyboardButton("🟢 فك الحظر / إعادة تفعيل", style="success", callback_data=f"unban:{s['id']}")])
        if s["ban_reason"]:
            kb.append([InlineKeyboardButton("📋 تفاصيل الإيقاف", style="primary", callback_data=f"binfo:{s['id']}")])
    else:
        kb.append([InlineKeyboardButton("🚫 حظر / إيقاف مؤقت", style="danger", callback_data=f"ban:{s['id']}")])
        if st != "review":
            kb.append([InlineKeyboardButton("🛡 وضع قيد المراجعة", style="danger", callback_data=f"sreview:{s['id']}")])
        else:
            kb.append([InlineKeyboardButton("🟢 إعادة تفعيل الحساب", style="success", callback_data=f"unban:{s['id']}")])
    if s["role"] in ("student", "pending_instructor"):
        kb.append([InlineKeyboardButton("🧑‍🏫 ترقية إلى مدرب (اتفاقية نسبة)", style="success", callback_data=f"insagree:{s['id']}")])
    kb.append([InlineKeyboardButton("💳 سجل مدفوعاته", style="primary", callback_data=f"stupay:{s['id']}")])
    if is_admin(qry.from_user.id) and s["role"] != "admin" and int(s["telegram_id"]) != int(ADMIN_ID):
        kb.append([InlineKeyboardButton("🗑 حذف حساب الطالب نهائياً", style="danger", callback_data=f"studel:{s['id']}")])
    kb.append([InlineKeyboardButton("🔙 قائمة الطلاب", style="primary", callback_data="admstu:refresh")])
    ban_line = ""
    if st in ("banned", "suspended"):
        ban_line = (f"\n⛔ الحالة: {st_txt}\nالسبب: {s['ban_reason'] or '—'}\n"
                    f"حتى: {s['ban_until'] or 'غير محدد (دائم)'}\n")
    profile_facts = [elite_stat("رقم السجل الداخلي", f"#{s['id']}", "🗂"),
                     elite_stat("معرّف Telegram", str(s["telegram_id"]), "🆔"),
                     elite_stat("الاسم", s["full_name"], "♙"),
                     elite_stat("الدور", role, "✧"),
                     elite_stat("الحالة", st_txt, "◈"),
                     elite_stat("تاريخ الانضمام", s["created_at"], "◷"),
                     elite_stat("الهاتف", s["phone"] or "غير مسجل", "☎"),
                     elite_stat("الدولة", s["country"] or "غير محددة", "◎")]
    profile_body = [elite_stat("الدورات النشطة", n_enr, "▤"),
                    elite_stat("الدورات المكتملة", n_done, "◆"),
                    elite_stat("محاولات الاختبارات", n_exam, "✎"),
                    elite_stat("الشهادات", n_cert, "🏆"),
                    elite_stat("المشتريات المعتمدة", f"{n_paid} · {fmt_amt(paid_sum)} {cur}", "◇"),
                    elite_stat("المحفظة", f"{fmt_amt(avail)} {cur} متاح · {fmt_amt(pending)} معلق", "▣")]
    if s["specialty"]:
        # V15.0.0 — تهريب إلزامي: كان النص الحر يمر بوسومه المتوازنة فيصبح رابطاً حياً داخل بطاقة الإدارة
        profile_body.insert(0, "التخصص: " + _elite_esc(str(s['specialty'])[:120]))
    if ref:
        profile_body.insert(0, f"الإحالة بواسطة: {_elite_esc(ref['full_name'])}")
    if ban_line:
        profile_body.append(_elite_esc(ban_line.strip()))
    # أزرار اتصال مباشرة: Telegram ID واسم المستخدم والهاتف.
    kb.insert(0,[InlineKeyboardButton(f"🆔 فتح حساب Telegram · {s['telegram_id']}", style="primary",url=f"tg://user?id={s['telegram_id']}")])
    if s["username"]:
        kb.insert(1,[InlineKeyboardButton(f"🔗 @{s['username']}", style="primary",url=f"https://t.me/{s['username']}")])
    if s["phone"]:
        phone_url="tg://resolve?phone="+re.sub(r"[^0-9]","",str(s["phone"]))
        kb.insert(2,[InlineKeyboardButton(f"☎ اتصال · {s['phone']}", style="primary",url=phone_url)])
    await swap(qry, elite_card("الملف الأكاديمي", f"{s['full_name']} · @{s['username'] or 'بدون اسم مستخدم'}",
                               profile_facts, profile_body,
                               "ملف إداري موثق — أكاديمية لمحة التعليمية"), InlineKeyboardMarkup(kb))


async def studel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("الحذف متاح للمدير الأساسي فقط", show_alert=True)
        return
    try:
        sid = int(qry.data.split(":")[1])
    except (ValueError, IndexError):
        await qry.message.reply_text("تعذر تحديد حساب الطالب.")
        return
    student = student_by_id(sid)
    if not student:
        await qry.message.reply_text("الطالب غير موجود.")
        return
    if int(student["telegram_id"]) == int(ADMIN_ID) or student["role"] == "admin":
        await qry.answer("هذا الحساب محمي ولا يمكن حذفه.", show_alert=True)
        return
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("⚠️ تأكيد الحذف النهائي", style="danger", callback_data=f"studel2:{sid}")],
        [InlineKeyboardButton("🔙 إلغاء والعودة للملف", style="danger", callback_data=f"stu:{sid}")]
    ])
    await qry.message.reply_text(
        f"⚠️ هل تريد حذف حساب «{student['full_name']}» نهائياً؟\n\n"
        "سيُحذف ملفه وبياناته التعليمية والشخصية ورسائل تذاكره وإشعاراته.\n"
        "ستُنشأ نسخة احتياطية سليمة قبل التنفيذ.\n"
        "ستبقى سجلات المدفوعات والاستردادات والمحفظة والتدقيق المالي محفوظة.",
        reply_markup=kb)


async def studel2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("الحذف متاح للمدير الأساسي فقط", show_alert=True)
        return
    try:
        sid = int(qry.data.split(":")[1])
        backup, counts, full_name = _delete_student_safely(sid)
        total = sum(counts.values())
        await qry.message.reply_text(
            f"✅ تم حذف حساب «{full_name}» نهائياً.\n"
            f"السجلات الشخصية والتعليمية المحذوفة: {total}.\n"
            f"النسخة الاحتياطية السليمة: {backup}\n"
            "تم الحفاظ على السجلات المالية والتدقيقية.")
    except Exception as exc:
        log.exception("فشل حذف الطالب من callback %s", qry.data)
        await qry.message.reply_text(f"❌ لم يتم حذف الحساب.\nالسبب: {str(exc)[:700]}\nلم تُعتمد أي تغييرات جزئية.")


async def ban_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """حظر/إيقاف مؤقت مع سبب ومدة (حالة شبه محادثة) — الحظر تغيير حالة فقط ولا يُحذف أي سجل."""
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "students")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    try:
        s = student_by_id(int(qry.data.split(":")[1]))
    except (ValueError, IndexError):
        await qry.answer("تعذر تحديد الحساب.", show_alert=True)
        return
    if not s:
        return
    if int(s["telegram_id"]) == int(ADMIN_ID) or (s["role"] or "").strip().lower() == "admin":
        await qry.answer("هذا حساب إداري محمي ولا يمكن حظره.", show_alert=True)
        return
    context.user_data["ps:ban"] = {"sid": s["id"], "stage": 1}
    await qry.message.reply_text(
        f"🚫 حظر/إيقاف الطالب: {s['full_name']}\n"
        "أرسل سبب الحظر (سيُسجل ويُبلغ للطالب)، أو أرسل «-» لبدونه:")


async def admin_instructors(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("للإدارة فقط.")
        return
    pending = q("SELECT * FROM students WHERE role='pending_instructor' ORDER BY id", fetch="all")
    ins = q("SELECT * FROM students WHERE role='instructor' ORDER BY id", fetch="all")
    # عدد دورات كل مدرب في استعلام واحد (كان استعلاماً لكل مدرب)
    course_counts = {}
    if ins:
        ids = [r["id"] for r in ins]
        marks = ",".join("?" for _ in ids)
        for r in q(f"SELECT instructor_id, COUNT(*) AS c FROM courses WHERE instructor_id IN ({marks}) GROUP BY instructor_id",
                   tuple(ids), "all"):
            course_counts[r["instructor_id"]] = r["c"]
    lines = ["🧑‍🏫 إدارة المدربين", ""]
    kb = [[InlineKeyboardButton("➕ إضافة مدرب بالـ ID", style="primary", callback_data="insadd")]]
    if pending:
        lines.append("⏳ طلبات بانتظار الاعتماد:")
        for r in pending:
            lines.append(f"• {r['full_name']}\n  🗂 رقم السجل: #{r['id']}  |  🆔 Telegram ID: {r['telegram_id']}\n  ☎ الهاتف: {r['phone'] or '—'}  |  التخصص: {r['specialty'] or '—'}")
            lines.append(f"  {r['bio'] or ''}")
            kb.append([InlineKeyboardButton(f"✅ قبول: {r['full_name'][:20]}", style="success",
                                            callback_data=f"insap:{r['id']}:ok"),
                       InlineKeyboardButton("❌", style="danger", callback_data=f"insap:{r['id']}:no")])
        lines.append("")
    if ins:
        lines.append(f"المدربون المعتمدون ({len(ins)}) — نسبتهم:")
        for r in ins:
            n = course_counts.get(r["id"], 0)
            pct = fmt_amt(r["commission_percent"]) if r["commission_percent"] is not None \
                else f"{fmt_amt(get_setting('instructor_share', '50'))} (عامة)"
            lines.append(f"• {r['full_name']}\n  🗂 رقم السجل: #{r['id']}  |  🆔 Telegram ID: {r['telegram_id']}  |  ☎ {r['phone'] or '—'}\n  📚 {n} دورة — النسبة: {pct}%")
            setting = q("SELECT auto_approve_courses FROM instructor_settings WHERE instructor_id=?", (r["id"],), "one")
            auto_label = "⚡ الاعتماد التلقائي: مفعّل" if setting and setting["auto_approve_courses"] else "⚡ الاعتماد التلقائي: متوقف"
            kb.append([InlineKeyboardButton(f"👤 ملف {r['full_name'][:18]} · #{r['id']}", style="primary",callback_data=f"stu:{r['id']}")])
            kb.append([InlineKeyboardButton(f"🆔 Telegram · {r['telegram_id']}", style="primary",url=f"tg://user?id={r['telegram_id']}")])
            if r["username"]: kb.append([InlineKeyboardButton(f"🔗 @{r['username']}", style="primary",url=f"https://t.me/{r['username']}")])
            if r["phone"]: kb.append([InlineKeyboardButton(f"☎ {r['phone']}", style="primary",url="tg://resolve?phone="+re.sub(r"[^0-9]","",str(r["phone"])))])
            kb.append([InlineKeyboardButton(f"٪ نسبة {r['full_name'][:16]}", style="primary", callback_data=f"insrate:{r['id']}"),
                       InlineKeyboardButton("⬇️ إرجاع طالباً", style="danger", callback_data=f"insdown:{r['id']}")])
            kb.append([InlineKeyboardButton(auto_label, callback_data=f"insauto:{r['id']}")])
    else:
        lines.append("لا يوجد مدربون معتمدون بعد.")
    await lux_screen(update, "\n".join(lines), kb=InlineKeyboardMarkup(kb))


async def insauto_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    try:
        sid = int(qry.data.split(":")[1])
    except Exception:
        await qry.answer("مدرب غير صالح", show_alert=True)
        return
    instructor = student_by_id(sid)
    if not instructor or instructor["role"] != "instructor":
        await qry.answer("المدرب غير موجود أو غير معتمد", show_alert=True)
        return
    current = q("SELECT auto_approve_courses FROM instructor_settings WHERE instructor_id=?", (sid,), "one")
    new_value = 0 if current and current["auto_approve_courses"] else 1
    q("""INSERT INTO instructor_settings(instructor_id,auto_approve_courses,is_active,updated_at)
         VALUES(?,?,1,?) ON CONFLICT(instructor_id) DO UPDATE SET
         auto_approve_courses=excluded.auto_approve_courses, updated_at=excluded.updated_at""",
      (sid, new_value, now()))
    _v12_audit(qry.from_user.id, "instructor_auto_course_approval_changed", "instructor", sid)
    await qry.message.reply_text(f"⚡ الاعتماد التلقائي لدورات {instructor['full_name']}: {'مفعّل' if new_value else 'متوقف'}.")


async def insap_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """اعتماد طلب تدريب — يمر عبر شاشة اتفاقية النسبة قبل الترقية."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    _, sid, action = qry.data.split(":")
    s = student_by_id(int(sid))
    if not s:
        return
    if action == "ok":
        await show_instructor_agreement(update, context, s)
    else:
        q("UPDATE students SET role='student' WHERE id=?", (s["id"],))
        alog(qry.from_user.id, "instructor_reject", f"student:{s['id']}", s["full_name"])
        await qry.message.reply_text(f"❌ رُفض طلب {s['full_name']}.")
        await notify(context.bot, s["telegram_id"],
               "نأسف، لم يُعتمد طلب المدربية حالياً. يمكنك التقدم مجدداً لاحقاً بعد اكتساب المزيد من الخبرة.")

# ------------------------- إدارة الدورات -------------------------
async def admin_courses(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = courses_all()
    if not rows:
        await update.message.reply_text("لا توجد دورات بعد. استخدم «✨ إضافة دورة».")
        return
    kb = []
    for display_no, c in enumerate(rows[:30], start=1):
        icon = "✅" if c["approval"] == "approved" else ("⏳" if c["approval"] == "pending" else "❌")
        pub = "📢" if c["is_published"] else "🔒"
        kb.append([InlineKeyboardButton(f"{icon}{pub} {display_no}. {c['title'][:26]}",
                                        callback_data=f"acrs:{c['id']}")])
    await lux_screen(
        update,
        elite_card("إدارة البرامج التعليمية", "نظرة شاملة على محتوى الأكاديمية",
                   [elite_stat("إجمالي البرامج", len(rows), "📚"),
                    elite_stat("بانتظار الاعتماد", sum(1 for c in rows if c["approval"] == "pending"), "⏳"),
                    elite_stat("منشورة", sum(1 for c in rows if c["is_published"]), "📢")],
                   ["✦ اختر أي برنامج لعرض تفاصيله وإدارة النشر والتسعير والمحتوى والدروس."],
                   "لوحة تحكم الأكاديمية — أكاديمية لمحة التعليمية", icon="📚"),
        kb=InlineKeyboardMarkup(kb))


async def admin_pending_courses(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = q("SELECT * FROM courses WHERE approval='pending' ORDER BY id", fetch="all")
    if not rows:
        await update.message.reply_text("لا توجد دورات بانتظار الاعتماد ✅")
        return
    kb = []
    lines = ["⏳ دورات بانتظار الاعتماد:", ""]
    for c in rows:
        ins = student_by_id(c["instructor_id"]) if c["instructor_id"] else None
        lines.append(f"#{c['id']} — {c['title']}\nالمدرب: {ins['full_name'] if ins else '—'}")
        kb.append([InlineKeyboardButton(f"✅ اعتماد ونشر #{c['id']}", style="success", callback_data=f"cappr:{c['id']}:ok"),
                   InlineKeyboardButton("❌ رفض", style="danger", callback_data=f"cappr:{c['id']}:no")])
    await lux_screen(
        update,
        elite_card("مراجعة واعتماد البرامج", "توجد برامج بانتظار قرار الإدارة",
                   [elite_stat("طلبات الاعتماد", len(rows), "◷")], lines[2:],
                   "راجع المحتوى ثم اختر قرار الاعتماد لكل برنامج."),
        kb=InlineKeyboardMarkup(kb))


async def acrs_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    course = course_by_id(int(qry.data.split(":")[1]))
    if not course:
        await qry.answer("غير موجودة", show_alert=True)
        return
    n_enr = q("SELECT COUNT(*) AS c FROM enrollments WHERE course_id=? AND status='active'",
              (course["id"],), "one")["c"]
    status = {"approved": "معتمدة", "pending": "بانتظار الاعتماد", "rejected": "مرفوضة"}.get(course["approval"], course["approval"])
    kb = []
    if course["approval"] == "pending":
        kb.append([InlineKeyboardButton("✅ اعتماد ونشر", style="success", callback_data=f"cappr:{course['id']}:ok"),
                   InlineKeyboardButton("❌ رفض", style="danger", callback_data=f"cappr:{course['id']}:no")])
    else:
        kb.append([InlineKeyboardButton("📢 نشر" if not course["is_published"] else "🔒 إخفاء", style="success",
                                        callback_data=f"cpub:{course['id']}")])
    kb.append([InlineKeyboardButton("💰 تعديل السعر", style="primary", callback_data=f"cprice:{course['id']}"),
               InlineKeyboardButton("🖼 الغلاف", style="primary", callback_data=f"ccov:{course['id']}")])
    kb.append([InlineKeyboardButton("✏️ العنوان", style="primary", callback_data=f"cedit:{course['id']}:title"),
               InlineKeyboardButton("📝 الوصف", style="primary", callback_data=f"cedit:{course['id']}:description")])
    kb.append([InlineKeyboardButton("🎯 الأهداف", style="primary", callback_data=f"cedit:{course['id']}:goals"),
               InlineKeyboardButton("⏱ الساعات", style="primary", callback_data=f"cedit:{course['id']}:hours")])
    kb.append([InlineKeyboardButton("👥 المقاعد", style="primary", callback_data=f"cseats:{course['id']}"),
               InlineKeyboardButton("🗓 نافذة التسجيل", style="primary", callback_data=f"cregw:{course['id']}")])
    kb.append([InlineKeyboardButton("✨ فئة الاشتراكات", style="primary", callback_data=f"ctier:{course['id']}:open"),
               InlineKeyboardButton("🏆 شهادات حضور", style="primary", callback_data=f"acert:{course['id']}")])
    kb.append([InlineKeyboardButton("📖 الدروس والوحدات", style="primary", callback_data=f"ales:{course['id']}")])
    kb.append([InlineKeyboardButton("📥 سياسة ترخيص التنزيل", style="primary", callback_data=f"dlpolicy:{course['id']}")])
    kb.append([InlineKeyboardButton("🗄 أرشفة" if not course["archived"] else "♻️ استعادة من الأرشيف", style="primary",
                                    callback_data=f"carch:{course['id']}")])
    kb.append([InlineKeyboardButton("🗑 حذف الدورة", style="danger", callback_data=f"cdel:{course['id']}")])
    kb.append([InlineKeyboardButton("🔙 قائمة الدورات", style="primary", callback_data="acrback")])
    n_enr_note = f"\n👨‍🎓 المسجلون: {n_enr}"
    if course["seats"]:
        n_enr_note += f" من مقاعد ({course['seats']}) — المتاح: {max(course['seats'] - n_enr, 0)}"
    reg = course_registration_state(course)
    if reg:
        n_enr_note += f"\n🗓 التسجيل: {reg}"
    await swap(qry,
               course_card_text(course) +
               f"\n\nالحالة: {status}" + (" | منشورة 📢" if course["is_published"] else " | مخفية 🔒") +
               (" | مؤرشفة 🗄" if course["archived"] else "") +
               n_enr_note,
               InlineKeyboardMarkup(kb))


async def acrback_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    await admin_courses_msg(qry)


async def admin_courses_msg(qry):
    rows = courses_all()
    if not rows:
        await swap(qry, "لا توجد دورات بعد.")
        return
    kb = [[InlineKeyboardButton(f"#{c['id']} {c['title'][:28]}", callback_data=f"acrs:{c['id']}")]
          for c in rows[:30]]
    await swap(qry, f"📚 إدارة الدورات ({len(rows)}):", InlineKeyboardMarkup(kb))


async def cpub_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    course = course_by_id(int(qry.data.split(":")[1]))
    if not course:
        return
    new_val = 0 if course["is_published"] else 1
    q("UPDATE courses SET is_published=? WHERE id=?", (new_val, course["id"]))
    if new_val:
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("📣 إشعار جميع الطلاب", style="primary", callback_data=f"cnotif:{course['id']}")],
                                   [InlineKeyboardButton("🚫 تخطي", style="primary", callback_data="noop")]])
        await qry.message.reply_text(
            f"📢 نُشرت دورة «{course['title']}» وأصبحت متاحة.\nهل تُشعر الطلاب بذلك؟", reply_markup=kb)
    else:
        await qry.message.reply_text(f"🔒 أُخفيت دورة «{course['title']}» عن الطلاب.")


async def cnotif_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    # V15.0.0 — حارس ملكي: كان أي حساب يبث للجميع بزر مزيف (بلا فحص ولا صلاحية)
    if not is_admin(qry.from_user.id):
        await qry.answer("هذا الإجراء للإدارة فقط", show_alert=True)
        return
    await qry.answer("جارٍ الإرسال…")
    course = course_by_id(int(qry.data.split(":")[1]))
    if not course:
        return
    if not (course["is_published"] and course["approval"] == "approved"):
        await qry.answer("الدورة غير منشورة بعد — لا إشعار", show_alert=True)
        return
    price = "مجانية 🎁" if not course["price"] else money(course["price"])
    # V14.5.0: إشعار الطالبات فقط — لا يصل أبداً للمدرب أو الإدارة أو المشرفين
    note = EliteHTML(
        "📣 <b>دورة جديدة في أكاديمية لمحة التعليمية</b>\n\n"
        f"📚 <b>{_elite_esc(course['title'])}</b>\n"
        f"💰 السعر: {_elite_esc(price)}\n"
        f"🏷 المستوى: {_elite_esc(LEVELS.get(course['level'] or 'beginner', ''))}\n\n"
        "افتح البوت ← ✨📚 استكشف الدورات للتفاصيل والالتحاق.")
    sent, failed = await broadcast_all(context.bot, note)
    await qry.message.reply_text(f"📬 أُرسل الإشعار للطلاب فقط: {sent} ناجح / {failed} فشل.")


async def cappr_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    _, cid, action = qry.data.split(":")
    course = course_by_id(int(cid))
    if not course:
        return
    if action == "ok":
        q("UPDATE courses SET approval='approved', is_published=1 WHERE id=?", (course["id"],))
        await qry.message.reply_text(f"✅ اعتُمدت دورة «{course['title']}» ونُشرت.")
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("📣 إشعار الطلاب", style="primary", callback_data=f"cnotif:{course['id']}")]])
        await qry.message.reply_text("هل تُشعر الطلاب بالدورة الجديدة؟", reply_markup=kb)
        if course["instructor_id"]:
            ins = student_by_id(course["instructor_id"])
            if ins:
                await notify(context.bot, ins["telegram_id"],
                       f"🎉 اعتُمدت دورتك «{course['title']}» ونُشرت للطلاب!\n"
                       "أضف الدروس من «➕ إضافة درس».")
    else:
        context.user_data["ps:crej"] = int(cid)
        await qry.message.reply_text("اكتب سبب رفض الدورة ليراه المدرب:")


async def ps_crej(update, context, cid):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:crej", None)
    course = course_by_id(cid)
    if not course:
        return
    q("UPDATE courses SET approval='rejected' WHERE id=?", (cid,))
    await update.message.reply_text(f"❌ رُفضت دورة «{course['title']}» وأُبلغ المدرب بالسبب.")
    if course["instructor_id"]:
        ins = student_by_id(course["instructor_id"])
        if ins:
            await notify(context.bot, ins["telegram_id"],
                   f"رُفضت دورة «{course['title']}» لسبب:\n{text}\n\n"
                   "عدّلها وقدمها من جديد عبر «📚 دوراتي».")


async def cprice_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    context.user_data["ps:price_edit"] = int(qry.data.split(":")[1])
    pc = pricing_currency()
    await qry.message.reply_text(
        f"💰 أرسل السعر الجديد بعملة التسعير ({currency_display(pc)})، أو 0 لجعلها مجانية:")


async def ps_price_edit(update, context, cid):
    raw = (update.message.text or "").strip().replace(",", ".")
    context.user_data.pop("ps:price_edit", None)
    try:
        price = float(raw)
        if price < 0 or price > 100000000:
            raise ValueError
    except ValueError:
        await update.message.reply_text("سعر غير صحيح. أعد المحاولة من بطاقة الدورة.")
        return
    q("UPDATE courses SET price=? WHERE id=?", (price, cid))
    course = course_by_id(cid)
    await update.message.reply_text(
        f"✅ صار سعر «{course['title']}»: {'مجانية' if not price else money(price)}")


async def ccov_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    context.user_data["ps:cover_edit"] = int(qry.data.split(":")[1])
    await qry.message.reply_text("🖼 أرسل صورة الغلاف الجديدة الآن (photo):")


async def ctier_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    _, cid, action = qry.data.split(":")
    cid = int(cid)
    if action == "open":
        kb = [[InlineKeyboardButton(t, callback_data=f"ctier:{cid}:{n}")]
              for n, t in TIERS.items()]
        kb.append([InlineKeyboardButton("🔙", style="primary", callback_data=f"acrs:{cid}")])
        await swap(qry, "✨ اختر فئة الاشتراك التي تتيح هذه الدورة مجاناً لأعضائها:",
                   InlineKeyboardMarkup(kb))
        return
    q("UPDATE courses SET sub_tier=? WHERE id=?", (int(action), cid))
    course = course_by_id(cid)
    await qry.message.reply_text(
        f"✅ صارت «{course['title']}»: {TIERS[int(action)]}")


def _table_columns(con, table):
    exists = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    return {r["name"] for r in con.execute(f'PRAGMA table_info("{table}")')} if exists else set()


def _delete_where_if_present(con, table, column, value):
    """حذف مشروط بوجود الجدول والعمود الفعليين، وإرجاع عدد الصفوف."""
    cols = _table_columns(con, table)
    if column not in cols:
        return 0
    return con.execute(f'DELETE FROM "{table}" WHERE "{column}"=?', (value,)).rowcount


def _delete_course_safely(course_id, make_backup=True):
    """حذف دورة ومحتواها التابع فقط؛ يبقي سجلات الدفع والتدقيق المالي."""
    backup = backup_db("before_course_delete") if make_backup else "bulk-backup"
    if not backup:
        raise RuntimeError("لم تُنشأ نسخة احتياطية سليمة؛ أُلغي الحذف دون تغيير البيانات.")
    con = sqlite3.connect(DB, timeout=60)
    con.row_factory = sqlite3.Row
    counts = {}
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN IMMEDIATE")
        course = con.execute("SELECT id FROM courses WHERE id=?", (course_id,)).fetchone()
        if not course:
            raise LookupError("الدورة غير موجودة أو حُذفت مسبقاً.")
        def d(table, col, val):
            n = _delete_where_if_present(con, table, col, val)
            if n:
                counts[table] = counts.get(table, 0) + n
            return n
        # طلبات الشهادات مرتبطة بالدورة وبالشهادة عبر قيود RESTRICT؛
        # احذف الطلبات أولاً قبل حذف سجلات الشهادات أو الدورة.
        d("certificate_requests", "course_id", course_id)
        d("course_download_requests", "course_id", course_id)
        d("course_download_licenses", "course_id", course_id)
        d("course_download_policies", "course_id", course_id)
        # الجداول التابعة المباشرة للدورة
        # المفضلة مرتبطة بمعرّف الدرس وليس بمعرّف الدورة؛ نحذفها عبر قائمة الدروس.
        lesson_ids = [r[0] for r in con.execute("SELECT id FROM lessons WHERE course_id=?", (course_id,))] if "course_id" in _table_columns(con, "lessons") else []
        for lesson_id in lesson_ids:
            d("favorites", "lesson_id", lesson_id)
        # نتائج الاختبارات القديمة مرتبطة بمعرّف الاختبار القصير quiz_id.
        quiz_ids = [r[0] for r in con.execute("SELECT id FROM quizzes WHERE course_id=?", (course_id,))] if "course_id" in _table_columns(con, "quizzes") else []
        for quiz_id in quiz_ids:
            d("results", "quiz_id", quiz_id)
        for table in ("lesson_progress", "favorites", "reviews", "enrollments",
                      "path_courses", "live_classes", "attendance", "certificates",
                      "lessons", "course_modules", "quizzes"):
            d(table, "course_id", course_id)
        d("lesson_notes", "course_id", course_id)  # V15.0.0: ملاحظات الدروس كانت تتيمة
        # الاختبارات وأسئلتها ومحاولاتها
        exams = [r[0] for r in con.execute("SELECT id FROM exams WHERE course_id=?", (course_id,))] if "course_id" in _table_columns(con, "exams") else []
        for exam_id in exams:
            d("exam_retake_requests", "exam_id", exam_id)
            d("exam_questions", "exam_id", exam_id)
            d("exam_attempts", "exam_id", exam_id)
        d("exams", "course_id", course_id)
        # الواجبات وتسليماتها
        assignment_ids = [r[0] for r in con.execute("SELECT id FROM assignments WHERE course_id=?", (course_id,))] if "course_id" in _table_columns(con, "assignments") else []
        for assignment_id in assignment_ids:
            d("assignment_subs", "assignment_id", assignment_id)
        d("assignments", "course_id", course_id)
        # جلسات الحضور وسجلاتها
        session_ids = [r[0] for r in con.execute("SELECT id FROM attendance_sessions WHERE course_id=?", (course_id,))] if "course_id" in _table_columns(con, "attendance_sessions") else []
        for session_id in session_ids:
            d("attendance", "session_id", session_id)
        d("attendance_sessions", "course_id", course_id)
        # مسارات التعلم المرتبطة بالدورة: تزال وصلة الدورة فقط ولا يُحذف المسار.
        # لا نحذف payment_requests/refunds/wallet_tx/finance_log لأنها سجلات مالية/تدقيقية.
        d("courses", "id", course_id)
        con.commit()
        return backup, counts
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _delete_student_safely(student_id, make_backup=True):
    """حذف نهائي آمن مع اكتشاف علاقات FK؛ يحتفظ فقط بأثر مالي منزوع الهوية عند وجود سحوبات."""
    backup = backup_db("before_student_delete") if make_backup else "bulk-backup"
    if not backup:
        raise RuntimeError("لم تُنشأ نسخة احتياطية سليمة؛ أُلغي الحذف دون تغيير البيانات.")
    con = sqlite3.connect(DB, timeout=60)
    con.row_factory = sqlite3.Row
    counts = {}
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN IMMEDIATE")
        student = con.execute(
            "SELECT id, telegram_id, role, full_name FROM students WHERE id=?", (student_id,)
        ).fetchone()
        if not student:
            raise LookupError("الحساب غير موجود أو حُذف مسبقاً.")
        if int(student["telegram_id"]) == int(ADMIN_ID) or (student["role"] or "").lower() == "admin":
            raise PermissionError("حماية الأمان: لا يمكن حذف حساب المدير الأساسي أو أي حساب بدور إدارة.")
        tid = student["telegram_id"]

        def d(table, col, val):
            n = _delete_where_if_present(con, table, col, val)
            if n:
                counts[table] = counts.get(table, 0) + n
            return n

        # اجمع كل علاقات المفاتيح الأجنبية الفعلية قبل الحذف؛ لا نعتمد على قائمة ثابتة ناقصة.
        fk_refs = []
        table_names = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )]
        for table in table_names:
            for fk in con.execute(f'PRAGMA foreign_key_list("{table}")'):
                if fk["table"] == "students":
                    fk_refs.append((table, fk["from"], fk["on_delete"]))

        # بيانات الدعم والمحتوى الشخصي.
        ticket_ids = [r[0] for r in con.execute(
            "SELECT id FROM tickets WHERE student_id=? OR telegram_id=?", (student_id, tid)
        )] if _table_columns(con, "tickets") else []
        for ticket_id in ticket_ids:
            d("ticket_msgs", "ticket_id", ticket_id)
        d("tickets", "student_id", student_id)
        d("tickets", "telegram_id", tid)
        for table, col in (("lesson_progress", "student_id"), ("favorites", "student_id"),
                           ("reviews", "student_id"), ("enrollments", "student_id"),
                           ("subscriptions", "student_id"), ("exam_attempts", "student_id"),
                           ("assignment_subs", "student_id"), ("attendance", "student_id"),
                           ("competition_entries", "student_id")):
            d(table, col, student_id)
        d("results", "telegram_id", tid)
        d("certificates", "telegram_id", tid)
        d("notifications", "telegram_id", tid)
        d("referrals", "referrer_id", student_id)
        d("referrals", "invited_telegram_id", tid)
        d("ticket_msgs", "sender_telegram_id", tid)
        # V15.0.0 — تنظيف يتائم كان يُترك إلى الأبد: اعتمادات الإعادة، ملاحظات الدروس،
        # محادثات الدعم المباشر، وسائل سحب الإحالة.
        d("exam_retake_requests", "student_id", student_id)
        d("exam_retake_requests", "telegram_id", tid)
        d("lesson_notes", "student_id", student_id)
        chat_ids = [r[0] for r in con.execute(
            "SELECT id FROM academy_chat_threads WHERE student_id=?", (student_id,)
        )] if _table_columns(con, "academy_chat_threads") else []
        for chat_id_ in chat_ids:
            d("academy_chat_messages", "thread_id", chat_id_)
        d("academy_chat_threads", "student_id", student_id)
        d("referral_payout_methods", "student_id", student_id)
        # حركات المحفظة: تُحفظ إن وُجد سحب مدفوع/معلّق (أثر مالي مرتبط بحساب مجهّل)،
        # وإلا تُحذف كاملة — كانت تتيمة دائماً في مسار الحذف العادي.
        wallet_paid_n = con.execute(
            "SELECT COUNT(*) FROM wallet_tx WHERE student_id=? AND kind='withdrawal' AND status IN ('paid','requested')",
            (student_id,)).fetchone()[0] if _table_columns(con, "wallet_tx") else 0
        if not wallet_paid_n:
            d("wallet_tx", "student_id", student_id)

        # طلبات الشهادات ليست قيوداً مالية؛ تُحذف إن كان الحساب طالباً أو مدرباً فيها.
        d("certificate_requests", "student_id", student_id)
        d("certificate_requests", "instructor_id", student_id)
        d("course_download_requests", "student_id", student_id)
        d("course_download_licenses", "student_id", student_id)
        d("instructor_settings", "instructor_id", student_id)

        # الاحتفاظ بسجل طلبات السحب لأغراض التدقيق دون إبقاء بيانات وسيلة الصرف.
        payout_ids = [r[0] for r in con.execute(
            "SELECT id FROM instructor_payout_methods WHERE instructor_id=?", (student_id,)
        )] if _table_columns(con, "instructor_payout_methods") else []
        has_withdrawals = False
        for payout_id in payout_ids:
            has_withdrawals = has_withdrawals or bool(con.execute(
                "SELECT 1 FROM instructor_withdrawal_requests WHERE payout_method_id=? LIMIT 1",
                (payout_id,)
            ).fetchone())
        if has_withdrawals:
            for payout_id in payout_ids:
                con.execute("""UPDATE instructor_payout_methods SET provider_name='بيانات محذوفة',
                    account_holder='محذوف', account_identifier='محذوف', phone_number='',
                    extra_details='', is_active=0, updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                    (payout_id,))
                counts["instructor_payout_methods_anonymized"] = counts.get("instructor_payout_methods_anonymized", 0) + 1
        else:
            d("instructor_payout_methods", "instructor_id", student_id)

        # فك إسناد المحتوى العام بدلاً من حذفه.
        for table, col in (("courses", "instructor_id"), ("assignments", "created_by"),
                           ("live_classes", "created_by"), ("library_items", "added_by"),
                           ("competitions", "created_by")):
            if col in _table_columns(con, table):
                con.execute(f'UPDATE "{table}" SET "{col}"=NULL WHERE "{col}"=?', (student_id,))
        if "referred_by" in _table_columns(con, "students"):
            con.execute("UPDATE students SET referred_by=NULL WHERE referred_by=?", (student_id,))

        # إذا بقيت مراجع مالية/تدقيقية لا تسمح بحذف صف الطالب، نحوله إلى سجل مجهّل
        # غير قابل للدخول؛ وإلا نحذف صف الحساب فعلياً. لا تُخفى أي علاقة FK غير معالجة.
        remaining = []
        for table, col, on_delete in fk_refs:
            if table in ("instructor_withdrawal_requests", "instructor_payout_methods"):
                continue  # أثر مالي محفوظ مع إخفاء وسيلة الصرف عند الحاجة.
            if _table_columns(con, table) and con.execute(
                f'SELECT 1 FROM "{table}" WHERE "{col}"=? LIMIT 1', (student_id,)
            ).fetchone():
                remaining.append((table, col))
        if remaining:
            raise sqlite3.IntegrityError("مراجع حساب غير معالجة: " + ", ".join(f"{t}.{c}" for t,c in remaining))

        withdrawal_count = con.execute(
            "SELECT COUNT(*) FROM instructor_withdrawal_requests WHERE instructor_id=?", (student_id,)
        ).fetchone()[0] if _table_columns(con, "instructor_withdrawal_requests") else 0
        if withdrawal_count or wallet_paid_n:
            # تبقى هوية داخلية مجهّلة فقط حتى لا تنكسر السجلات المالية؛ تُمحى بيانات تيليجرام والاسم.
            con.execute("""UPDATE students SET telegram_id=?, username=NULL, full_name='حساب محذوف',
                phone=NULL, country=NULL, role='deleted', lang='ar', ref_code=NULL, referred_by=NULL,
                specialty='', bio='', account_state='deleted', ban_reason='', ban_until='',
                banned_by=0, banned_at='', commission_percent=NULL, permissions='' WHERE id=?""",
                (-9000000000000000000 + int(student_id), student_id))
            counts["financial_tombstone"] = 1
        else:
            d("students", "id", student_id)

        # تحقق FK قبل اعتماد المعاملة — V15.0.0: في وضع PostgreSQL كان فحص PRAGMA
        # ترجمة صامتة لا تكشف شيئاً؛ البوابة الحقيقية عبر كتالوج PG نفسه.
        if POSTGRES_MODE:
            try:
                pg_viol = con.execute("""SELECT conrelid::regclass AS tbl, conname FROM pg_constraint
                    WHERE contype='f' AND NOT convalidated LIMIT 20""").fetchall()
                if pg_viol:
                    raise sqlite3.IntegrityError(f"قيود لم تُوثّق بعد الحذف: {len(pg_viol)}")
            except sqlite3.IntegrityError:
                raise
            except Exception:
                pass  # الكتالوج غير متاح؟ الالتزام الذري يحكم في النهاية
        else:
            violations = con.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise sqlite3.IntegrityError(f"فشل فحص العلاقات بعد الحذف: {len(violations)} مخالفة")
        con.commit()
        return backup, counts, student["full_name"]
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


async def cdel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    try:
        cid = int(qry.data.split(":")[1])
    except (ValueError, IndexError):
        await qry.message.reply_text("تعذر تحديد الدورة.")
        return
    course = course_by_id(cid)
    if not course:
        await qry.message.reply_text("الدورة غير موجودة.")
        return
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("⚠️ نعم، احذف نهائياً", style="danger", callback_data=f"cdel2:{cid}")],
                               [InlineKeyboardButton("🔙 تراجع", style="primary", callback_data=f"acrs:{cid}")]])
    await qry.message.reply_text(
        f"⚠️ تأكيد حذف الدورة: «{course['title']}»؟\n\n"
        "سيُحذف محتوى الدورة المرتبط بها (الدروس والوحدات والاختبارات والواجبات والحضور والتسجيلات التعليمية).\n"
        "ستُحفظ نسخة SQLite كاملة ويُفحص تكاملها قبل الحذف.\n"
        "لن تُحذف سجلات الدفع والاسترداد والمحافظ والتدقيق المالي.", reply_markup=kb)


async def cdel2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    try:
        cid = int(qry.data.split(":")[1])
        backup, counts = _delete_course_safely(cid)
        total = sum(counts.values())
        await qry.message.reply_text(
            f"✅ تم حذف الدورة رقم {cid} ومحتواها التابع بنجاح.\n"
            f"السجلات التابعة المحذوفة: {total}.\n"
            f"النسخة الاحتياطية السليمة: {backup}\n"
            "تم الإبقاء على السجلات المالية والتدقيقية.")
    except Exception as exc:
        log.exception("فشل حذف الدورة %s", qry.data)
        await qry.message.reply_text(f"❌ لم يتم حذف الدورة.\nالسبب: {str(exc)[:700]}\nلم تُعتمد أي تغييرات جزئية.")


# ------------------------- استوديو المحتوى: ترتيب + إخفاء + نقل + معاينة (V13.6) -------------------------
def _ales_view(cid):
    """بناء شاشة استوديو المحتوى (نص + لوحة أزرار) — تُستخدم للعرض وإعادة الرسم بعد أي إجراء."""
    course = course_by_id(cid)
    mods = modules_of(cid)
    kb = []
    for i, m in enumerate(mods):
        n = q("SELECT COUNT(*) AS c FROM lessons WHERE module_id=?", (m["id"],), "one")["c"]
        kb.append([InlineKeyboardButton(f"📗 {m['title']} ({n})", callback_data=f"amod:{cid}:{m['id']}")])
        kb.append([InlineKeyboardButton("✏️", style="primary", callback_data=f"medit:{cid}:{m['id']}"),
                   InlineKeyboardButton("🗑", style="danger", callback_data=f"mdel:{cid}:{m['id']}"),
                   InlineKeyboardButton("⬆️", style="primary", callback_data=f"mord:{cid}:{m['id']}:up"),
                   InlineKeyboardButton("⬇️", style="primary", callback_data=f"mord:{cid}:{m['id']}:down")])
    free = q("SELECT COUNT(*) AS c FROM lessons WHERE course_id=? AND module_id IS NULL", (cid,), "one")["c"]
    if free:
        kb.append([InlineKeyboardButton(f"📖 دروس بلا وحدة ({free})", style="primary", callback_data=f"amod:{cid}:0")])
    kb.append([InlineKeyboardButton("➕ إنشاء وحدة", style="primary", callback_data=f"mnew:{cid}")])
    kb.append([InlineKeyboardButton("👁 معاينة كطالب", style="primary", callback_data=f"cprev:{cid}"),
               InlineKeyboardButton("🔙 بطاقة الدورة", style="primary", callback_data=f"icrs:{cid}")])
    n_all = lessons_count(cid, True)
    n_vis = lessons_count(cid)
    hidden = n_all - n_vis
    text = ui.admin_card_html(
        "🎬 استوديو المحتوى", course["title"] if course else "",
        [f"📖 الدروس: <b>{n_vis}</b> مرئية · {hidden} مخفية · <b>{len(mods)}</b> وحدة",
         "🧭 رتّب الوحدات بـ ⬆️/⬇️، وأدر الدروس من داخل كل وحدة، وعاين النتيجة كطالب 👁"],
        footer="كل تعديل يحفظ تقدم الطلاب ولا يحذف أي بيانات 🔐")
    return text, InlineKeyboardMarkup(kb)


async def ales_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try: cid = int(qry.data.split(":", 1)[1])
    except Exception: return
    course = course_by_id(cid)
    if not _can_manage_course(qry.from_user.id, course):
        await qry.answer("هذه الدورة ليست ضمن صلاحياتك", show_alert=True); return
    text, kb = _ales_view(cid)
    await swap(qry, text, kb, parse_mode=ParseMode.HTML)


async def amod_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try: _, cid, mid = qry.data.split(":"); cid=int(cid); mid=int(mid)
    except Exception: return
    await _amod_render(qry, cid, mid)


async def _amod_render(qry, cid, mid):
    course = course_by_id(cid)
    if not _can_manage_course(qry.from_user.id, course):
        await qry.answer("لا تملك صلاحية هذه الدورة", show_alert=True); return
    rows = [l for l in lessons_ordered(cid, include_hidden=True) if (l["module_id"] or 0) == mid]
    module_title = q("SELECT title FROM course_modules WHERE id=?", (mid,), "one")["title"] if mid else "دروس بلا وحدة"
    kb = []
    for i, l in enumerate(rows):
        hidden = not int(l["is_published"] or 0)
        title_label = ("🚫 " if hidden else "📖 ") + l["title"][:24]
        kb.append([InlineKeyboardButton(title_label, callback_data=f"lview:{l['id']}"),
                   InlineKeyboardButton("✏️", style="primary", callback_data=f"ledittitle:{cid}:{l['id']}"),
                   InlineKeyboardButton("🗑", style="danger", callback_data=f"ldel:{l['id']}:{cid}")])
        kb.append([InlineKeyboardButton("⬆️", style="primary", callback_data=f"lord:{cid}:{l['id']}:up"),
                   InlineKeyboardButton("⬇️", style="primary", callback_data=f"lord:{cid}:{l['id']}:down"),
                   InlineKeyboardButton("🚫 إخفاء" if not hidden else "🟢 إظهار", style="danger",
                                        callback_data=f"lvis:{cid}:{l['id']}"),
                   InlineKeyboardButton("📦 نقل", style="primary", callback_data=f"lmv:{cid}:{l['id']}"),
                   InlineKeyboardButton("📝 النص", style="primary", callback_data=f"leditcontent:{cid}:{l['id']}")])
    kb.append([InlineKeyboardButton("إضافة درس لهذه الوحدة", style="primary", callback_data=f"laquick:{cid}:{mid if mid else 0}")])
    kb.append([InlineKeyboardButton("🔙 الوحدات", style="primary", callback_data=f"ales:{cid}")])
    n_hidden = sum(1 for l in rows if not int(l["is_published"] or 0))
    text = ui.admin_card_html(
        "📚 إدارة دروس الوحدة", module_title,
        [f"📖 الدروس: <b>{len(rows)}</b> · المخفية: <b>{n_hidden}</b> (لا تظهر للطلاب)",
         "🧭 ⬆️/⬇️ ترتيب · 🚫/🟢 إخفاء وإظهار · 📦 نقل لوحدة أخرى · 📝 تعديل النص"],
        footer="الدروس المخفية تُستأنف لاحقاً دون فقد تقدم الطلاب 🔐")
    await swap(qry, text, InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)


async def lord_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ترتيب الدروس داخل الوحدة: lord:<cid>:<lid>:<up|down>."""
    qry = update.callback_query
    await qry.answer()
    try: _, cid, lid, direction = qry.data.split(":"); cid=int(cid); lid=int(lid)
    except Exception: return
    if not _can_manage_course(qry.from_user.id, cid):
        await qry.answer("لا تملك صلاحية هذه الدورة", show_alert=True); return
    lesson = q("SELECT * FROM lessons WHERE id=? AND course_id=?", (lid, cid), "one")
    if not lesson:
        return
    mid = lesson["module_id"] or 0
    siblings = [l for l in lessons_ordered(cid, include_hidden=True) if (l["module_id"] or 0) == mid]
    ids = [l["id"] for l in siblings]
    idx = ids.index(lid)
    j = idx - 1 if direction == "up" else idx + 1
    if 0 <= j < len(ids):
        ids[idx], ids[j] = ids[j], ids[idx]
        with tx() as con:
            for pos, ident in enumerate(ids):
                con.execute("UPDATE lessons SET position=? WHERE id=?", (pos, ident))
        alog(qry.from_user.id, "lesson_reorder", f"lesson:{lid}", f"موضع {idx}→{j}")
    await _amod_render(qry, cid, mid)


async def lvis_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إخفاء/إظهار درس: lvis:<cid>:<lid> — لا يحذف أي بيانات ولا يفقد تقدم الطلاب."""
    qry = update.callback_query
    await qry.answer()
    try: _, cid, lid = qry.data.split(":"); cid=int(cid); lid=int(lid)
    except Exception: return
    if not _can_manage_course(qry.from_user.id, cid):
        await qry.answer("لا تملك صلاحية هذه الدورة", show_alert=True); return
    lesson = q("SELECT is_published FROM lessons WHERE id=? AND course_id=?", (lid, cid), "one")
    if not lesson:
        return
    new_val = 0 if int(lesson["is_published"] or 0) else 1
    q("UPDATE lessons SET is_published=? WHERE id=?", (new_val, lid))
    alog(qry.from_user.id, "lesson_visibility", f"lesson:{lid}", "مخفي" if not new_val else "مرئي")
    mid = (q("SELECT module_id FROM lessons WHERE id=?", (lid,), "one") or {"module_id": 0})["module_id"] or 0
    await _amod_render(qry, cid, mid)


async def lmv_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """بدء نقل درس لوحدة أخرى: lmv:<cid>:<lid> — قائمة الوحدات."""
    qry = update.callback_query
    await qry.answer()
    try: _, cid, lid = qry.data.split(":"); cid=int(cid); lid=int(lid)
    except Exception: return
    if not _can_manage_course(qry.from_user.id, cid):
        await qry.answer("لا تملك صلاحية هذه الدورة", show_alert=True); return
    lesson = q("SELECT title FROM lessons WHERE id=?", (lid,), "one")
    kb = []
    for m in modules_of(cid):
        kb.append([InlineKeyboardButton(f"📦 إلى «{m['title'][:30]}»", style="primary", callback_data=f"lmvto:{cid}:{lid}:{m['id']}")])
    kb.append([InlineKeyboardButton("📖 إلى «دروس بلا وحدة»", style="primary", callback_data=f"lmvto:{cid}:{lid}:0")])
    cur_mod = (q("SELECT module_id FROM lessons WHERE id=?", (lid,), "one") or {"module_id": 0})["module_id"] or 0
    kb.append([InlineKeyboardButton("إلغاء", style="danger", callback_data=f"amod:{cid}:{cur_mod}")])
    await swap(qry, ui.admin_card_html("نقل درس", lesson["title"] if lesson else "",
                ["اختر الوحدة الهدف — تقدم الطلاب في الدرس يبقى محفوظاً كما هو."]),
               InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)


async def lmvto_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تنفيذ النقل: lmvto:<cid>:<lid>:<mid>."""
    qry = update.callback_query
    await qry.answer()
    try: _, cid, lid, mid = qry.data.split(":"); cid=int(cid); lid=int(lid); mid=int(mid)
    except Exception: return
    if not _can_manage_course(qry.from_user.id, cid):
        await qry.answer("لا تملك صلاحية هذه الدورة", show_alert=True); return
    if mid:
        target = q("SELECT id FROM course_modules WHERE id=? AND course_id=?", (mid, cid), "one")
        if not target:
            await qry.answer("الوحدة غير موجودة", show_alert=True); return
    pos = next_lesson_position(cid)
    q("UPDATE lessons SET module_id=?, position=? WHERE id=? AND course_id=?",
      (mid if mid else None, pos, lid, cid))
    alog(qry.from_user.id, "lesson_move", f"lesson:{lid}", f"إلى وحدة {mid or 'بلا وحدة'}")
    await _amod_render(qry, cid, mid)


async def mord_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ترتيب الوحدات: mord:<cid>:<mid>:<up|down>."""
    qry = update.callback_query
    await qry.answer()
    try: _, cid, mid, direction = qry.data.split(":"); cid=int(cid); mid=int(mid)
    except Exception: return
    if not _can_manage_course(qry.from_user.id, cid):
        await qry.answer("لا تملك صلاحية هذه الدورة", show_alert=True); return
    mods = modules_of(cid)
    ids = [m["id"] for m in mods]
    if mid not in ids:
        return
    idx = ids.index(mid)
    j = idx - 1 if direction == "up" else idx + 1
    if 0 <= j < len(ids):
        ids[idx], ids[j] = ids[j], ids[idx]
        with tx() as con:
            for pos, ident in enumerate(ids):
                con.execute("UPDATE course_modules SET position=? WHERE id=?", (pos, ident))
        alog(qry.from_user.id, "module_reorder", f"module:{mid}", f"موضع {idx}→{j}")
    text, kb = _ales_view(cid)
    await swap(qry, text, kb, parse_mode=ParseMode.HTML)


async def cprev_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معاينة الدورة كما تظهر للطالب (قراءة فقط)."""
    qry = update.callback_query
    await qry.answer()
    try: cid = int(qry.data.split(":", 1)[1])
    except Exception: return
    course = course_by_id(cid)
    if not _can_manage_course(qry.from_user.id, course):
        await qry.answer("لا تملك صلاحية هذه الدورة", show_alert=True); return
    ctx = _course_ctx(course)
    html = ui.course_card_html(course, ctx)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 استوديو المحتوى", style="primary", callback_data=f"ales:{cid}")]])
    await swap(qry, html + "\n\n<i>👁 هذه معاينة بأسلوب الطالب — أزرار التنفيذ تعمل لحساب الطالب فقط.</i>",
               kb, parse_mode=ParseMode.HTML)


async def lview_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    try: lid = int(qry.data.split(":",1)[1])
    except Exception: return
    l = q("SELECT * FROM lessons WHERE id=?", (lid,), "one")
    if not l: return
    course = course_by_id(l["course_id"])
    if not _can_manage_course(qry.from_user.id, course):
        await qry.answer("لا تملك صلاحية معاينة هذا الدرس", show_alert=True); return
    assets = lesson_assets_of(lid)
    summary = [f"{i}. { {'video':'فيديو','audio':'صوت','voice':'رسالة صوتية','photo':'صورة','pdf':'PDF','document':'ملف'}.get(a['media_type'],a['media_type']) } — {(a['file_name'] or 'مرفق')}"
               for i,a in enumerate(assets,1)]
    body = (l["content"] or "").strip()[:1200] or "(لا يوجد نص مرفق)"
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✏️ تعديل العنوان", style="primary", callback_data=f"ledittitle:{course['id']}:{lid}")],
        [InlineKeyboardButton("📝 تعديل النص", style="primary", callback_data=f"leditcontent:{course['id']}:{lid}")],
        [InlineKeyboardButton("🔙 العودة للدروس", style="primary", callback_data=f"amod:{course['id']}:{l['module_id'] or 0}")]
    ])
    await swap(qry, elite_card("معاينة وإدارة الدرس", l['title'],
        [elite_stat("عدد المرفقات",len(assets),"◈"),elite_stat("نوع المحتوى","متعدد الوسائط" if assets else "نصي","▤")],
        [body] + summary, "أكاديمية لمحة التعليمية • استوديو الدروس"), kb)


async def module_edit_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry=update.callback_query; await qry.answer()
    try: _,cid,mid=qry.data.split(":"); cid=int(cid); mid=int(mid)
    except Exception: return
    if not _can_manage_course(qry.from_user.id,cid):
        await qry.answer("لا تملك صلاحية هذه الدورة",show_alert=True); return
    if not q("SELECT id FROM course_modules WHERE id=? AND course_id=?",(mid,cid),"one"):
        await qry.answer("الوحدة غير موجودة",show_alert=True); return
    _begin_content_edit(context,qry.from_user.id,"module_title",cid,mid)
    await qry.message.reply_text("✏️ أرسل الاسم الجديد للوحدة. اكتب «إلغاء» للتراجع.")


async def module_new_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry=update.callback_query; await qry.answer()
    try: cid=int(qry.data.split(":")[1])
    except Exception: return
    if not _can_manage_course(qry.from_user.id,cid):
        await qry.answer("لا تملك صلاحية هذه الدورة",show_alert=True); return
    _begin_content_edit(context,qry.from_user.id,"module_new",cid)
    await qry.message.reply_text("➕ أرسل اسم الوحدة الجديدة. اكتب «إلغاء» للتراجع.")


async def module_delete_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry=update.callback_query; await qry.answer()
    try: _,cid,mid=qry.data.split(":"); cid=int(cid); mid=int(mid)
    except Exception: return
    if not _can_manage_course(qry.from_user.id,cid):
        await qry.answer("لا تملك صلاحية هذه الدورة",show_alert=True); return
    mod=q("SELECT * FROM course_modules WHERE id=? AND course_id=?",(mid,cid),"one")
    if not mod: await qry.answer("الوحدة غير موجودة",show_alert=True); return
    await qry.message.reply_text(f"تأكيد حذف الوحدة «{mod['title']}»؟\nستُنقل دروسها إلى قائمة الدروس غير المصنفة ولن تُحذف.",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("تأكيد حذف الوحدة", style="danger",callback_data=f"mdel2:{cid}:{mid}")],
                                           [InlineKeyboardButton("إلغاء", style="danger",callback_data=f"ales:{cid}")]]))


async def module_delete_confirm_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry=update.callback_query; await qry.answer()
    try: _,cid,mid=qry.data.split(":"); cid=int(cid); mid=int(mid)
    except Exception: return
    if not _can_manage_course(qry.from_user.id,cid):
        await qry.answer("لا تملك صلاحية هذه الدورة",show_alert=True); return
    try:
        with tx() as con:
            con.execute("UPDATE lessons SET module_id=NULL WHERE course_id=? AND module_id=?",(cid,mid))
            con.execute("DELETE FROM course_modules WHERE id=? AND course_id=?",(mid,cid))
        await qry.message.reply_text("✅ حُذفت الوحدة مع الحفاظ على جميع دروسها.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 العودة للوحدات", style="primary",callback_data=f"ales:{cid}")]]))
    except Exception:
        log.exception("فشل حذف الوحدة %s",mid)
        await qry.message.reply_text("تعذر حذف الوحدة. لم تُعتمد تغييرات جزئية.")


async def lesson_edit_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry=update.callback_query; await qry.answer()
    try: _,cid,lid=qry.data.split(":"); cid=int(cid); lid=int(lid)
    except Exception: return
    lesson=q("SELECT * FROM lessons WHERE id=? AND course_id=?",(lid,cid),"one")
    if not lesson or not _can_manage_course(qry.from_user.id,cid):
        await qry.answer("الدرس غير موجود أو لا تملك صلاحية تعديله",show_alert=True); return
    kind="lesson_title" if qry.data.startswith("ledittitle:") else "lesson_content"
    if not _begin_content_edit(context,qry.from_user.id,kind,cid,lid): return
    await qry.message.reply_text("✏️ أرسل العنوان الجديد للدرس." if kind=="lesson_title" else
        "📝 أرسل النص الجديد للدرس. سيتم الحفاظ على جميع مرفقات الفيديو والصوت والصور وPDF.")


async def ldel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query; await qry.answer()
    try: _, lid, cid = qry.data.split(":"); lid=int(lid); cid=int(cid)
    except Exception: return
    lesson=q("SELECT id FROM lessons WHERE id=? AND course_id=?",(lid,cid),"one")
    if not lesson or not _can_manage_course(qry.from_user.id,cid):
        await qry.answer("لا تملك صلاحية حذف هذا الدرس",show_alert=True); return
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("⚠️ نعم احذف الدرس", style="danger", callback_data=f"ldel2:{lid}:{cid}")],
                               [InlineKeyboardButton("🔙 تراجع", style="primary", callback_data=f"amod:{cid}:0")]])
    await qry.message.reply_text("حذف هذا الدرس نهائياً؟", reply_markup=kb)


async def ldel2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query; await qry.answer()
    try: _, lid, cid = qry.data.split(":"); lid=int(lid); cid=int(cid)
    except Exception: return
    if not _can_manage_course(qry.from_user.id,cid):
        await qry.answer("لا تملك صلاحية هذه الدورة",show_alert=True); return
    try:
        with tx() as con:
            exists=con.execute("SELECT id FROM lessons WHERE id=? AND course_id=?",(lid,cid)).fetchone()
            if not exists: raise ValueError("الدرس غير موجود")
            # حذف التوابع أولاً لتجنب قيود المفاتيح الأجنبية.
            for table,col in (("lesson_progress","lesson_id"),("favorites","lesson_id"),
                              ("lesson_notes","lesson_id"),("lesson_assets","lesson_id")):
                if table in {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
                    cols={r[1] for r in con.execute(f'PRAGMA table_info("{table}")')}
                    if col in cols: con.execute(f'DELETE FROM "{table}" WHERE "{col}"=?',(lid,))
            con.execute("DELETE FROM lessons WHERE id=? AND course_id=?",(lid,cid))
        await qry.message.reply_text("🗑 حُذف الدرس بنجاح.")
        await qry.message.reply_text("افتح قائمة الوحدات لتحديث المحتوى.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 الوحدات", style="primary",callback_data=f"ales:{cid}")]]))
    except Exception as exc:
        log.exception("فشل حذف الدرس %s",lid)
        await qry.message.reply_text(f"تعذر حذف الدرس: {str(exc)[:250]}")


# ------------------------- المدفوعات -------------------------
async def admin_payments(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    rows = q("SELECT * FROM payment_requests WHERE status='pending' ORDER BY id DESC LIMIT 30", fetch="all")
    lines = ["💳 طلبات الدفع المعلقة:", ""]
    kb = []
    # استعلامات مجمعة باتصال واحد بدل استعلام لكل صف (كانت اللوحة تفتح ~90 اتصالاً)
    tg_ids = [str(r["telegram_id"]) for r in rows]
    students_map = {}
    if tg_ids:
        marks = ",".join("?" for _ in tg_ids)
        students_map = {r["telegram_id"]: r["full_name"] for r in
                        q(f"SELECT telegram_id,full_name FROM students WHERE telegram_id IN ({marks})",
                          tuple(tg_ids), "all")}
    plan_ids = [r["plan_id"] for r in rows if r["kind"] == "subscription"]
    plans_map = {}
    if plan_ids:
        marks = ",".join("?" for _ in plan_ids)
        plans_map = {r["id"]: r["name"] for r in
                     q(f"SELECT id,name FROM sub_plans WHERE id IN ({marks})", tuple(plan_ids), "all")}
    course_ids = [r["course_id"] for r in rows if r["kind"] != "subscription"]
    courses_map = {}
    if course_ids:
        marks = ",".join("?" for _ in course_ids)
        courses_map = {r["id"]: r["title"] for r in
                       q(f"SELECT id,title FROM courses WHERE id IN ({marks})", tuple(course_ids), "all")}
    # V15.1.0 — وسائل الدفع مجمعة في استعلام واحد (شارة الفئة لكل طلب)
    method_ids = [r["method_id"] for r in rows if r["method_id"]]
    methods_map = {}
    if method_ids:
        marks = ",".join("?" for _ in method_ids)
        methods_map = {r["id"]: r for r in
                       q(f"SELECT * FROM payment_methods WHERE id IN ({marks})", tuple(method_ids), "all")}
    for r in rows:
        sname = students_map.get(r["telegram_id"])
        if r["kind"] == "subscription":
            item = plans_map.get(r["plan_id"], str(r["plan_id"]))
        else:
            item = (courses_map.get(r["course_id"], str(r["course_id"])))[:22]
        amt = f"{fmt_amt(r['pay_amount'] or r['amount'])} {r['pay_currency'] or pricing_currency()}"
        # V15.1.0 — شارة فئة الوسيلة + هاتف المودع في سطر القائمة المعلقة
        mrow = methods_map.get(r["method_id"]) if r["method_id"] else None
        badge = method_badge(mrow)[:26] if mrow else (r["method_name"] or "—")
        phone = (r["payer_phone"] or "").strip() or "—"
        lines.append(f"#{r['id']} | {item} | {amt} | {badge} | 📱 {phone} | {sname or r['telegram_id']} | {r['created_at']}")
        kb.append([InlineKeyboardButton(f"✅ #{r['id']}", style="success", callback_data=f"pappr:{r['id']}"),
                   InlineKeyboardButton(f"❌ #{r['id']}", style="danger", callback_data=f"prej:{r['id']}"),
                   InlineKeyboardButton("👁", style="primary", callback_data=f"pview:{r['id']}")])
    if not rows:
        lines.append("لا توجد طلبات معلقة حالياً ✅")
    n_ref = q("SELECT COUNT(*) AS c FROM payment_requests WHERE refund_status='refunded'", fetch="one")["c"]
    kb.append([InlineKeyboardButton(f"💸 الاستردادات ({n_ref})", style="primary", callback_data="refundlist"),
               InlineKeyboardButton("🎟️ الكوبونات", style="primary", callback_data="coupons")])
    await lux_screen(update, "\n".join(lines), kb=InlineKeyboardMarkup(kb) if kb else None)


async def pappr_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    rid = int(qry.data.split(":")[1])
    req = q("SELECT * FROM payment_requests WHERE id=?", (rid,), "one")
    if not req or req["status"] != "pending":
        await qry.answer("الطلب مراجَع مسبقاً", show_alert=True)
        return
    buyer = get_student(req["telegram_id"])
    if not buyer:
        await qry.answer("الطالب غير موجود", show_alert=True)
        return
    pay_amt = req["pay_amount"] or req["amount"]
    pay_cur = req["pay_currency"] or pricing_currency()
    actor = qry.from_user.id  # هوية الفاعل الفعلي (مدير أو مشرف مالية) — أثر تدقيق صادق
    # ─── معاملة واحدة ذرّية: أي انهيار في المنتصف يتراجع الكل — لا نصف عمليات مالية ───
    ins_notify_due = None
    ref_notify_reward = None
    try:
        with tx() as con:
            con.execute("UPDATE payment_requests SET status='approved', reviewed_at=?, reviewed_by=? WHERE id=?",
                        (now(), actor, rid))
            # استهلاك الكوبون عند الاعتماد فقط (ضد الحجز المديد بلا استحقاق)
            # V15.0.0 — الاستنفاد يُجهض الاعتماد كله داخل المعاملة: كان الفشل يُبتلع
            # بـ try/except pass فيُعتمد الخصم رغم استنفاد الكوبون (خسارة صامتة).
            if req["coupon_code"]:
                curcp = con.execute("""UPDATE coupons SET used_count=used_count+1
                    WHERE code=? AND active=1 AND (max_uses=0 OR used_count<max_uses)""",
                                (req["coupon_code"],))
                if curcp.rowcount == 0:
                    raise _CouponExhausted(req["coupon_code"])
            if req["kind"] == "subscription":
                plan = q("SELECT * FROM sub_plans WHERE id=?", (req["plan_id"],), "one")
                if plan:
                    expires = _activate_subscription(buyer["id"], plan)
                finance_log("subscription_in", pay_amt, pay_cur, "subscription", rid,
                            f"طالب {buyer['telegram_id']}", con=con)
            else:
                course = course_by_id(req["course_id"])
                # V15.0.0 — المقاعد داخل المعاملة: امتلاؤها يُجهض الاعتماد المالي كاملاً
                try:
                    seats_n = int((course["seats"] or 0)) if course else 0
                except (TypeError, ValueError):
                    seats_n = 0
                if course and seats_n > 0:
                    n_active = con.execute("SELECT COUNT(*) AS c FROM enrollments WHERE course_id=? AND status='active'",
                                           (course["id"],)).fetchone()["c"]
                    already_in = con.execute("SELECT 1 FROM enrollments WHERE student_id=? AND course_id=? AND status='active'",
                                             (buyer["id"], course["id"])).fetchone()
                    if not already_in and n_active >= seats_n:
                        raise _SeatsFull()
                enroll_student(buyer["id"], req["course_id"], "payment", con=con)
                finance_log("payment_in", pay_amt, pay_cur, "payment", rid,
                            f"دورة {req['course_id']} — طالب {buyer['telegram_id']}", con=con)
                # مستحقات المدرب (بنسبة اتفاقية المدرب الفردية إن وُجدت، وإلا النسبة العامة)
                if course and course["instructor_id"] and pay_amt:
                    ins_row = student_by_id(course["instructor_id"])
                    if ins_row and ins_row["commission_percent"] is not None:
                        share = float(ins_row["commission_percent"])
                    else:
                        share = float(get_setting("instructor_share", "50"))
                    rate, in_pricing = convert(pay_amt, pay_cur, pricing_currency())
                    base = in_pricing if in_pricing is not None else pay_amt
                    due = round(base * share / 100, 2)
                    wallet_add(course["instructor_id"], "due", due, "available",
                               note=f"مستحقات دورة «{course['title']}» ({fmt_amt(share)}%)",
                               ref=f"payment:{rid}", con=con)
                    finance_log("instructor_due", due, pricing_currency(), "payment", rid,
                                f"مدرب {course['instructor_id']}", con=con)
                    if ins_row:
                        ins_notify_due = (ins_row["telegram_id"], due, course["title"])
                # مكافأة الإحالة
                if buyer["referred_by"]:
                    referrer = student_by_id(buyer["referred_by"])
                    if referrer and referrer["id"] != buyer["id"]:
                        pct = float(get_setting("reward_percent", "10"))
                        rate, in_pricing = convert(pay_amt, pay_cur, pricing_currency())
                        base = in_pricing if in_pricing is not None else pay_amt
                        reward = round(base * pct / 100, 2)
                        if reward > 0:
                            wallet_add(referrer["id"], "reward", reward, "pending",
                                       note=f"مكافأة إحالة: {buyer['full_name']}", ref=f"payment:{rid}", con=con)
                            con.execute("UPDATE referrals SET status='purchased', reward_amount=? WHERE referrer_id=? AND invited_telegram_id=?",
                                        (reward, referrer["id"], buyer["telegram_id"]))
                            finance_log("reward_accrued", reward, pricing_currency(), "payment", rid,
                                        f"محيل {referrer['telegram_id']}", con=con)
                            ref_notify_reward = (referrer["telegram_id"], reward, buyer["full_name"])
            alog(actor, "payment_approve", f"request:{rid}",
                 f"{fmt_amt(pay_amt)} {pay_cur} طالب {req['telegram_id']}")
    except _CouponExhausted:
        await qry.answer(
            "⛔ كوبون الخصم استُنفد (حد الاستخدام) — أُجهض الاعتماد وتراجع كل شيء."
            " ارفض الطلب أو ارفع سقف الكوبون ثم أعد الاعتماد.", show_alert=True)
        return
    except _SeatsFull:
        await qry.answer(
            "⛔ المقاعد اكتملت بين الفحص والاعتماد — أُجهض الاعتماد وتراجع كل شيء."
            " ارفض الطلب أو زد سقف المقاعد ثم أعد الاعتماد.", show_alert=True)
        return
    # ─── ما بعد الاعتماد: الإشعارات خارج المعاملة ولا تؤثر على ذرّيتها ───
    if req["kind"] == "subscription":
        plan = q("SELECT * FROM sub_plans WHERE id=?", (req["plan_id"],), "one")
        if plan:
            await notify(context.bot, buyer["telegram_id"],
                   f"اعتُمد اشتراكك في «{plan['name']}»!\nنشط حتى: {expires}\n"
                   "استمتع بالدورات المشمولة بالعضوية.")
    else:
        course = course_by_id(req["course_id"])
        if course:
            await notify(context.bot, buyer["telegram_id"],
                   f"اعتُمد الدفع وفُعّلت دورة «{course['title']}»!\n"
                   "افتح: دوراتي ← اضغط الدورة ← متابعة الدروس.")
    if ins_notify_due:
        await notify(context.bot, ins_notify_due[0],
               f"مستحق جديد: {fmt_amt(ins_notify_due[1])} {pricing_currency()}\n"
               f"من مبيعات دورة «{ins_notify_due[2]}» — أُضيف لمحفظتك.")
    if ref_notify_reward:
        await notify(context.bot, ref_notify_reward[0],
               f"مكافأة جديدة معلقة: {fmt_amt(ref_notify_reward[1])} {pricing_currency()}\n"
               f"من شراء صديقك {ref_notify_reward[2]} (تتاح بعد مدة التأمين).")
    try:
        await qry.edit_message_reply_markup(reply_markup=None)
    except Exception:
        pass
    await qry.message.reply_text(f"✅ اعتُمد الطلب #{rid} وتمت كل الاستحقاقات.")


async def prej_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    rid = int(qry.data.split(":")[1])
    context.user_data["ps:reject"] = rid
    await qry.message.reply_text(f"❌ اكتب سبب رفض الطلب #{rid} ليصل للطالب:")


async def ps_reject(update, context, rid):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:reject", None)
    req = q("SELECT * FROM payment_requests WHERE id=?", (rid,), "one")
    if not req or req["status"] != "pending":
        await update.message.reply_text("الطلب غير موجود أو مراجَع مسبقاً.")
        return
    q("UPDATE payment_requests SET status='rejected', reject_reason=?, reviewed_at=?, reviewed_by=? WHERE id=?",
      (text[:800], now(), ADMIN_ID, rid))
    await update.message.reply_text(f"✅ رُفض الطلب #{rid} وأُبلغ الطالب بالسبب.")
    await notify(context.bot, req["telegram_id"],
           f"ℹ️ لم يُعتمد إثبات الدفع (الطلب #{rid}).\nالسبب: {text}\n\n"
           "يمكنك إعادة المحاولة من بطاقة الدورة، أو التواصل عبر ☎️ الدعم الفني المباشر.")


async def pview_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """V15.1.0 — بطاقة عرض تأكيد الدفع الملكية: المبلغ، هاتف المودع، طريقة الدفع
    المختارة بتفاصيلها، ثم ملف الإثبات — كل شيء فاخر في شاشة واحدة."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    req = q("SELECT * FROM payment_requests WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not req:
        await qry.message.reply_text("الطلب غير موجود.")
        return
    s = get_student(req["telegram_id"])
    if req["kind"] == "subscription":
        plan = q("SELECT name FROM sub_plans WHERE id=?", (req["plan_id"],), "one")
        item_line = f"⭐ العضوية: <b>{_elite_esc(plan['name'] if plan else str(req['plan_id']))}</b>"
    else:
        course = course_by_id(req["course_id"])
        item_line = f"🎓 الدورة: <b>{_elite_esc(course['title'] if course else str(req['course_id']))}</b>"
    status_map = {"awaiting_proof": "⏳ بانتظار إثبات الدفع", "pending": "🧾 بانتظار المراجعة",
                  "approved": "✅ معتمد", "rejected": "❌ مرفوض", "cancelled": "🚫 ملغى"}
    state = status_map.get(req["status"], str(req["status"]))
    method_row = None
    if req["method_id"]:
        method_row = q("SELECT * FROM payment_methods WHERE id=?", (req["method_id"],), "one")
    method_facts = method_transfer_lines(method_row) if method_row else []
    if not method_facts:
        method_facts = [f"💳 طريقة الدفع: <b>{_elite_esc(req['method_name'] or '—')}</b>"]
    facts = method_facts + [
        f"🏷 الحالة: <b>{state}</b>",
        f"🗓 وقت الطلب: {_elite_esc(req['created_at'])}",
    ]
    if req["reviewed_at"]:
        facts.append(f"✅ وقت المراجعة: {_elite_esc(req['reviewed_at'])}")
    if req["coupon_code"]:
        facts.append(f"🎟 الكوبون: {_elite_esc(req['coupon_code'])} — الخصم {_elite_esc(fmt_amt(req['discount'] or 0))}")
    card = pay_lux_card(
        f"عرض تأكيد الدفع — طلب #{req['id']}",
        "الملف الملكي الكامل للطلب",
        [item_line,
         f"💵 المبلغ: <b>{_elite_esc(fmt_amt(req['pay_amount'] or req['amount']))} {_elite_esc(req['pay_currency'] or pricing_currency())}</b>",
         f"👤 المودع: <b>{_elite_esc(s['full_name'] if s else str(req['telegram_id']))}</b> — 🆔 <code>{req['telegram_id']}</code>",
         f"📱 هاتف المودع: <b>{_elite_esc(req['payer_phone'] or 'لم يُرسل')}</b>"],
        facts,
        "أكاديمية لمحة التعليمية • مراجعة المدفوعات", icon="🧾")
    try:
        await qry.message.reply_text(card, parse_mode=ParseMode.HTML)
    except Exception:
        try:
            await qry.message.reply_text(_strip_html_tags(str(card)))
        except Exception:
            return
    if req["proof_file_id"] in (None, "", "PENDING_PROOF"):
        await qry.message.reply_text("📎 لا يوجد إثبات مرفق بهذا الطلب بعد.")
        return
    try:
        if req["proof_type"] == "photo":
            await context.bot.send_photo(qry.from_user.id, req["proof_file_id"],
                                         caption=f"🧾 إثبات الطلب #{req['id']}")
        else:
            await context.bot.send_document(qry.from_user.id, req["proof_file_id"],
                                            caption=f"🧾 إثبات الطلب #{req['id']}")
    except Exception:
        await qry.message.reply_text("تعذر إرسال الإثبات (قد يكون منتهي الصلاحية من تيليجرام).")

# ------------------------- إعدادات الدفع -------------------------
def _sorted_methods(methods):
    """ترتيب وسائل الدفع فاخراً: المحلية ثم الدولية ثم العملات الرقمية ثم القديمة."""
    return sorted(methods, key=lambda m: PAY_CATEGORY_ORDER.get(method_category(m), 9))


def _pay_methods_counts(methods):
    n_local = sum(1 for m in methods if method_category(m) == "local")
    n_intl = sum(1 for m in methods if method_category(m) == "international")
    n_cry = sum(1 for m in methods if method_category(m) == "crypto")
    return n_local, n_intl, n_cry


async def admin_pay_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ للإدارة فقط.")
        return
    code = pricing_currency()
    methods = _sorted_methods(q("SELECT * FROM payment_methods ORDER BY id", fetch="all"))
    on = sum(1 for m in methods if m["enabled"])
    n_local, n_intl, n_cry = _pay_methods_counts(methods)
    kb = [[InlineKeyboardButton(f"{'🟢' if m['enabled'] else '⚪'} {method_badge(m)[:24]}",
                                style="primary", callback_data=f"pm:{m['id']}")] for m in methods]
    kb.append([InlineKeyboardButton("💱 تغيير عملة التسعير", style="primary", callback_data="cur:open"),
               InlineKeyboardButton("💱 أسعار الصرف", style="primary", callback_data="rates:open")])
    kb.append([InlineKeyboardButton("➕ إضافة وسيلة دفع فاخرة", style="success", callback_data="pmadd")])
    card = elite_card("إعدادات الدفع والعملات", "مركز التحكم الملكي بوسائل الاستقبال المالي",
                      [elite_stat("عملة التسعير", currency_display(code), "💱"),
                       elite_stat("وسائل مفعلة", f"{on} من {len(methods)}", "💳"),
                       elite_stat("المحلية 💠 / الدولية 🌍 / الرقمية 🪙", f"{n_local} / {n_intl} / {n_cry}", "🏷")],
                      ["✦ اضغط أي وسيلة لعرض بياناتها وتعديلها فاخرة ومفصلة.",
                       "✦ «إضافة وسيلة دفع فاخرة» تقودك خطوة بخطوة: النوع، ثم المحفظة أو الشبكة، ثم صاحب الحساب ورقمه."],
                      "أكاديمية لمحة التعليمية • إعدادات الدفع", icon="⚙️")
    await lux_screen(update, card, kb=InlineKeyboardMarkup(kb))


async def pm_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    try:
        await qry.answer()
    except Exception:
        pass
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    m = q("SELECT * FROM payment_methods WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not m:
        return
    cat = method_category(m)
    cur_list = m["currencies"] or "كل العملات المتاحة"
    lines = method_transfer_lines(m)
    lines.append(f"٪ رسوم التحويل: {fmt_amt(m['fee_percent'] or 0)}%")
    lines.append(f"💱 العملات المقبولة: {_elite_esc(cur_list)}")
    lines.append("🟢 الحالة: مفعّلة وتظهر للطلاب" if m["enabled"] else "⚪ الحالة: متوقفة — لا تظهر للطلاب")
    card = elite_card(f"إدارة وسيلة: {m['method_name']}",
                      f"النوع: {PAY_CATEGORY_NAMES.get(cat, 'غير مصنفة (وسيلة قديمة)')}",
                      [], lines,
                      "أكاديمية لمحة التعليمية • إدارة الوسيلة",
                      icon=PAY_CATEGORY_EMOJI.get(cat, "💳"))
    kb = [[InlineKeyboardButton("🟢 تفعيل" if not m["enabled"] else "⚪ إيقاف", style="danger", callback_data=f"pmt:{m['id']}")],
          [InlineKeyboardButton("👤 اسم صاحب الحساب", style="primary", callback_data=f"pmh:{m['id']}"),
           InlineKeyboardButton("🔢 رقم الحساب", style="primary", callback_data=f"pmnum:{m['id']}")],
          [InlineKeyboardButton("🌐 الشبكة", style="primary", callback_data=f"pmnet:{m['id']}"),
           InlineKeyboardButton("🏷 اسم الوسيلة", style="primary", callback_data=f"pmn:{m['id']}")],
          [InlineKeyboardButton("💱 عملات مقبولة", style="primary", callback_data=f"pmc:{m['id']}"),
           InlineKeyboardButton("٪ رسوم التحويل", style="primary", callback_data=f"pmf:{m['id']}")],
          [InlineKeyboardButton("✏️ بيانات تحويل نصية", style="primary", callback_data=f"pmd:{m['id']}")],
          [InlineKeyboardButton("🗑 حذف الوسيلة", style="danger", callback_data=f"pmx:{m['id']}")],
          [InlineKeyboardButton("🔙 الإعدادات", style="primary", callback_data="payset")]]
    await swap(qry, card, InlineKeyboardMarkup(kb))


async def payset_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    await admin_pay_settings_msg(qry)


async def admin_pay_settings_msg(qry):
    code = pricing_currency()
    methods = _sorted_methods(q("SELECT * FROM payment_methods ORDER BY id", fetch="all"))
    on = sum(1 for m in methods if m["enabled"])
    n_local, n_intl, n_cry = _pay_methods_counts(methods)
    kb = [[InlineKeyboardButton(f"{'🟢' if m['enabled'] else '⚪'} {method_badge(m)[:24]}",
                                style="primary", callback_data=f"pm:{m['id']}")] for m in methods]
    kb.append([InlineKeyboardButton("💱 عملة التسعير", style="primary", callback_data="cur:open"),
               InlineKeyboardButton("💱 أسعار الصرف", style="primary", callback_data="rates:open")])
    kb.append([InlineKeyboardButton("➕ إضافة وسيلة دفع فاخرة", style="success", callback_data="pmadd")])
    card = elite_card("إعدادات الدفع والعملات", "اختر وسيلة للتحكم الكامل ببياناتها",
                      [elite_stat("عملة التسعير", currency_display(code), "💱"),
                       elite_stat("وسائل مفعلة", f"{on} من {len(methods)}", "💳"),
                       elite_stat("المحلية 💠 / الدولية 🌍 / الرقمية 🪙", f"{n_local} / {n_intl} / {n_cry}", "🏷")],
                      ["✦ «إضافة وسيلة دفع فاخرة» تقودك خطوة بخطوة حتى ظهورها للطلاب."],
                      "أكاديمية لمحة التعليمية • إعدادات الدفع", icon="⚙️")
    await swap(qry, card, InlineKeyboardMarkup(kb))


async def pmt_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    mid = int(qry.data.split(":")[1])
    q("UPDATE payment_methods SET enabled=CASE enabled WHEN 1 THEN 0 ELSE 1 END, updated_at=? WHERE id=?",
      (now(), mid))
    m = q("SELECT method_name, enabled FROM payment_methods WHERE id=?", (mid,), "one")
    await qry.message.reply_text(f"✅ {m['method_name']}: {'تم التفعيل 🟢' if m['enabled'] else 'تم الإيقاف ⚪'}")
    await pm_cb(update, context)


async def pmd_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):  # V15.1.0 — حارس صلاحية كان ناقصاً هنا
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    mid = int(qry.data.split(":")[1])
    m = q("SELECT method_name FROM payment_methods WHERE id=?", (mid,), "one")
    if not m:
        return
    context.user_data["ps:pm_details"] = mid
    await qry.message.reply_text(
        f"✏️ أرسل بيانات التحويل لـ «{m['method_name']}» في رسالة واحدة\n"
        "(اسم المستفيد، رقم المحفظة/الحساب، الشبكة، ملاحظات).\nأرسل «مسح» لإزالة البيانات، أو «إلغاء»:")


async def ps_pm_details(update, context, mid):
    text = (update.message.text or "").strip()
    if not is_admin(update.effective_user.id):  # V15.1.0 — حارس صلاحية للدفاع في العمق
        context.user_data.pop("ps:pm_details", None)
        return
    context.user_data.pop("ps:pm_details", None)
    if text in CANCEL_WORDS:
        await update.message.reply_text("أُلغي التعديل.")
        return
    val = "" if text == "مسح" else text[:2500]
    q("UPDATE payment_methods SET payment_details=?, updated_at=? WHERE id=?", (val, now(), mid))
    m = q("SELECT method_name FROM payment_methods WHERE id=?", (mid,), "one")
    await update.message.reply_text(f"✅ حُفظت بيانات «{m['method_name']}».")


async def pmc_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):  # V15.1.0 — حارس صلاحية كان ناقصاً هنا
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    mid = int(qry.data.split(":")[1])
    m = q("SELECT method_name FROM payment_methods WHERE id=?", (mid,), "one")
    if not m:
        return
    context.user_data["ps:pm_currencies"] = mid
    await qry.message.reply_text(
        f"💱 أرسل رموز العملات المقبولة لـ «{m['method_name']}» مفصولة بفواصل.\n"
        f"مثال: YER,SAR أو USD,USDT\nأرسل «*» لقبول كل العملات، أو «إلغاء»:")


async def ps_pm_currencies(update, context, mid):
    text = (update.message.text or "").strip()
    if not is_admin(update.effective_user.id):  # V15.1.0 — حارس صلاحية للدفاع في العمق
        context.user_data.pop("ps:pm_currencies", None)
        return
    context.user_data.pop("ps:pm_currencies", None)
    if text in CANCEL_WORDS:
        await update.message.reply_text("أُلغي التعديل.")
        return
    val = "" if text == "*" else ",".join(c.strip().upper() for c in text.split(",") if c.strip())
    q("UPDATE payment_methods SET currencies=?, updated_at=? WHERE id=?", (val, now(), mid))
    await update.message.reply_text("✅ حُفظت العملات المقبولة.")


async def pmf_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):  # V15.1.0 — حارس صلاحية كان ناقصاً هنا
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    mid = int(qry.data.split(":")[1])
    m = q("SELECT method_name FROM payment_methods WHERE id=?", (mid,), "one")
    if not m:
        return
    context.user_data["ps:pm_fee"] = mid
    await qry.message.reply_text(f"٪ أرسل نسبة رسوم التحويل لـ «{m['method_name']}» (رقم من 0 إلى 50):")


async def ps_pm_fee(update, context, mid):
    if not is_admin(update.effective_user.id):  # V15.1.0 — حارس صلاحية للدفاع في العمق
        context.user_data.pop("ps:pm_fee", None)
        return
    context.user_data.pop("ps:pm_fee", None)
    try:
        fee = float((update.message.text or "").replace(",", "."))
        if fee < 0 or fee > 50:
            raise ValueError
    except ValueError:
        await update.message.reply_text("نسبة غير صحيحة. أعد المحاولة من إعدادات الوسيلة.")
        return
    q("UPDATE payment_methods SET fee_percent=?, updated_at=? WHERE id=?", (fee, now(), mid))
    await update.message.reply_text(f"✅ صارت الرسوم {fmt_amt(fee)}%.")


async def pmx_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    mid = int(qry.data.split(":")[1])
    m = q("SELECT method_name FROM payment_methods WHERE id=?", (mid,), "one")
    if not m:
        return
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("⚠️ نعم احذف", style="danger", callback_data=f"pmx2:{mid}")],
                               [InlineKeyboardButton("🔙", style="primary", callback_data=f"pm:{mid}")]])
    await qry.message.reply_text(f"حذف وسيلة «{m['method_name']}» نهائياً؟", reply_markup=kb)


async def pmx2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):  # V15.1.0 — حارس صلاحية للحذف (كان ناقصاً كلياً)
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    q("DELETE FROM payment_methods WHERE id=?", (int(qry.data.split(":")[1]),))
    await qry.message.reply_text("🗑 حُذفت الوسيلة.")
    await admin_pay_settings_msg(qry)


async def pmadd_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """V15.1.0 — البوابة الملكية لإضافة وسيلة دفع: فئات فاخرة (محلية/دولية/عامة)
    بدل الرسالة النصية القديمة التي كانت تحيل الإدارة للوحة المفاتيح."""
    qry = update.callback_query
    try:
        await qry.answer()
    except Exception:
        pass
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    kb = [
        [InlineKeyboardButton("💠 وسيلة محلية — المحافظ اليمنية", style="primary", callback_data="pmcat:local")],
        [InlineKeyboardButton("🌍 وسيلة دولية — شبكات التحويل", style="primary", callback_data="pmcat:intl")],
        [InlineKeyboardButton("🪙 عامة — عملة رقمية USDT", style="primary", callback_data="pmcat:crypto")],
        [InlineKeyboardButton("✏️ وسيلة باسم مخصص", style="primary", callback_data="pmcat:custom")],
        [InlineKeyboardButton("🔙 الإعدادات", style="primary", callback_data="payset")],
    ]
    card = elite_card("إضافة وسيلة دفع فاخرة", "أربع خطوات ملكية وتظهر الوسيلة للطلاب فوراً",
        [elite_stat("الخطوة", "1 من 4 — اختر نوع الوسيلة", "🧭")],
        ["✦ 💠 محلية: المحافظ اليمنية (جيب، جوالي، ون كاش...) — تضيف اسم صاحب المحفظة ثم رقم الحساب.",
         "✦ 🌍 دولية: شبكات التحويل (وسترن يونيون، موني جرام...) — تضيف اسم المستفيد ثم الرقم.",
         "✦ 🪙 عامة: USDT — تختار الشبكة (TRC20، BEP20...) ثم تضيف عنوان المحفظة.",
         "✦ كل بيانات الوسيلة قابلة للتعديل لاحقاً من «⚙️ إعدادات الدفع»."],
        "أكاديمية لمحة التعليمية • وسائل الدفع", icon="💳")
    await swap(qry, card, InlineKeyboardMarkup(kb))


async def pmcat_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """الخطوة 2 من 4: قوائم الوسائل الجاهزة الفاخرة حسب الفئة."""
    qry = update.callback_query
    try:
        await qry.answer()
    except Exception:
        pass
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    cat = qry.data.split(":", 1)[1]
    if cat == "custom":
        clear_pseudo(context)
        context.user_data["ps:pmadd"] = {"stage": 1, "category": "local"}
        await qry.message.reply_text(
            "✏️ اكتب اسم الوسيلة المخصصة كما تريد ظهوره للطلاب\n(مثال: محفظة كاش الفرع الجديد):",
            reply_markup=ReplyKeyboardRemove())
        return
    if cat == "crypto":
        icon, title = "🪙", "العملات الرقمية العامة — USDT"
        guide = "اختر شبكة USDT الجاهزة، ثم أضف عنوان المحفظة كما هو من تطبيق محفظتك."
        kb = [[InlineKeyboardButton(f"🪙 USDT — {net}", style="primary", callback_data=f"pmnetadd:{net}")]
              for net in CRYPTO_NETWORK_OPTIONS]
        kb.append([InlineKeyboardButton("✏️ شبكة مخصصة", style="primary", callback_data="pmnetadd:__custom__")])
        step = "2 من 4 — اختر شبكة USDT"
    else:
        icon = "💠" if cat == "local" else "🌍"
        title = "وسيلة محلية — المحافظ اليمنية" if cat == "local" else "وسيلة دولية — شبكات التحويل العالمية"
        guide = ("اختر المحفظة الجاهزة، ثم أضف اسم صاحب المحفظة ورقم الحساب أو الهاتف."
                 if cat == "local" else
                 "اختر شبكة التحويل الجاهزة، ثم أضف اسم المستفيد ورقم الحوالة.")
        kb = [[InlineKeyboardButton(f"{icon} {name}", style="primary", callback_data=f"pmpick:{cat}:{name}")]
              for name in (LOCAL_WALLET_OPTIONS if cat == "local" else INTL_NETWORK_OPTIONS)]
        kb.append([InlineKeyboardButton("✏️ اسم مخصص", style="primary", callback_data=f"pmpick:{cat}:__custom__")])
        step = "2 من 4 — اختر المحفظة" if cat == "local" else "2 من 4 — اختر الشبكة"
    kb.append([InlineKeyboardButton("🔙 أنواع الوسائل", style="primary", callback_data="pmadd")])
    await swap(qry, elite_card(title, "وسائل جاهزة فاخرة — بضغطة واحدة",
        [elite_stat("الخطوة", step, "🧭")], [guide],
        "أكاديمية لمحة التعليمية • وسائل الدفع", icon=icon), InlineKeyboardMarkup(kb))


async def pmpick_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """الخطوة 3 من 4 (محلية/دولية): طلب اسم صاحب المحفظة أو المستفيد."""
    qry = update.callback_query
    try:
        await qry.answer()
    except Exception:
        pass
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    try:
        _, cat, name = qry.data.split(":", 2)
    except ValueError:
        return
    if cat not in ("local", "intl"):
        return
    clear_pseudo(context)
    if name == "__custom__":
        context.user_data["ps:pmadd"] = {"stage": 1, "category": cat}
        await qry.message.reply_text(
            "✏️ اكتب اسم المحفظة أو الشبكة كما تريد ظهوره للطلاب:",
            reply_markup=ReplyKeyboardRemove())
        return
    context.user_data["ps:pmadd"] = {"stage": 2, "category": cat, "name": name[:100]}
    holder_word = "اسم صاحب المحفظة" if cat == "local" else "اسم المستفيد (صاحب الحوالة)"
    icon = "💠" if cat == "local" else "🌍"
    await qry.message.reply_text(
        f"{icon} اخترت: «{name}»\n\n"
        f"👤 أضف الآن {holder_word}\n(الاسم المسجل لدى مزود المحفظة أو شبكة التحويل):")


async def pmnetadd_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """الخطوة 3 من 4 (عامة USDT): اختيار الشبكة ثم طلب عنوان المحفظة."""
    qry = update.callback_query
    try:
        await qry.answer()
    except Exception:
        pass
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    net = qry.data.split(":", 1)[1]
    clear_pseudo(context)
    if net == "__custom__":
        context.user_data["ps:pmadd"] = {"stage": 4, "category": "crypto", "coin": "USDT"}
        await qry.message.reply_text(
            "✏️ اكتب اسم شبكة USDT المخصصة (مثال: TRC10):", reply_markup=ReplyKeyboardRemove())
        return
    context.user_data["ps:pmadd"] = {"stage": 5, "category": "crypto", "coin": "USDT", "network": net[:60]}
    await qry.message.reply_text(
        f"🪙 اخترت: USDT — {net}\n\n"
        "🔗 أضف الآن عنوان الشبكة (عنوان محفظة USDT)\n"
        "انسخه كما هو من تطبيق المحفظة — دقة العنوان مسؤولية الإدارة:")


async def _pm_add_save(update, context, p, holder="", number="", network=""):
    """حفظ الوسيلة الجديدة + بطاقة نجاح فاخرة موحدة لكل الفئات."""
    cat = p["category"]
    if cat == "crypto":
        name = f"{p['coin']} — {p['network']}"
        display_cat = "crypto"
    elif cat == "intl":
        name = p["name"]
        display_cat = "international"
    else:
        name = p["name"]
        display_cat = "local"
    n = q("SELECT COUNT(*) AS c FROM payment_methods", fetch="one")["c"]
    key = f"custom_{n + 1}_{int(time.time()) % 100000}"
    mid = q("""INSERT INTO payment_methods(method_key,method_name,payment_details,enabled,updated_at,
               currencies,fee_percent,category,account_holder,account_number,network)
               VALUES(?,?,'',1,?,?,?,?,?,?,?)""",
            (key, name, now(), "", 0, display_cat, holder, number, network), "lastrowid")
    alog(update.effective_user.id, "method_add_v15", f"method:{mid}", name[:60])
    icon = PAY_CATEGORY_EMOJI.get(display_cat, "💳")
    card = elite_card("تمت إضافة وسيلة الدفع بنجاح", "الوسيلة مفعّلة فوراً وتظهر للطلاب",
        [elite_stat("الوسيلة", name, icon),
         elite_stat("النوع", PAY_CATEGORY_NAMES.get(display_cat, display_cat), "🏷"),
         elite_stat("صاحب الحساب", holder or "—", "👤"),
         elite_stat("رقم الحساب / العنوان", number or "—", "🔢")],
        ["✦ عدّل أو أوقف الوسيلة في أي وقت من «⚙️ إعدادات الدفع».",
         "✦ ستظهر للطالب مع أزرار نسخ رقم الحساب واسم صاحبه بلمسة."],
        "أكاديمية لمحة التعليمية • وسائل الدفع", icon="✅")
    try:
        await update.message.reply_text(card, reply_markup=ADMIN_KB, parse_mode=ParseMode.HTML)
    except Exception:
        await update.message.reply_text(_strip_html_tags(str(card)), reply_markup=ADMIN_KB)


async def ps_pmadd(update, context, payload):
    """حالات إضافة الوسيلة الفاخرة (شبه محادثة الإدارة):
    1 اسم مخصص ← 2 صاحب المحفظة ← 3 رقم الحساب | 4 شبكة مخصصة ← 5 عنوان USDT."""
    msg = update.message
    text = (msg.text or "").strip()
    if not _ps_payload_valid(payload) or "category" not in payload:
        context.user_data.pop("ps:pmadd", None)
        await msg.reply_text("↩️ أُلغيت عملية قديمة معلّقة. ابدأ من «➕ إضافة وسيلة دفع فاخرة» في إعدادات الدفع.")
        return
    if text in CANCEL_WORDS:
        context.user_data.pop("ps:pmadd", None)
        await msg.reply_text("أُلغيت إضافة الوسيلة — لم يُحفظ شيء.", reply_markup=ADMIN_KB)
        return
    stage = payload["stage"]
    if stage == 1:  # اسم الوسيلة المخصصة (محلية/دولية)
        if len(text) < 2:
            await msg.reply_text("اسم قصير، أعد الكتابة:")
            return
        context.user_data["ps:pmadd"] = {"stage": 2, "category": payload["category"], "name": text[:100]}
        holder_word = "اسم صاحب المحفظة" if payload["category"] == "local" else "اسم المستفيد (صاحب الحوالة)"
        await msg.reply_text(f"👤 أضف الآن {holder_word}:")
        return
    if stage == 2:  # اسم صاحب المحفظة/المستفيد
        if len(text) < 2:
            await msg.reply_text("الاسم قصير، أعد كتابته:")
            return
        context.user_data["ps:pmadd"] = {**payload, "stage": 3, "holder": text[:120]}
        await msg.reply_text("🔢 أضف الآن رقم الحساب أو رقم الهاتف (المحفظة):")
        return
    if stage == 3:  # رقم الحساب/الهاتف
        if len(text) < 4:
            await msg.reply_text("الرقم قصير جداً؛ أرسل رقم الحساب أو الهاتف كاملاً:")
            return
        context.user_data.pop("ps:pmadd", None)
        await _pm_add_save(update, context, payload, holder=payload.get("holder", ""),
                           number=text[:160])
        return
    if stage == 4:  # اسم شبكة USDT مخصصة
        if len(text) < 2:
            await msg.reply_text("اسم الشبكة قصير، أعد الكتابة:")
            return
        context.user_data["ps:pmadd"] = {**payload, "stage": 5, "network": text[:60]}
        await msg.reply_text("🔗 أضف الآن عنوان الشبكة (عنوان محفظة USDT):")
        return
    if stage == 5:  # عنوان محفظة USDT
        address = re.sub(r"\s+", "", text)
        if not re.fullmatch(r"[A-Za-z0-9_\-+:.]{20,120}", address):
            await msg.reply_text(
                "🔗 العنوان لا يبدو صحيحاً — عنوان المحفظة عادة 20-120 حرفاً بلا مسافات.\n"
                "أعد نسخه من تطبيق المحفظة، أو اكتب «إلغاء»:")
            return
        context.user_data.pop("ps:pmadd", None)
        await _pm_add_save(update, context, payload, number=address,
                           network=payload.get("network", ""))
        return
    context.user_data.pop("ps:pmadd", None)
    await msg.reply_text("↩️ انتهت جلسة الإضافة. ابدأ من «➕ إضافة وسيلة دفع فاخرة» من جديد.")


async def pm_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("للإدارة فقط.")
        return ConversationHandler.END
    try:
        await update.message.delete()  # ضغطة الزر تختفي فوراً
    except Exception:
        pass
    clear_pseudo(context)
    await update.message.reply_text("إضافة وسيلة دفع\n\nاكتب اسم الوسيلة (مثال: محفظة كاش تجريبي):",
                                    reply_markup=ReplyKeyboardRemove())
    return PM_NAME


async def pm_add_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if t in CANCEL_WORDS:
        context.user_data.pop("pm", None)
        await update.message.reply_text("أُلغي إضافة الوسيلة — لم يُحفظ شيء.",
                                        reply_markup=_role_menu_kb(update.effective_user.id))
        return ConversationHandler.END
    if len(t) < 2:
        await update.message.reply_text("اسم قصير، أعد الكتابة:")
        return PM_NAME
    context.user_data["pm"] = {"name": t[:100]}
    await update.message.reply_text("أرسل بيانات التحويل (أو «-» لإضافتها لاحقاً):")
    return PM_DETAILS


async def pm_add_details(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    context.user_data["pm"]["details"] = "" if t == "-" else t[:2500]
    await update.message.reply_text("💱 العملات المقبولة مفصولة بفواصل (مثال: YER,SAR) أو «*» للكل:")
    return PM_CURRENCIES


async def pm_add_curr(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    val = "" if t == "*" else ",".join(c.strip().upper() for c in t.split(",") if c.strip())
    context.user_data["pm"]["currencies"] = val
    await update.message.reply_text("٪ نسبة رسوم التحويل (0 إن لا يوجد):")
    return PM_FEE


async def pm_add_fee(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = context.user_data.pop("pm", None)
    if not d:
        await update.message.reply_text("انتهت الجلسة، ابدأ من جديد.")
        return ConversationHandler.END
    try:
        fee = float((update.message.text or "0").replace(",", "."))
        if fee < 0 or fee > 50:
            raise ValueError
    except ValueError:
        await update.message.reply_text("أرسل نسبة صحيحة 0-50:")
        return PM_FEE
    n = q("SELECT COUNT(*) AS c FROM payment_methods", fetch="one")["c"]
    q("""INSERT INTO payment_methods(method_key,method_name,payment_details,enabled,updated_at,currencies,fee_percent)
        VALUES(?,?,?,?,?,?,?)""",
      (f"custom_{n + 1}_{random.randint(100, 999)}", d["name"], d["details"], 1, now(),
       d["currencies"], fee))
    await update.message.reply_text(f"✅ أُضيفت وسيلة «{d['name']}» وهي مفعلة فوراً.", reply_markup=ADMIN_KB)
    return ConversationHandler.END


async def cur_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    try:
        await qry.answer()
    except Exception:
        pass
    if not is_admin(qry.from_user.id):
        return
    kb = [[InlineKeyboardButton(f"{currency_display(c)}" + (" ✅" if c == pricing_currency() else ""),
                                callback_data=f"curset:{c}")]
          for c in CURRENCIES]
    kb.append([InlineKeyboardButton("🔙", style="primary", callback_data="payset")])
    await swap(qry, "💱 اختر عملة التسعير الأساسية (تُسعَّر بها الدورات والاشتراكات):\n"
                    "الطالب يدفع بأي عملة يدعمها حسب أسعار الصرف التي تضعها أنت.",
               InlineKeyboardMarkup(kb))


async def curset_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    code = qry.data.split(":")[1]
    set_setting("pricing_currency", code)
    set_setting("currency_code", code)
    set_setting("currency_name", CURRENCIES.get(code, code))
    await qry.message.reply_text(f"✅ صارت عملة التسعير: {currency_display(code)}\n"
                                 "ملاحظة: يغيّر تسمية الأسعار ولا يحوّل المبالغ تلقائياً.")
    await cur_cb(update, context)


async def rates_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    pc = pricing_currency()
    rows = q("SELECT * FROM academy_settings WHERE setting_key LIKE 'rate_%' ORDER BY setting_key", fetch="all")
    lines = [f"💱 أسعار الصرف (من عملة التسعير {pc}):", ""]
    kb = []
    for r in rows:
        try:
            _, frm, to = r["setting_key"].split("_", 2)
        except ValueError:
            continue
        lines.append(f"• 1 {frm} = {fmt_amt(r['setting_value'])} {to}")
    lines.append("")
    lines.append("حدد زوجاً لإدخال/تعديل سعره (1 عملة التسعير = ؟ عملة الدفع):")
    for c in CURRENCIES:
        if c != pc:
            kb.append([InlineKeyboardButton(f"{pc} → {c}", callback_data=f"rateset:{pc}:{c}")])
    kb.append([InlineKeyboardButton("🔙", style="primary", callback_data="payset")])
    await swap(qry, "\n".join(lines), InlineKeyboardMarkup(kb))


async def rateset_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    _, frm, to = qry.data.split(":")
    context.user_data["ps:rate"] = {"from": frm, "to": to}
    await qry.message.reply_text(f"💱 أرسل سعر الصرف: كم يساوي 1 {frm} بالـ {to}؟\nمثال: 530")


async def ps_rate(update, context, payload):
    context.user_data.pop("ps:rate", None)
    try:
        rate = float((update.message.text or "").replace(",", "."))
        if rate <= 0 or rate > 1000000000:
            raise ValueError
    except ValueError:
        await update.message.reply_text("سعر غير صحيح. أعد المحاولة من قائمة أسعار الصرف.")
        return
    set_setting(f"rate_{payload['from']}_{payload['to']}", rate)
    await update.message.reply_text(
        f"✅ صار سعر الصرف: 1 {payload['from']} = {fmt_amt(rate)} {payload['to']}")

# ------------------------- الاشتراكات (إدارة) -------------------------
async def admin_subs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    plans = q("SELECT * FROM sub_plans ORDER BY tier,id", fetch="all")
    active_count = q("SELECT COUNT(*) AS c FROM subscriptions WHERE status='active' AND expires_at>?", (now(),), "one")["c"]
    pending_count = q("SELECT COUNT(*) AS c FROM payment_requests WHERE kind='subscription' AND status='pending'", fetch="one")["c"]
    facts = [elite_stat("الخطط", len(plans), "✦"), elite_stat("العضويات النشطة", active_count, "👥"),
             elite_stat("طلبات الدفع المعلقة", pending_count, "◷")]
    rows = []
    for p in plans:
        state = "🟢 مفعّلة" if p["enabled"] else "⚪ متوقفة"
        rows.append([InlineKeyboardButton(f"{state} · {p['name'][:22]}", callback_data=f"planview:{p['id']}")])
    rows.extend([[InlineKeyboardButton("➕ إنشاء عضوية جديدة", style="primary", callback_data="plannew")],
                 [InlineKeyboardButton("📥 طلبات الاشتراك المدفوعة", style="primary", callback_data="subpay")],
                 [InlineKeyboardButton("👥 إدارة المشتركين", style="primary", callback_data="subsu")]])
    card = elite_card("إدارة العضويات والاشتراكات", "تحكم كامل في الخطط والوصول وطلبات الطلاب",
        facts, ["من بطاقة كل عضوية يمكنك تعديل الاسم والوصف والفئة والسعر والمدة.",
                "طلبات الاشتراك المدفوعة تُراجع من مركز المدفوعات، ولا تُفعّل قبل اعتماد الإدارة."],
        "أكاديمية لمحة التعليمية • إدارة العضويات")
    await lux_screen(update, card, kb=InlineKeyboardMarkup(rows))


async def subpay_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.message.reply_text("هذه الصفحة متاحة للإدارة فقط."); return
    rows = q("SELECT * FROM payment_requests WHERE kind='subscription' AND status='pending' ORDER BY id DESC LIMIT 30", fetch="all")
    if not rows:
        await swap(qry, elite_card("طلبات الاشتراك", "لا توجد طلبات دفع معلقة حالياً.",
            [elite_stat("الحالة", "محدّث", "✓")], [], "أكاديمية لمحة التعليمية • الاشتراكات"),
            InlineKeyboardMarkup([[InlineKeyboardButton("↩️ إدارة العضويات", style="primary", callback_data="subsadmin")]]))
        return
    lines = []
    kb = []
    for req in rows:
        student = get_student(req["telegram_id"])
        plan = q("SELECT name FROM sub_plans WHERE id=?", (req["plan_id"],), "one")
        amount = money(req["pay_amount"] or req["amount"])
        lines.append(f"#{req['id']} · {plan['name'] if plan else 'عضوية'}\nالطالب: {student['full_name'] if student else req['telegram_id']}\nالمبلغ: {amount} · {req['method_name'] or '—'}")
        kb.append([InlineKeyboardButton(f"✅ اعتماد #{req['id']}", style="success", callback_data=f"pappr:{req['id']}"),
                   InlineKeyboardButton(f"❌ رفض #{req['id']}", style="danger", callback_data=f"prej:{req['id']}")])
    kb.append([InlineKeyboardButton("↩️ إدارة العضويات", style="primary", callback_data="subsadmin")])
    await swap(qry, elite_card("طلبات العضويات المدفوعة", "مراجعة إثباتات الدفع قبل تفعيل الوصول",
        [elite_stat("طلبات معلقة", len(rows), "◷")], lines, "أكاديمية لمحة التعليمية • مراجعة الدفع"), InlineKeyboardMarkup(kb))


async def plannew_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True); return
    tier_row = q("SELECT COALESCE(MAX(tier),0) AS t FROM sub_plans", fetch="one")
    tier = min(3, max(1, int(tier_row["t"] or 0) + 1))
    pid = q("INSERT INTO sub_plans(name,tier,price,duration_days,description,enabled) VALUES(?,?,0,30,'أضف وصف ومزايا العضوية من لوحة الإدارة.',0)",
            ("عضوية جديدة", tier))
    await _show_plan_admin_card(qry, pid)


async def _show_plan_admin_card(qry, pid):
    plan = q("SELECT * FROM sub_plans WHERE id=?", (pid,), "one")
    if not plan:
        await swap(qry, "العضوية غير موجودة."); return
    active = q("SELECT COUNT(*) AS c FROM subscriptions WHERE plan_id=? AND status='active' AND expires_at>?", (pid, now()), "one")["c"]
    facts = [elite_stat("الفئة", plan["tier"], "◆"),
             elite_stat("السعر", "مجانية" if not plan["price"] else money(plan["price"]), "◇"),
             elite_stat("المدة", f"{plan['duration_days']} يوم", "◷"),
             elite_stat("المشتركون النشطون", active, "👥"),
             elite_stat("الحالة", "مفعّلة" if plan["enabled"] else "متوقفة", "✦")]
    card = elite_card(plan["name"], "إعدادات العضوية ومزاياها", facts,
        [plan["description"] or "لم تتم إضافة وصف بعد.",
         "تعديل البيانات لا يغيّر اشتراكات الطلاب السابقة أو سجلات الدفع."],
        "أكاديمية لمحة التعليمية • محرر الباقات")
    kb = [[InlineKeyboardButton("✏️ الاسم", style="primary", callback_data=f"planf:{pid}:name"),
           InlineKeyboardButton("📝 الوصف والمميزات", style="primary", callback_data=f"planf:{pid}:description")],
          [InlineKeyboardButton("💰 السعر", style="primary", callback_data=f"planf:{pid}:price"),
           InlineKeyboardButton("⏳ المدة", style="primary", callback_data=f"planf:{pid}:days")],
          [InlineKeyboardButton("◆ الفئة", style="primary", callback_data=f"planf:{pid}:tier"),
           InlineKeyboardButton("🟢 تفعيل" if not plan["enabled"] else "⚪ إيقاف", style="danger", callback_data=f"planc:{pid}")],
          [InlineKeyboardButton("👥 المشتركين", style="primary", callback_data="subsu"),
           InlineKeyboardButton("📥 الطلبات", style="primary", callback_data="subpay")],
          [InlineKeyboardButton("↩️ كل العضويات", style="primary", callback_data="subsadmin")]]
    await swap(qry, card, InlineKeyboardMarkup(kb))


async def planview_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True); return
    try: pid = int(qry.data.split(":")[1])
    except Exception: return
    await _show_plan_admin_card(qry, pid)


async def subsadmin_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id): return
    plans = q("SELECT id,name,enabled FROM sub_plans ORDER BY tier,id", fetch="all")
    kb = [[InlineKeyboardButton(("🟢 " if p["enabled"] else "⚪ ") + p["name"][:35], callback_data=f"planview:{p['id']}")] for p in plans]
    kb.extend([[InlineKeyboardButton("➕ إنشاء عضوية", style="primary", callback_data="plannew")],
               [InlineKeyboardButton("👥 المشتركين", style="primary", callback_data="subsu")]])
    await swap(qry, elite_card("مكتبة العضويات", "إدارة خطط الأكاديمية", [elite_stat("عدد الخطط", len(plans), "✦")], [], "أكاديمية لمحة التعليمية • الإدارة"), InlineKeyboardMarkup(kb))


async def planf_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True); return
    _, pid, field = qry.data.split(":")
    context.user_data["ps:plan_edit"] = {"plan": int(pid), "field": field}
    prompts = {
        "name": "✏️ أرسل الاسم الجديد للعضوية (3 إلى 60 حرفاً):",
        "description": "📝 أرسل وصف العضوية ومميزاتها في رسالة واحدة (حتى 1200 حرف):",
        "price": "💰 أرسل السعر الجديد بعملة التسعير (0 = مجانية):",
        "days": "⏳ أرسل مدة الاشتراك بالأيام (1 إلى 3650):",
        "tier": "◆ أرسل فئة العضوية من 1 إلى 3:",
    }
    if field not in prompts:
        context.user_data.pop("ps:plan_edit", None)
        await qry.message.reply_text("حقل التعديل غير معروف.")
        return
    await qry.message.reply_text(prompts[field])


async def ps_plan_edit(update, context, payload):
    raw = (update.message.text or "").strip().replace(",", ".")
    context.user_data.pop("ps:plan_edit", None)
    plan = q("SELECT * FROM sub_plans WHERE id=?", (payload["plan"],), "one")
    if not plan:
        await update.message.reply_text("العضوية غير موجودة."); return
    field = payload["field"]
    try:
        if field == "price":
            value = float(raw)
            if not math.isfinite(value) or value < 0 or value > 100000000: raise ValueError
            q("UPDATE sub_plans SET price=? WHERE id=?", (value, plan["id"]))
        elif field == "days":
            value = int(raw)
            if not 1 <= value <= 3650: raise ValueError
            q("UPDATE sub_plans SET duration_days=? WHERE id=?", (value, plan["id"]))
        elif field == "name":
            if not 3 <= len(raw) <= 60: raise ValueError
            q("UPDATE sub_plans SET name=? WHERE id=?", (raw, plan["id"]))
        elif field == "description":
            if not 5 <= len(raw) <= 1200: raise ValueError
            q("UPDATE sub_plans SET description=? WHERE id=?", (raw, plan["id"]))
        elif field == "tier":
            value = int(raw)
            if value not in (1, 2, 3): raise ValueError
            q("UPDATE sub_plans SET tier=? WHERE id=?", (value, plan["id"]))
        else:
            raise ValueError
    except (ValueError, TypeError):
        context.user_data["ps:plan_edit"] = payload
        await update.message.reply_text("القيمة غير صحيحة. لم يتم حفظ أي تغيير؛ أعد إدخال قيمة صالحة أو أرسل /cancel.")
        return
    await update.message.reply_text("✅ تم حفظ إعدادات العضوية بنجاح. اشتراكات الطلاب الحالية لم تتأثر.")


async def planc_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    pid = int(qry.data.split(":")[1])
    p = q("SELECT enabled, name FROM sub_plans WHERE id=?", (pid,), "one")
    if not p:
        return
    if not p["enabled"]:
        plan = q("SELECT * FROM sub_plans WHERE id=?", (pid,), "one")
        generic_names = {"العضوية الأساسية", "العضوية الاحترافية", "عضوية VIP", "عضوية جديدة"}
        desc = (plan["description"] or "").strip()
        included = q("SELECT COUNT(*) AS c FROM courses WHERE sub_tier>0 AND sub_tier<=? AND is_published=1 AND approval='approved'",
                     (plan["tier"],), "one")["c"]
        problems = []
        if (plan["name"] or "").strip() in generic_names:
            problems.append("غيّر الاسم الافتراضي")
        if len(desc) < 25 or "أضف وصف" in desc:
            problems.append("أضف وصفاً ومميزات حقيقية (25 حرفاً على الأقل)")
        if int(plan["duration_days"] or 0) < 1:
            problems.append("حدد مدة صحيحة")
        if int(plan["tier"] or 0) not in (1, 2, 3):
            problems.append("حدد فئة صحيحة")
        if included < 1:
            problems.append("اربط دورة منشورة واحدة على الأقل بفئة هذه العضوية أو فئة أدنى")
        if problems:
            await swap(qry, elite_card("العضوية غير جاهزة للنشر", "أكمل إعداد الباقة قبل إتاحتها للطلاب", [],
                ["• " + item for item in problems], "أكاديمية لمحة التعليمية • فحص الباقة"),
                InlineKeyboardMarkup([[InlineKeyboardButton("✏️ تعديل العضوية", style="primary", callback_data=f"planview:{pid}")],
                                      [InlineKeyboardButton("↩️ إدارة العضويات", style="primary", callback_data="subsadmin")]]))
            return
        q("UPDATE sub_plans SET enabled=1 WHERE id=?", (pid,))
        await qry.message.reply_text(f"✅ تم نشر «{plan['name']}» بعد التحقق من بياناتها وربطها بالدورات.")
    else:
        q("UPDATE sub_plans SET enabled=0 WHERE id=?", (pid,))
        await qry.message.reply_text(f"⏸ تم إيقاف «{p['name']}». لم تتأثر اشتراكات الطلاب السابقة.")


async def subsu_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    rows = q("""SELECT sub.*, s.full_name, p.name AS pname FROM subscriptions sub
             JOIN students s ON s.id=sub.student_id JOIN sub_plans p ON p.id=sub.plan_id
             WHERE sub.status='active' AND sub.expires_at>? ORDER BY sub.expires_at""",
             (now(),), "all")
    if not rows:
        await swap(qry, "لا يوجد مشتركون نشطون.")
        return
    kb = [[InlineKeyboardButton(f"{r['full_name'][:18]} | {r['pname'][:12]} | {r['expires_at'][:10]}",
                                callback_data=f"subv:{r['id']}")] for r in rows[:25]]
    await swap(qry, f"👥 المشتركون النشطون ({len(rows)}):", InlineKeyboardMarkup(kb))


async def subv_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True); return
    sub = q("""SELECT sub.*, s.full_name, p.name AS pname FROM subscriptions sub
             JOIN students s ON s.id=sub.student_id JOIN sub_plans p ON p.id=sub.plan_id
             WHERE sub.id=?""", (int(qry.data.split(":")[1]),), "one")
    if not sub:
        return
    kb = [[InlineKeyboardButton("➕ تمديد بأيام", style="primary", callback_data=f"subext:{sub['id']}")],
          [InlineKeyboardButton("⏹ إنهاء الاشتراك الآن", style="danger", callback_data=f"subx:{sub['id']}")],
          [InlineKeyboardButton("🔙", style="primary", callback_data="subsu")]]
    await swap(qry, f"⭐ اشتراك #{sub['id']}\n👤 {sub['full_name']}\n"
                    f"الخطة: {sub['pname']} (فئة {sub['tier']})\n"
                    f"من {sub['starts_at']} إلى {sub['expires_at']}",
               InlineKeyboardMarkup(kb))


async def subext_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True); return
    context.user_data["ps:sub_extend"] = int(qry.data.split(":")[1])
    await qry.message.reply_text("➕ أرسل عدد أيام التمديد:")


async def ps_sub_extend(update, context, sub_id):
    context.user_data.pop("ps:sub_extend", None)
    try:
        days = int((update.message.text or "").strip())
        if days < 1 or days > 3650:
            raise ValueError
    except ValueError:
        await update.message.reply_text("أرسل عدداً صحيحاً للأيام.")
        return
    sub = q("SELECT * FROM subscriptions WHERE id=?", (sub_id,), "one")
    if not sub:
        return
    base = parse_ts(sub["expires_at"]) or datetime.now()
    new_exp = (base + timedelta(days=days)).strftime(TS_FMT)
    q("UPDATE subscriptions SET expires_at=?, status='active', reminded=0 WHERE id=?", (new_exp, sub_id))
    sync_subscription_enrollments(sub["student_id"], sub["tier"])
    st = student_by_id(sub["student_id"])
    await update.message.reply_text(f"✅ مُدد الاشتراك حتى {new_exp}.")
    if st:
        await notify(context.bot, st["telegram_id"],
               f"⭐ مُدد اشتراكك {days} يوماً — ينتهي الآن في {new_exp}.")


async def subx_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    sub_id = int(qry.data.split(":")[1])
    sub = q("SELECT * FROM subscriptions WHERE id=?", (sub_id,), "one")
    if not sub:
        return
    q("UPDATE subscriptions SET status='expired' WHERE id=?", (sub_id,))
    expire_subscription_enrollments(sub["student_id"])
    st = student_by_id(sub["student_id"])
    await qry.message.reply_text("⏹ أُنهي الاشتراك وأُوقفت مزاياه.")
    if st:
        await notify(context.bot, st["telegram_id"],
               "ℹ️ أنهت الإدارة اشتراكك. لمتابعة الوصول للمحتوى المشمول جدد اشتراكك من «👑 العضويات الفاخرة».")

# ------------------------- الإحالات والسحب -------------------------
async def admin_referrals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    n_ref = q("SELECT COUNT(*) AS c FROM referrals", fetch="one")["c"]
    n_buy = q("SELECT COUNT(*) AS c FROM referrals WHERE status='purchased'", fetch="one")["c"]
    rewards = q("SELECT COALESCE(SUM(amount),0) AS s FROM wallet_tx WHERE kind='reward'", fetch="one")["s"]
    lines = ["🎁 الإحالات والمكافآت", "",
             f"👥 إجمالي الإحالات: {n_ref}",
             f"🛒 إحالات اشترت: {n_buy}",
             f"💵 مكافآت مُحتسبة (كل الحالات): {fmt_amt(rewards)} {pricing_currency()}",
             f"٪ نسبة المكافأة: {get_setting('reward_percent', '10')}%",
             f"⏳ مدة التأمين: {get_setting('reward_hold_days', '3')} يوم"]
    kb = [[InlineKeyboardButton("💸 طلبات السحب المعلقة", style="primary", callback_data="wdlist")]]
    wd = q("SELECT COUNT(*) AS c FROM wallet_tx WHERE kind='withdrawal' AND status='requested'", fetch="one")["c"]
    if wd:
        kb[0].insert(0, InlineKeyboardButton(f"🔔 {wd}", callback_data="wdlist"))
    await lux_screen(update, "\n".join(lines), kb=InlineKeyboardMarkup(kb))


async def wdlist_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "payments")):
        return
    rows = q("""SELECT w.*, s.full_name, vr.id AS v12_request_id, pm.provider_name,
                    pm.account_holder, pm.account_identifier
             FROM wallet_tx w JOIN students s ON s.id=w.student_id
             LEFT JOIN instructor_withdrawal_requests vr ON vr.wallet_tx_id=w.id
             LEFT JOIN instructor_payout_methods pm ON pm.id=vr.payout_method_id
             WHERE w.kind='withdrawal' AND w.status='requested' ORDER BY w.id""", fetch="all")
    if not rows:
        await swap(qry, "لا توجد طلبات سحب معلقة ✅")
        return
    kb = []
    lines = ["💸 طلبات السحب المعلقة:", ""]
    for r in rows:
        lines.append(f"#{r['id']} — {r['full_name']} — {fmt_amt(r['amount'])} {r['currency']}")
        if r["v12_request_id"]:
            lines.append(f"طلب مدرب #{r['v12_request_id']} | {r['provider_name']} | {r['account_holder']} | {r['account_identifier']}")
        kb.append([InlineKeyboardButton(f"✅ اعتماد #{r['id']}", style="success", callback_data=f"wd:{r['id']}:ok"),
                   InlineKeyboardButton("❌ رفض", style="danger", callback_data=f"wd:{r['id']}:no")])
    await swap(qry, "\n".join(lines), InlineKeyboardMarkup(kb))


async def wd_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "payments")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    _, txid, action = qry.data.split(":")
    w = q("SELECT * FROM wallet_tx WHERE id=? AND kind='withdrawal'", (int(txid),), "one")
    if not w or w["status"] != "requested":
        await qry.answer("مراجَع مسبقاً", show_alert=True)
        return
    s = student_by_id(w["student_id"])
    v12_request = q("SELECT * FROM instructor_withdrawal_requests WHERE wallet_tx_id=?", (w["id"],), "one")
    if v12_request:
        if v12_request["status"] != "pending":
            await qry.answer("تمت مراجعة هذا الطلب مسبقاً", show_alert=True)
            return
        if action == "ok":
            conflict = False
            with tx() as con:
                current = con.execute("SELECT * FROM instructor_withdrawal_requests WHERE id=?", (v12_request["id"],)).fetchone()
                if not current or current["status"] != "pending":
                    conflict = True
                else:
                    con.execute("UPDATE wallet_tx SET status='paid', updated_at=? WHERE id=? AND status='requested'", (now(), w["id"]))
                    con.execute("UPDATE instructor_withdrawal_requests SET status='paid', reviewed_at=?, reviewed_by=?, paid_at=? WHERE id=?",
                                (now(), qry.from_user.id, now(), v12_request["id"]))
            if conflict:
                await qry.answer("تمت مراجعة الطلب مسبقاً", show_alert=True)
                return
            _v12_audit(qry.from_user.id, "instructor_withdrawal_paid", "withdrawal_request", v12_request["id"])
            finance_log("instructor_withdrawal_paid", w["amount"], w["currency"], "wallet", w["id"],
                        f"سحب مستحقات مدرب: {s['full_name'] if s else w['student_id']}")
            await qry.message.reply_text(f"✅ تم اعتماد وصرف طلب سحب المدرب #{v12_request['id']}.")
            if s:
                await notify(context.bot, s["telegram_id"], f"✅ تم اعتماد طلب سحب مستحقاتك #{v12_request['id']} بمبلغ {fmt_amt(w['amount'])} {w['currency']}.")
        else:
            conflict = False
            with tx() as con:
                current = con.execute("SELECT * FROM instructor_withdrawal_requests WHERE id=?", (v12_request["id"],)).fetchone()
                if not current or current["status"] != "pending":
                    conflict = True
                else:
                    con.execute("UPDATE wallet_tx SET status='rejected', updated_at=? WHERE id=? AND status='requested'", (now(), w["id"]))
                    con.execute("UPDATE instructor_withdrawal_requests SET status='rejected', reviewed_at=?, reviewed_by=?, admin_note=? WHERE id=?",
                                (now(), qry.from_user.id, "رُفض الطلب من لوحة الإدارة", v12_request["id"]))
            if conflict:
                await qry.answer("تمت مراجعة الطلب مسبقاً", show_alert=True)
                return
            _v12_audit(qry.from_user.id, "instructor_withdrawal_rejected", "withdrawal_request", v12_request["id"])
            finance_log("instructor_withdrawal_rejected", w["amount"], w["currency"], "wallet", w["id"],
                        f"رفض سحب مستحقات مدرب: {s['full_name'] if s else w['student_id']}")
            await qry.message.reply_text(f"❌ رُفض طلب سحب المدرب #{v12_request['id']} وأُعيد المبلغ إلى رصيده المتاح.")
            if s:
                await notify(context.bot, s["telegram_id"], f"❌ رُفض طلب سحب مستحقاتك #{v12_request['id']} وأُعيد المبلغ إلى رصيدك.")
        return
    if action == "ok":
        avail, _, _ = wallet_summary(w["student_id"])
        if avail < w["amount"]:
            await qry.answer("رصيد الطالب لا يغطي المبلغ!", show_alert=True)
            return
        q("UPDATE wallet_tx SET status='paid', updated_at=? WHERE id=?", (now(), w["id"]))
        finance_log("withdrawal_paid", w["amount"], w["currency"], "wallet", w["id"],
                    f"سحب {s['full_name'] if s else ''}")
        await qry.message.reply_text(f"✅ اعتُمد السحب #{w['id']} ({fmt_amt(w['amount'])} {w['currency']}).")
        if s:
            await notify(context.bot, s["telegram_id"],
                   f"✅ اعتُمد طلب سحبك #{w['id']} بمبلغ {fmt_amt(w['amount'])} {w['currency']}.\nسيتم التحويل قريباً.")
    else:
        q("UPDATE wallet_tx SET status='rejected', updated_at=? WHERE id=?", (now(), w["id"]))
        await qry.message.reply_text(f"❌ رُفض طلب السحب #{w['id']} وارجع المبلغ لمحفظة الطالب.")
        if s:
            await notify(context.bot, s["telegram_id"],
                   f"ℹ️ رُفض طلب السحب #{w['id']}. المبلغ عاد لمحفظتك، ويمكنك المحاولة لاحقاً أو التواصل مع الدعم.")

# ------------------------- الشهادات -------------------------
async def admin_certs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not (is_admin(update.effective_user.id) or can(update.effective_user.id, "certs")):
        await update.message.reply_text("⛔ ليس لديك صلاحية.")
        return
    n = q("SELECT COUNT(*) AS c FROM certificates", fetch="one")["c"]
    n_active = q("SELECT COUNT(*) AS c FROM certificates WHERE COALESCE(status,'active')='active'", fetch="one")["c"]
    n_suspended = q("SELECT COUNT(*) AS c FROM certificates WHERE status='suspended'", fetch="one")["c"]
    n_rev = q("SELECT COUNT(*) AS c FROM certificates WHERE status='revoked'", fetch="one")["c"]
    pending_v12 = q("SELECT COUNT(*) AS c FROM certificate_requests WHERE status='pending'", fetch="one")["c"]
    kb = [[InlineKeyboardButton("➕ إصدار شهادة يدوياً", style="primary", callback_data="certm"),
           InlineKeyboardButton("🔍 تحقق من شهادة", style="primary", callback_data="certv")],
          [InlineKeyboardButton(f"🎓 طلبات الشهادات المعلقة ({pending_v12})", style="primary", callback_data="v12certlist")],
          [InlineKeyboardButton(
              "⚡ الاعتماد التلقائي للشهادات: " + ("مفعّل" if get_setting("v12_auto_approve_certificates", "0") == "1" else "متوقف"), style="primary",
              callback_data="v12certautotoggle")],
          [InlineKeyboardButton("📚 جميع الشهادات وإدارتها", style="primary", callback_data="certadmin:0:all")],
          [InlineKeyboardButton("🛠 البحث برقم الشهادة", style="success", callback_data="certmg")]]
    dashboard_text = (f"🏆 مركز إدارة الشهادات\nإجمالي الشهادات: {n}\n"
                      f"سارية: {n_active} · موقوفة: {n_suspended} · ملغاة: {n_rev}\n"
                      f"طلبات الإصدار المعلقة: {pending_v12}\n\nاختر الإجراء المطلوب من الأسفل.")
    await lux_screen(update, dashboard_text, kb=InlineKeyboardMarkup(kb))


async def certm_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "certs")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    context.user_data["ps:certm"] = {"stage": 1}
    await qry.message.reply_text("➕ إصدار يدوي: أرسل معرف الطالب (Telegram ID):")


async def ps_certm(update, context, payload):
    text = (update.message.text or "").strip()
    if payload["stage"] == 1:
        try:
            uid = int(text)
        except ValueError:
            await update.message.reply_text("أرسل معرفاً رقمياً صحيحاً:")
            return
        if not get_student(uid):
            await update.message.reply_text("لا يوجد طالب بهذا المعرف. أُلغي الأمر.")
            context.user_data.pop("ps:certm", None)
            return
        context.user_data["ps:certm"] = {"stage": 2, "uid": uid}
        await update.message.reply_text("الآن أرسل رقم الدورة:")
        return
    context.user_data.pop("ps:certm", None)
    try:
        cid = int(text)
    except ValueError:
        await update.message.reply_text("رقم دورة غير صحيح. ألغيت الأمر.")
        return
    course = course_by_id(cid)
    if not course:
        await update.message.reply_text("لا توجد دورة بهذا الرقم.")
        return
    uid = payload["uid"]
    s = get_student(uid)
    cert = issue_certificate(s["id"], cid, force=True)
    if not cert:
        await update.message.reply_text("تعذر الإصدار (قد تكون هناك شهادة سابقة).")
        return
    _v12_audit(update.effective_user.id, "manual_certificate_issued", "certificate", cert["id"])
    bu = bot_username(context)
    # V14.8.0: توليد PDF خارج حلقة الأحداث — لا تجميد للأكاديمية أثناء الإصدار اليدوي
    path = await asyncio.to_thread(
        build_certificate_pdf, cert["student_name"], cert["course_title"],
        cert["code"], cert["grade"], bu)
    if path and _valid_certificate_pdf(path):
        q("UPDATE certificates SET pdf_path=? WHERE id=?", (path, cert["id"]))
    else:
        path = None
    await update.message.reply_text(f"✅ أُصدرت الشهادة {cert['code']} لـ {s['full_name']}.")
    try:
        if path:
            with open(path, "rb") as pdf_file:
                await context.bot.send_document(uid, pdf_file,
                                                caption=f"🏆 شهادتك في «{cert['course_title']}»\n🔑 {cert['code']}",
                                                filename=f"LAMHAH_Certificate_{cert['code']}.pdf",
                                                protect_content=False)
        else:
            await notify(context.bot, uid,
                         f"🏆 منحتك الإدارة شهادة في «{cert['course_title']}»\n🔑 {cert['code']}")
    except Exception as exc:
        log.warning("إرسال شهادة يدوية فشل: %s", exc)


async def certv_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    await qry.message.reply_text("🔍 أرسل أمر /verify متبوعاً برقم الشهادة، مثال:\n/verify LMHA-XXXXXXX")

# ------------------------- إعلان / تقارير / مكتبة -------------------------
async def broadcast_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("للإدارة فقط.")
        return ConversationHandler.END
    try:
        await update.message.delete()  # ضغطة الزر تختفي فوراً
    except Exception:
        pass
    clear_pseudo(context)
    await update.message.reply_text(
        elite_card("📢 إعلان رسمي جديد", "بطاقة ملكية تصل جميع أعضاء الأكاديمية فوراً",
                   [elite_stat("المستلمون", "كل الأعضاء — بمن فيهم حسابك كإثبات وصول", "📮")],
                   ["✍️ اكتب الآن نص الإعلان في رسالة واحدة وسيتحول تلقائياً إلى بطاقة ملكية أنيقة.",
                    "🚫 للإلغاء في أي لحظة: اكتب «إلغاء»."],
                   "أكاديمية لمحة التعليمية • الإعلانات", icon="📢"),
        reply_markup=ReplyKeyboardRemove(), parse_mode=ParseMode.HTML)
    return BROADCAST


async def broadcast_finish(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (update.message.text or "").strip()
    if text in CANCEL_WORDS:
        await update.message.reply_text("أُلغي الإرسال — لم يصل أي إعلان لأحد.",
                                        reply_markup=_role_menu_kb(update.effective_user.id))
        return ConversationHandler.END
    if len(text) < 2:
        await update.message.reply_text("اكتب نصاً أطول، أو اكتب «إلغاء» للخروج:")
        return BROADCAST
    status = await update.message.reply_text("⏳ جارٍ الإرسال…")
    # البطاقة الملكية للإعلان (V14.7.0): نص المدير يُهرَّب إلزامياً — لا رموز أبداً.
    card = EliteHTML(
        ELITE_BRAND + "\n"
        "📢 <b>إعلان رسمي من الإدارة</b>\n"
        "<i>بيان جديد يصل جميع أعضاء أكاديمية لمحة التعليمية</i>\n"
        + ELITE_RULE + "\n\n"
        + "<blockquote expandable>" + _elite_esc(text) + "</blockquote>\n\n"
        + ELITE_THIN_RULE + "\n"
        + "👑 <b>إدارة أكاديمية لمحة التعليمية</b>")

    # V14.8.0 — البث في مهمة خلفية: الأكاديمية كلها تستمر بالعمل أثناء الإرسال
    # (كان البث يجمد كل المعالجات حتى اكتماله)، والتقرير يصل المدير فور الاكتمال.
    admin_msg = update.message
    bot = context.bot

    async def _run_broadcast():
        try:
            failed_ids = []
            sent, failed = await broadcast_all(bot, card, audience="all", failed_out=failed_ids)
            total = sent + failed
            if total == 0:
                result = ("📭 لا يوجد أي حساب مستلم بعد — الأكاديمية بلا أعضاء حالياً.\n"
                          "أول عضو يسجل سيستلم إعلاناتك فوراً بهذه البطاقة الفاخرة.")
            elif failed == 0:
                result = f"✅ اكتمل الإرسال بنجاح — وصل الإعلان إلى {sent} حساب (منها نسختك الفورية كإثبات وصول)."
            else:
                result = (f"📬 اكتمل الإرسال — وصل إلى {sent} حساب، وتعذر الوصول إلى {failed}.\n"
                          "✦ السبب المعتاد: حساب أوقف البوت أو حظر مراسلة البوتات — سيستلم الإعلان عند أي تفاعل قادم.")
                if failed_ids and len(failed_ids) <= 10:
                    result += "\n📌 المعرفات: " + "، ".join(str(x) for x in failed_ids)
            try:
                await status.edit_text(elite_card(
                    "نتيجة بث الإعلان", "تقرير فوري بعد اكتمال العملية",
                    [elite_stat("الحسابات المستهدفة", total, "📮"),
                     elite_stat("وصل بنجاح", sent, "✅"),
                     elite_stat("تعذر وصوله", failed, "⚠️")],
                    [result],
                    "أكاديمية لمحة التعليمية • الإعلانات", icon="📢"),
                    parse_mode=ParseMode.HTML)
            except Exception:
                try:
                    await status.edit_text(result)
                except Exception:
                    pass
            try:
                alog(ADMIN_ID, "broadcast", "audience:all", f"sent={sent};failed={failed}")
            except Exception:
                pass
        except Exception as exc:
            log.exception("فشل بث الإعلان العام")
            try:
                await status.edit_text(
                    "⚠️ تعذر إتمام بث الإعلان الآن — لم تُرسل أي نسخة.\n"
                    "أعد المحاولة بعد لحظات؛ وإن تكرر فأرسل لقطة من هذه الرسالة للدعم الفني.\n"
                    f"(السبب التقني: {str(exc)[:120]})")
            except Exception:
                pass
        finally:
            try:
                await admin_msg.reply_text("لوحة الإدارة:", reply_markup=ADMIN_KB)
            except Exception:
                pass

    asyncio.create_task(_run_broadcast())
    return ConversationHandler.END


async def admin_reports(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not (is_admin(update.effective_user.id) or can(update.effective_user.id, "reports")):
        await update.message.reply_text("⛔ ليس لديك صلاحية.")
        return
    pc = pricing_currency()
    month = datetime.now().strftime("%Y-%m")
    n_stu = q("SELECT COUNT(*) AS c FROM students", fetch="one")["c"]
    n_active = q("SELECT COUNT(*) AS c FROM students WHERE COALESCE(account_state,'active')='active'", fetch="one")["c"]
    n_banned = q("SELECT COUNT(*) AS c FROM students WHERE COALESCE(account_state,'active') IN ('banned','suspended')", fetch="one")["c"]
    n_crs = q("SELECT COUNT(*) AS c FROM courses", fetch="one")["c"]
    n_pub = q("SELECT COUNT(*) AS c FROM courses WHERE is_published=1 AND approval='approved' AND COALESCE(archived,0)=0", fetch="one")["c"]
    n_les = q("SELECT COUNT(*) AS c FROM lessons", fetch="one")["c"]
    n_enr = q("SELECT COUNT(*) AS c FROM enrollments WHERE status='active'", fetch="one")["c"]
    n_sub = q("SELECT COUNT(*) AS c FROM subscriptions WHERE status='active' AND expires_at>?",
              (now(),), "one")["c"]
    rev_all = q("SELECT COALESCE(SUM(amount),0) AS s FROM finance_log WHERE kind='payment_in'",
                fetch="one")["s"]
    rev_month = q("SELECT COALESCE(SUM(amount),0) AS s FROM finance_log WHERE kind='payment_in' AND created_at LIKE ?",
                  (f"{month}%",), "one")["s"]
    sub_rev = q("SELECT COALESCE(SUM(amount),0) AS s FROM finance_log WHERE kind='subscription_in'",
                fetch="one")["s"]
    refunds = q("SELECT COALESCE(SUM(amount),0) AS s FROM finance_log WHERE kind='refund_out'",
                fetch="one")["s"]
    dues = q("SELECT COALESCE(SUM(amount),0) AS s FROM finance_log WHERE kind='instructor_due'",
             fetch="one")["s"]
    pending_pay = q("SELECT COUNT(*) AS c FROM payment_requests WHERE status='pending'", fetch="one")["c"]
    pending_wd = q("SELECT COUNT(*) AS c FROM wallet_tx WHERE kind='withdrawal' AND status='requested'",
                   fetch="one")["c"]
    n_cert = q("SELECT COUNT(*) AS c FROM certificates WHERE COALESCE(status,'active')='active'", fetch="one")["c"]
    n_cert_rev = q("SELECT COUNT(*) AS c FROM certificates WHERE status='revoked'", fetch="one")["c"]
    top = q("""SELECT c.id, c.title, COUNT(e.id) AS n FROM courses c
             JOIN enrollments e ON e.course_id=c.id AND e.status='active'
             GROUP BY c.id, c.title ORDER BY n DESC LIMIT 5""", fetch="all")
    # نسبة إكمال الدورات (متوسط مرجح بعدد الطلاب)
    total_pct, total_enr = 0, 0
    for c in q("SELECT id FROM courses", fetch="all"):
        rows = q("""SELECT e.student_id FROM enrollments e WHERE e.course_id=? AND e.status='active'""", (c["id"],), "all")
        for r in rows[:50]:
            total_pct += course_progress(r["student_id"], c["id"])[2]
            total_enr += 1
    comp = round(total_pct / total_enr, 1) if total_enr else 0
    lines = ["📊 تقارير الأكاديمية", "",
             f"👥 الطلاب: {n_stu} (نشطون {n_active} | ممنوعون {n_banned})",
             f"📚 الدورات: {n_crs} (منشورة {n_pub}) | 📖 الدروس: {n_les}",
             f"🎓 تسجيلات نشطة: {n_enr} | نسبة الإكمال: {comp}% | ⭐ اشتراكات نشطة: {n_sub}", "",
             f"💰 إيرادات الدورات: {fmt_amt(rev_all)} {pc} (هذا الشهر: {fmt_amt(rev_month)})",
             f"⭐ إيرادات الاشتراكات: {fmt_amt(sub_rev)} {pc} | 💸 مستردات: {fmt_amt(refunds)} {pc}",
             f"👨‍🏫 مستحقات المدربين: {fmt_amt(dues)} {pc}",
             f"🏆 شهادات نشطة: {n_cert} | ⛔ ملغاة: {n_cert_rev}",
             f"⏳ طلبات دفع معلقة: {pending_pay} | طلبات سحب: {pending_wd}", ""]
    if top:
        lines.append("🏆 الأكثر تسجيلاً:")
        for r in top:
            lines.append(f"• {r['title'][:30]} — {r['n']} طالب")
    kb = [[InlineKeyboardButton("📅 اليوم", style="primary", callback_data="repf:1"),
           InlineKeyboardButton("📅 7 أيام", style="primary", callback_data="repf:7"),
           InlineKeyboardButton("📅 30 يوماً", style="primary", callback_data="repf:30")],
          [InlineKeyboardButton("👨‍🏫 أداء المدربين", style="primary", callback_data="insperf"),
           InlineKeyboardButton("📥 تصدير CSV", style="primary", callback_data="repcsv")]]
    await lux_screen(update, "\n".join(lines), kb=InlineKeyboardMarkup(kb))

# ------------------------- المكتبة (إدارة) -------------------------
async def admin_library(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إدارة المكتبة الرقمية — بطاقة ملكية وإضافة/حذف بأزرار فعّالة (V14.7.0).

    الإصلاح الجذري (بلاغ المالك: «لا يوجد أزرار إضافة مادة — كل شيء يظهر كتابة»):
    كانت لوحة الإدارة تخفي الأزرار كلها عند فراغ الجدول (شرط len(kb)>1) — فبعد
    التصفير تصبح الشاشة نصاً جافاً بلا أي زر ولا يمكن الإضافة إطلاقاً.
    الآن: زر «➕ إضافة مادة جديدة» يظهر **دائماً وبلا أي شرط** — حتى وأول مادة
    لم تُضف بعد؛ والعناصر الموجودة تتطلب تحته. الأزرار فعّالة في كل الحالات."""
    if not is_admin(update.effective_user.id):
        return
    rows = q("SELECT * FROM library_items ORDER BY id DESC LIMIT 20", fetch="all")
    kb = [[InlineKeyboardButton("➕ إضافة مادة جديدة", style="primary", callback_data="libadd")]]
    for r in rows:
        mark = "📘" if (r['file_type'] or '') == 'text' else "📄"
        kb.append([InlineKeyboardButton(f"{mark} {r['title'][:30]}", callback_data=f"libi:{r['id']}"),
                   InlineKeyboardButton("🗑", style="danger", callback_data=f"libx:{r['id']}")])
    await lux_screen(update, elite_card(
        "إدارة المكتبة الرقمية", "أضف كتباً ومراجع حقيقية تصل للطلاب فوراً",
        [elite_stat("المواد المنشورة", len(rows), "📄"),
         elite_stat("كتب مصغرة نصية", sum(1 for r in rows if (r['file_type'] or '') == 'text'), "📘")],
        ["✦ «➕ إضافة مادة جديدة» بالأسفل فعّال دائماً حتى والقسم فارغ تماماً — اضغطه وابدأ فوراً.",
         "✦ الخطوات: عنوان المادة ← وصف موجز ← ملف (PDF/صورة/فيديو) أو محتوى نصي ليصبح كتاباً مصغراً.",
         "✦ أي مادة تضيفها تظهر مباشرة في مكتبة كل الطلاب دون أي خطوة إضافية."],
        "أكاديمية لمحة التعليمية • المكتبة", icon="📖"),
        kb=InlineKeyboardMarkup(kb))


async def libadd_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    # نظافة الحالات: أي عملية قديمة معلقة تُشال أولاً — تدفق واحد نشط في كل لحظة (V14.6.1)
    clear_pseudo(context)
    context.user_data["ps:lib_add"] = {"stage": 1}
    await qry.message.reply_text("📚 إضافة مادة للمكتبة\n\nاكتب عنوان المادة:\n\n"
                                 "💡 بعد العنوان والوصف يمكنك إرفاق ملف (PDF/صورة/فيديو) "
                                 "أو إرسال المحتوى نصاً ليصبح كتاباً مصغراً يُقرأ داخل الأكاديمية مباشرة.\n"
                                 "🚫 للإلغاء في أي لحظة: اكتب «إلغاء».")


async def libx_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """حذف مادة مكتبة — بتأكيد مزدوج فاخر (V14.8.0): كانت ضغطة واحدة تمحو
    المادة نهائياً بلا سؤال — العلة الوحيدة في الأكاديمية بلا حارس تأكيد."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    item = q("SELECT * FROM library_items WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not item:
        await qry.answer("المادة غير موجودة", show_alert=True)
        return
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("⚠️ نعم احذفها نهائياً", style="danger", callback_data=f"libx2:{item['id']}")],
                               [InlineKeyboardButton("🔙 تراجع", style="primary", callback_data="libback")]])
    await qry.message.reply_text(
        elite_card("تأكيد حذف مادة من المكتبة", "الحذف نهائي ولا يمكن التراجع عنه",
                   [elite_stat("المادة", item["title"][:80], "📘")],
                   ["✦ ستفقد المادة من مكتبة كل الطلاب فوراً.",
                    "✦ إن كانت مجرد تجربة فاضغط «تراجع»."],
                   "أكاديمية لمحة التعليمية • المكتبة", icon="🗑"),
        parse_mode=ParseMode.HTML, reply_markup=kb)


async def libx2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    q("DELETE FROM library_items WHERE id=?", (int(qry.data.split(":")[1]),))
    await qry.message.reply_text("🗑 حُذفت المادة من المكتبة نهائياً.")


async def libback_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    u = make_eff_update(qry)
    await admin_library(u, context)

# ------------------------- المسارات (إدارة) -------------------------
async def admin_paths(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إدارة المسارات التعليمية — إنشاء بالأزرار بلا كتابة أرقام (V14.7.0).

    الإصلاح الجذري (بلاغ المالك: «لا يوجد أزرار إضافة مسار — كل شيء يظهر كتابة»):
    الشرط len(kb)>2 كان يخفي زرّي «إنشاء مسار جديد» و«إضافة دورة لمسار» عند فراغ
    جدول المسارات (وهي الحالة الطبيعية بعد التصفير) — فتصبح الشاشة نصاً جافاً.
    الآن: الزران يظهران **دائماً وبلا أي شرط**، والمسارات الموجودة تتطلب تحتهما."""
    rows = q("SELECT * FROM paths ORDER BY id DESC", fetch="all")
    n_links = q("SELECT COUNT(*) AS c FROM path_courses", fetch="one")["c"]
    kb = [[InlineKeyboardButton("➕ إنشاء مسار جديد", style="primary", callback_data="pthnew")],
          [InlineKeyboardButton("✨ إضافة دورة لمسار (بالأزرار)", style="primary", callback_data="pthadd")]]
    for r in rows:
        n = q("SELECT COUNT(*) AS c FROM path_courses WHERE path_id=?", (r["id"],), "one")["c"]
        kb.append([InlineKeyboardButton(f"🛤 {r['title'][:26]} ({n} دورة)", style="primary", callback_data=f"pthv:{r['id']}"),
                   InlineKeyboardButton("🗑", style="danger", callback_data=f"pthx:{r['id']}")])
    await lux_screen(update, elite_card(
        "إدارة المسارات التعليمية", "خطط تعلم متسلسلة تُعرض للطلاب بالترتيب",
        [elite_stat("المسارات", len(rows), "🛤"),
         elite_stat("دورات داخل المسارات", n_links, "📚")],
        ["✦ «➕ إنشاء مسار جديد» بالأسفل فعّال دائماً حتى والمسارات فارغة تماماً — اضغطه وابدأ فوراً.",
         "✦ الخطوات: عنوان المسار ← وصفه وهدفه المهني ← ثم أضف الدورات بالترتيب من نفس اللوحة.",
         "✦ إضافة الدورات للمسار بأزرار الاختيار كاملة — بلا كتابة أرقام إطلاقاً."],
        "أكاديمية لمحة التعليمية • المسارات", icon="🛤"),
        kb=InlineKeyboardMarkup(kb))


async def pthnew_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    # نظافة الحالات: أي عملية قديمة معلقة تُشال أولاً — تدفق واحد نشط في كل لحظة (V14.6.1)
    clear_pseudo(context)
    context.user_data["ps:path_new"] = {"stage": 1}
    await qry.message.reply_text("🛤 مسار جديد: اكتب عنوان المسار (مثال: مسار تطوير الويب):\n\n"
                                 "🚫 للإلغاء في أي لحظة: اكتب «إلغاء».")


async def ps_path_new(update, context, payload):
    msg = update.message
    # شفاء ذاتي: حالة قديمة تالفة من نسخة سابقة — تُشال برسالة واضحة بلا صمت
    if not _ps_payload_valid(payload):
        context.user_data.pop("ps:path_new", None)
        await msg.reply_text("↩️ أُلغيت عملية قديمة معلّقة من جلسة سابقة.\n"
                             "ابدأ من جديد من زر «🛤 إنشاء مسار جديد».")
        return
    text = (msg.text or "").strip()
    if payload["stage"] == 1:
        if len(text) < 3:
            await msg.reply_text("عنوان قصير، أعد الكتابة:")
            return
        context.user_data["ps:path_new"] = {"stage": 2, "title": text}
        await msg.reply_text("اكتب وصف المسار وهدفه المهني (الإلغاء: اكتب «إلغاء»):")
        return
    context.user_data.pop("ps:path_new", None)
    q("INSERT INTO paths(title,description,created_at) VALUES(?,?,?)",
      (payload["title"][:150], text[:1500], now()))
    await msg.reply_text("✅ أُنشئ المسار. أضف إليه الدورات بالترتيب من زر «✨ إضافة دورة لمسار».",
                         reply_markup=ADMIN_KB)


async def pthadd_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إضافة دورة لمسار — اختيار المسار والدورة بأزرار فعّالة بلا كتابة أرقام (V14.4.0)."""
    qry = update.callback_query
    await qry.answer()
    paths = q("SELECT * FROM paths ORDER BY id DESC", fetch="all")
    if not paths:
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("🛤 إنشاء مسار أولاً", style="primary", callback_data="pthnew")],
                                   [InlineKeyboardButton("🔙 إدارة المسارات", style="primary", callback_data="pthbackadm")]])
        await swap(qry, elite_card("لا توجد مسارات بعد", "أنشئ المسار أولاً ثم أضف إليه الدورات.",
                                   [], ["✦ زر «إنشاء مسار جديد» يبدأ العملية خطوتين فقط: العنوان ثم الوصف."],
                                   "أكاديمية لمحة التعليمية • المسارات", icon="🛤"), kb)
        return
    kb = [[InlineKeyboardButton(f"🛤 {p['title'][:34]}", style="primary", callback_data=f"pthpick:{p['id']}")]
          for p in paths]
    kb.append([InlineKeyboardButton("🔙 إدارة المسارات", style="primary", callback_data="pthbackadm")])
    await swap(qry, elite_card("إضافة دورة لمسار", "اختر المسار الهدف من الأزرار",
                               [elite_stat("الخطوة", "1 من 2 — المسار", "◆")],
                               ["✦ بعد اختيار المسار ستعرض دورات الأكاديمية كلها لأختيارها بالضغط."],
                               "أكاديمية لمحة التعليمية • المسارات", icon="✨"),
               InlineKeyboardMarkup(kb))


async def pthpick_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """الخطوة 2: عرض كل دورات الأكاديمية كأزرار لإضافتها للمسار المختار."""
    qry = update.callback_query
    await qry.answer()
    try:
        pid = int(qry.data.split(":")[1])
    except (ValueError, IndexError):
        return
    p = q("SELECT * FROM paths WHERE id=?", (pid,), "one")
    if not p:
        await swap(qry, elite_card("المسار غير موجود", "ربما حُذف من الإدارة.",
                                   [], [], "أكاديمية لمحة التعليمية • المسارات", icon="🛤"))
        return
    courses = q("SELECT * FROM courses WHERE archived=0 ORDER BY id DESC LIMIT 40", fetch="all")
    if not courses:
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 إدارة المسارات", style="primary", callback_data="pthbackadm")]])
        await swap(qry, elite_card("لا توجد دورات بعد", "أنشئ دورة أولاً ثم أضفها للمسار.",
                                   [], [], "أكاديمية لمحة التعليمية • المسارات", icon="📚"), kb)
        return
    existing = {int(r["course_id"]) for r in
                q("SELECT course_id FROM path_courses WHERE path_id=?", (pid,), "all")}
    kb = []
    row = []
    for c in courses:
        mark = "✅ " if c["id"] in existing else "➕ "
        row.append(InlineKeyboardButton(f"{mark}{c['title'][:22]}", callback_data=f"pthc:{pid}:{c['id']}"))
        if len(row) == 2:
            kb.append(row)
            row = []
    if row:
        kb.append(row)
    kb.append([InlineKeyboardButton("🔙 إدارة المسارات", style="primary", callback_data="pthbackadm")])
    await swap(qry, elite_card(
        "إضافة دورة للمسار", p["title"],
        [elite_stat("الخطوة", "2 من 2 — الدورة", "◆"),
         elite_stat("دورات المسار حالياً", len(existing), "📚")],
        ["✦ اضغط الدورة لإضافتها في نهاية المسار (✅ تعني مضافة مسبقاً).",
         "✦ يمكنك إضافة أكثر من دورة تباعاً من نفس الشاشة."],
        "أكاديمية لمحة التعليمية • المسارات", icon="✨"),
        InlineKeyboardMarkup(kb))


async def pthc_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تنفيذ إضافة الدورة للمسار — ثم تحديث نفس الشاشة لإضافة غيرها."""
    qry = update.callback_query
    try:
        _, pid_raw, cid_raw = qry.data.split(":")
        pid, cid = int(pid_raw), int(cid_raw)
    except (ValueError, IndexError):
        await qry.answer()
        return
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    await qry.answer()
    p = q("SELECT * FROM paths WHERE id=?", (pid,), "one")
    c = course_by_id(cid)
    if not p or not c:
        await qry.answer("غير موجود", show_alert=True)
        return
    dup = q("SELECT 1 FROM path_courses WHERE path_id=? AND course_id=?", (pid, cid), "one")
    if dup:
        await qry.answer("الدورة موجودة في المسار مسبقاً", show_alert=True)
    else:
        pos = q("SELECT COALESCE(MAX(position),0)+1 AS p FROM path_courses WHERE path_id=?",
                (pid,), "one")["p"]
        q("INSERT INTO path_courses(path_id,course_id,position) VALUES(?,?,?)", (pid, cid, pos))
        alog(qry.from_user.id, "path_course_add", f"path:{pid}", f"course:{cid}")
        await qry.answer(f"✅ أُضيفت «{c['title'][:24]}» إلى المسار", show_alert=False)
    # تحديث نفس لوحة الاختيار لمواصلة الإضافة
    qry.data = f"pthpick:{pid}"
    await pthpick_cb(update, context)


async def pthbackadm_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    u = make_eff_update(qry)
    await admin_paths(u, context)


async def ps_path_add(update, context, payload):
    """(إرث V14.3) مسار الكتابة اليدوية — يبقى للتوافق ولا يعود مستخدماً في الواجهة."""
    if not _ps_payload_valid(payload):
        context.user_data.pop("ps:path_add", None)
        await update.message.reply_text("↩️ أُلغيت عملية قديمة معلّقة من جلسة سابقة — استخدم أزرار «✨ إضافة دورة لمسار».")
        return
    text = (update.message.text or "").strip()
    if payload["stage"] == 1:
        try:
            pid = int(text)
        except ValueError:
            await update.message.reply_text("أرسل رقم المسار بالأرقام:")
            return
        if not q("SELECT 1 FROM paths WHERE id=?", (pid,), "one"):
            await update.message.reply_text("المسار غير موجود. أُلغي الأمر.")
            context.user_data.pop("ps:path_add", None)
            return
        context.user_data["ps:path_add"] = {"stage": 2, "path": pid}
        await update.message.reply_text("أرسل رقم الدورة لإضافتها في نهاية المسار:")
        return
    context.user_data.pop("ps:path_add", None)
    try:
        cid = int(text)
    except ValueError:
        await update.message.reply_text("رقم غير صحيح. ألغيت الأمر.")
        return
    if not course_by_id(cid):
        await update.message.reply_text("لا توجد دورة بهذا الرقم.")
        return
    pos = q("SELECT COALESCE(MAX(position),0)+1 AS p FROM path_courses WHERE path_id=?",
            (payload["path"],), "one")["p"]
    try:
        q("INSERT INTO path_courses(path_id,course_id,position) VALUES(?,?,?)",
          (payload["path"], cid, pos))
        await update.message.reply_text("✅ أُضيفت الدورة للمسار.")
    except sqlite3.IntegrityError:
        await update.message.reply_text("الدورة موجودة في هذا المسار مسبقاً.")


async def pthx_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """حذف مسار — يتطلب تأكيداً صريحاً لحماية المسار من الضغط الخاطئ (V14.4.0)."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    pid = int(qry.data.split(":")[1])
    p = q("SELECT * FROM paths WHERE id=?", (pid,), "one")
    if not p:
        await qry.answer("المسار غير موجود", show_alert=True)
        return
    n = q("SELECT COUNT(*) AS c FROM path_courses WHERE path_id=?", (pid,), "one")["c"]
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🧨 نعم، احذف المسار نهائياً", style="danger", callback_data=f"pthx2:{pid}")],
        [InlineKeyboardButton("✖️ إلغاء", style="danger", callback_data="pthbackadm")]])
    await qry.message.reply_text(elite_card(
        "تأكيد حذف المسار", "عملية نهائية تُلغي ترتيب المراحل داخل المسار",
        [elite_stat("المسار", p["title"][:40], "🛤"),
         elite_stat("الدورات داخله", n, "📚")],
        ["✦ الدورات نفسها لن تُحذف — فقط انتماؤها لهذا المسار.",
         "✦ إن غيرت رأيك اضغط إلغاء."],
        "أكاديمية لمحة التعليمية • المسارات", icon="⚠️"),
        parse_mode=ParseMode.HTML, reply_markup=kb)


async def pthx2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    pid = int(qry.data.split(":")[1])
    q("DELETE FROM paths WHERE id=?", (pid,))
    q("DELETE FROM path_courses WHERE path_id=?", (pid,))
    alog(qry.from_user.id, "path_delete", f"path:{pid}")
    await qry.message.reply_text("🗑 حُذف المسار نهائياً — الدورات بقيت سليمة في الأكاديمية.")

# ------------------------- الدعم الفني (إدارة) -------------------------
async def admin_tickets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not (is_admin(update.effective_user.id) or can(update.effective_user.id, "tickets")):
        await update.message.reply_text("⛔ ليس لديك صلاحية.")
        return
    n_open = q("SELECT COUNT(*) AS c FROM tickets WHERE status='open'", fetch="one")["c"]
    n_closed = q("SELECT COUNT(*) AS c FROM tickets WHERE status='closed'", fetch="one")["c"]
    n_new = q("SELECT COUNT(*) AS c FROM tickets WHERE status='open' AND COALESCE(assignee_id,0)=0", fetch="one")["c"]
    lines = [f"🎫 الدعم الفني — مفتوحة: {n_open} | جديدة (بلا مسؤول): {n_new} | مغلقة: {n_closed}", ""]
    kb = [[InlineKeyboardButton(f"📬 الجديدة ({n_new})", style="primary", callback_data="tktf:new"),
           InlineKeyboardButton(f"📥 المفتوحة ({n_open})", style="primary", callback_data="tktf:open")],
          [InlineKeyboardButton(f"✅ المغلقة ({n_closed})", style="primary", callback_data="tktf:closed")]]
    await lux_screen(update, "\n".join(lines), kb=InlineKeyboardMarkup(kb))


async def tktf_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "tickets")):
        return
    mode = qry.data.split(":")[1]
    cond = "t.status='open' AND COALESCE(t.assignee_id,0)=0" if mode == "new" else \
           ("t.status='open'" if mode == "open" else "t.status='closed'")
    rows = q(f"""SELECT t.*, s.full_name FROM tickets t JOIN students s ON s.id=t.student_id
             WHERE {cond} ORDER BY t.updated_at DESC LIMIT 20""", fetch="all")
    label = {"new": "الجديدة", "open": "المفتوحة", "closed": "المغلقة"}.get(mode, mode)
    kb = []
    lines = [f"🎫 التذاكر {label} ({len(rows)}):", ""]
    for t in rows:
        resp = ""
        if t["first_reply_at"]:
            try:
                d = (parse_ts(t["first_reply_at"]) - parse_ts(t["created_at"])).total_seconds() / 60
                resp = f" | زمن أول رد: {fmt_amt(max(d, 0))} د"
            except Exception:
                pass
        asg = f" | المسؤول: {student_by_id(t['assignee_id'])['full_name'] if t['assignee_id'] else '—'}"
        lines.append(f"#{t['id']} — {t['subject']} — 👤 {t['full_name']} — {t['category'] or 'عام'}{asg}{resp}")
        kb.append([InlineKeyboardButton(f"📥 #{t['id']} {t['subject'][:24]}", style="primary",
                                        callback_data=f"tkta:{t['id']}")])
    await swap(qry, "\n".join(lines) if rows else "لا توجد تذاكر هنا ✅",
               InlineKeyboardMarkup(kb) if kb else None)


async def tkta_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "tickets")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    t = q("""SELECT t.*, s.full_name FROM tickets t JOIN students s ON s.id=t.student_id WHERE t.id=?""",
          (int(qry.data.split(":")[1]),), "one")
    if not t:
        return
    msgs = q("SELECT * FROM ticket_msgs WHERE ticket_id=? ORDER BY id", (t["id"],), "all")
    lines = [f"🎫 تذكرة #{t['id']} من {t['full_name']}: {t['subject']} ({t['category'] or 'عام'})", ""]
    for m in msgs[-8:]:
        who = "👤 الطالب" if m["sender_role"] == "student" else "🧑‍💻 الإدارة"
        lines.append(f"{who} ({m['created_at']}):\n{m['text']}\n")
    resp_line = ""
    if t["first_reply_at"]:
        try:
            d = (parse_ts(t["first_reply_at"]) - parse_ts(t["created_at"])).total_seconds() / 60
            resp_line = f"\n⏱ زمن أول رد: {fmt_amt(max(d, 0))} دقيقة"
        except Exception:
            pass
    asg = student_by_id(t["assignee_id"]) if t["assignee_id"] else None
    asg_line = f"\n🙋 المسؤول: {asg['full_name'] if asg else 'لم يُعيّن بعد'}"
    kb = [[InlineKeyboardButton("✍️ رد", style="primary", callback_data=f"tktr:{t['id']}"),
           InlineKeyboardButton("🙋 تعيين لنفسي", style="primary", callback_data=f"tktasg:{t['id']}")]]
    if t["status"] == "open":
        kb.append([InlineKeyboardButton("✅ إغلاق", style="success", callback_data=f"tktclose2:{t['id']}")])
    else:
        kb.append([InlineKeyboardButton("🔄 إعادة فتح", style="primary", callback_data=f"tktopen2:{t['id']}")])
    await swap(qry, "\n".join(lines) + asg_line + resp_line, InlineKeyboardMarkup(kb))


async def tktasg_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    tid = int(qry.data.split(":")[1])
    me = get_student(qry.from_user.id)
    q("UPDATE tickets SET assignee_id=? WHERE id=?", (me["id"] if me else 0, tid))
    await qry.message.reply_text(f"🙋 عُيّنت مسؤولاً عن التذكرة #{tid}.")


async def tktclose2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    tid = int(qry.data.split(":")[1])
    t = q("SELECT * FROM tickets WHERE id=?", (tid,), "one")
    q("UPDATE tickets SET status='closed', closed_at=?, updated_at=? WHERE id=?", (now(), now(), tid))
    alog(qry.from_user.id, "ticket_close", f"ticket:{tid}")
    await qry.message.reply_text(f"✅ أُغلقت التذكرة #{tid}.")
    if t:
        await notify(context.bot, t["telegram_id"], f"✅ أُغلقت تذكرتك #{tid}. يمكنك إعادة فتحها عند الحاجة.")


async def tktopen2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    tid = int(qry.data.split(":")[1])
    q("""UPDATE tickets SET status='open', closed_at='', reopen_count=reopen_count+1, updated_at=? WHERE id=?""",
      (now(), tid))
    alog(qry.from_user.id, "ticket_reopen", f"ticket:{tid}")
    await qry.message.reply_text(f"🔄 أُعيد فتح التذكرة #{tid}.")


async def tktr_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    context.user_data["ps:tkt_reply"] = {"tid": int(qry.data.split(":")[1]), "role": "admin"}
    await qry.message.reply_text("✍️ اكتب رد الإدارة في رسالة واحدة (أو «إلغاء»):")


async def tktclose_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إغلاق إداري مباشر (زر قديم متوافق)."""
    qry = update.callback_query
    await qry.answer()
    tid = int(qry.data.split(":")[1])
    t = q("SELECT * FROM tickets WHERE id=?", (tid,), "one")
    q("UPDATE tickets SET status='closed', closed_at=?, updated_at=? WHERE id=?", (now(), now(), tid))
    alog(qry.from_user.id, "ticket_close", f"ticket:{tid}")
    await qry.message.reply_text(f"✅ أُغلقت التذكرة #{tid}.")
    if t:
        await notify(context.bot, t["telegram_id"], f"✅ أُغلقت تذكرتك #{tid}. شكراً لتواصلك!")

# ------------------------- أدوات النظام -------------------------
async def admin_system(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    n_settings = q("SELECT COUNT(*) AS c FROM academy_settings", fetch="one")["c"]
    n_backups = len([f for f in os.listdir(BACKUP_DIR) if f.startswith("lamhah_")]) if os.path.isdir(BACKUP_DIR) else 0
    await update.message.reply_text(
        "🛠️ أدوات النظام\n\n"
        "• النسخ الاحتياطي: إنشاء + فحص سلامة + استعادة نسخة\n"
        "• سجل الأخطاء: آخر 40 سطراً | سجل الإشعارات: حالة الإرسال\n"
        "• إعدادات عامة: الاسم، الدعم، المكافآت، التوقيع، الترحيب\n"
        f"• إعدادات محفوظة: {n_settings} | نسخ محفوظة: {n_backups}",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("💾 نسخة احتياطية الآن", style="primary", callback_data="bkup"),
             InlineKeyboardButton("📦 النسخ المحفوظة", style="primary", callback_data="bklist")],
            [InlineKeyboardButton("🧾 سجل الأخطاء", style="primary", callback_data="errlog"),
             InlineKeyboardButton("🔔 سجل الإشعارات", style="primary", callback_data="ntlog")],
            [InlineKeyboardButton("⚙️ إعدادات عامة", style="primary", callback_data="setk")],
            [InlineKeyboardButton("ℹ️ معلومات النظام", style="primary", callback_data="sysinfo")],
            [InlineKeyboardButton("🧹 ضغط قاعدة البيانات", style="primary", callback_data="vac")],
        ]))


async def bkup_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """زر النسخ الاحتياطي القديم — يفتح الآن خزنة النسخ الاحتياطي الكاملة (V13.6)."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    await _backup_panel(qry, is_callback=True)


async def errlog_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    try:
        with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
            tail = f.readlines()[-40:]
        await qry.message.reply_text("🧾 آخر 40 سطراً من السجل:\n\n" + "".join(tail)[-3500:]
                                     or "السجل فارغ.")
    except Exception as exc:
        await qry.message.reply_text("⚠️ تعذر قراءة السجل الآن — أعد المحاولة.")


# =====================================================================
# 🛡️ النسخ الاحتياطي والاستعادة — خزنة سيادية داخل البوت (للإدارة العليا فقط)
# =====================================================================
BACKUP_UPLOAD_FLAG = "bk_wait_zip"


def _backup_list_rows():
    """قائمة النسخ المحفوظة (الأحدث أولاً) مع أحجامها."""
    rows = []
    if os.path.isdir(BACKUP_DIR):
        for name in sorted(os.listdir(BACKUP_DIR), reverse=True):
            p = os.path.join(BACKUP_DIR, name)
            if name.startswith("LAMHAH_FULL_BACKUP_") and name.endswith(".zip") and os.path.isfile(p):
                rows.append(("full", name, os.path.getsize(p)))
            elif name.startswith("lamhah_") and name.endswith(".json") and os.path.isfile(p):
                rows.append(("db", name, os.path.getsize(p)))
    return rows


def _backup_stats():
    rows = _backup_list_rows()
    full = [r for r in rows if r[0] == "full"]
    latest = full[0][1] if full else (rows[0][1] if rows else "—")
    return {"count": len(rows), "fulls": len(full), "latest": latest}


def _fmt_size(n):
    return f"{n / (1024 * 1024):.2f} MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)} KB"


async def _backup_panel(update_or_qry, is_callback=False):
    stats = _backup_stats()
    text = ui.backup_panel_html(stats)
    rows = [
        [InlineKeyboardButton("💾 نسخة كاملة جديدة (مشروع+قاعدة)", style="primary", callback_data="bkfull")],
        [InlineKeyboardButton("🗄 نسخة قاعدة البيانات فقط", style="primary", callback_data="bkdb")],
        [InlineKeyboardButton("📋 النسخ السابقة", style="primary", callback_data="bklist")],
        [InlineKeyboardButton("📤 استعادة من ملف مرفوع", style="primary", callback_data="bkupl")],
        [InlineKeyboardButton("🔄 تحديث اللوحة", style="primary", callback_data="bksys")],
    ]
    kb = InlineKeyboardMarkup(rows)
    if is_callback:
        await swap(update_or_qry, text, kb, parse_mode=ParseMode.HTML)
    else:
        await update_or_qry.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


async def backup_panel_view(update, context):
    """نقطة الدخول من أزرار الرد — الإدارة العليا فقط (الحماية في الداشبورد + هنا)."""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ هذه الخزنة للمدير الأساسي فقط.")
        return
    alog(update.effective_user.id, "backup_panel", "", "فتح خزنة النسخ الاحتياطي")
    await _backup_panel(update, is_callback=False)


async def bksys_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للمدير الأساسي فقط", show_alert=True)
        return
    await _backup_panel(qry, is_callback=True)


async def bkfull_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إنشاء نسخة ZIP كاملة وإرسالها للإدارة مباشرة."""
    qry = update.callback_query
    await qry.answer("⚙️ جارٍ بناء النسخة الكاملة… قد يستغرق دقيقة", show_alert=False)
    if not is_admin(qry.from_user.id):
        return
    try:
        await qry.message.reply_text("⏳ يُبنى الأرشيف الآن: ملفات المشروع + لقطة القاعدة + الوسائط + التحقق…")
        zip_path, report = await asyncio.to_thread(
            lbackup.build_full_backup, APP_ROOT, BACKUP_DIR, CERT_DIR, VERSION, ADMIN_ID)
    except Exception as exc:
        log.exception("فشل بناء النسخة الكاملة")
        await qry.message.reply_text(ui.alert_card_html(
            "danger", "فشل إنشاء النسخة الاحتياطية",
            [f"السبب: {ui.esc(exc)}"],
            ["لم يُنشأ أرشيف ناقص — حاول مجدداً أو تحقق من مساحة التخزين."]), parse_mode=ParseMode.HTML)
        return
    alog(ADMIN_ID, "backup_full", report["name"],
         f"حجم: {report['size']}؛ ملفات: {report.get('files', 0)}؛ تحقق: {report['verified']}")
    await qry.message.reply_text(ui.backup_report_html(report), parse_mode=ParseMode.HTML)
    # إرسال الملف مباشرة (أو أجزاؤه إن تجاوز حد تيليجرام)
    try:
        parts = await asyncio.to_thread(lbackup.split_for_telegram, zip_path, BACKUP_DIR)
        if len(parts) > 1:
            await qry.message.reply_text(
                f"📦 النسخة أكبر من حد تيليجرام — أُرسلت في {len(parts)} أجزاء ثنائية "
                "مع ملف دليل إعادة التجميع.")
            for part in parts:
                await context.bot.send_document(qry.from_user.id, open(part, "rb"))
        else:
            with open(zip_path, "rb") as fh:
                await context.bot.send_document(
                    qry.from_user.id, fh,
                    filename=os.path.basename(zip_path),
                    caption="🛡 نسخة احتياطية كاملة — احتفظ بها خارج الاستضافة.")
    except Exception as exc:
        log.warning("تعذر إرسال ملف النسخة: %s", exc)
        await qry.message.reply_text(
            f"💾 النسخة محفوظة على السيرفر: {os.path.basename(zip_path)} (تعذر الإرسال: {exc})")


async def bkdb_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    path = await asyncio.to_thread(backup_db, "manual")
    if not path:
        await qry.message.reply_text("❌ تعذر إنشاء نسخة القاعدة.")
        return
    ok, msg = backup_integrity(path)
    alog(ADMIN_ID, "backup_db", os.path.basename(path), msg)
    with open(path, "rb") as fh:
        await context.bot.send_document(qry.from_user.id, fh,
                                        filename=os.path.basename(path),
                                        caption=f"🗄 نسخة قاعدة البيانات — {msg}")


async def bklist2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    rows = _backup_list_rows()
    if not rows:
        await qry.message.reply_text("لا توجد نسخ محفوظة بعد. أنشئ نسختك الأولى من اللوحة.")
        return
    kb = []
    lines = []
    for kind, name, size in rows[:12]:
        icon = "📦" if kind == "full" else "🗄"
        lines.append(f"{icon} <code>{ui.esc(name)}</code> · {_fmt_size(size)}")
        kb.append([InlineKeyboardButton(f"⬇️ تنزيل {name[-22:]}", style="primary", callback_data=f"bkdl:{name}"),
                   InlineKeyboardButton("🔎", style="primary", callback_data=f"bkinfo:{name}"),
                   InlineKeyboardButton("🧪", style="primary", callback_data=f"bkchk:{name}")])
    kb.append([InlineKeyboardButton("🔙 لوحة الخزنة", style="primary", callback_data="bksys")])
    await swap(qry, ui.admin_card_html(
        "النسخ المحفوظة", f"{len(rows)} نسخة — الأحدث أولاً",
        lines,
        [("🧭 الأزرار", ["⬇️ تنزيل النسخة • 🔎 معلوماتها التفصيلية • 🧪 فحص سلامتها كاملاً",
                        "🧪 يفحص ZIP + SHA256 + لقطة القاعدة قبل أي استخدام."])]),
        InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)


async def bkdl_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    name = os.path.basename((qry.data or "").split(":", 1)[1])
    path = os.path.join(BACKUP_DIR, name)
    if not os.path.isfile(path):
        await qry.answer("الملف غير موجود", show_alert=True)
        return
    alog(ADMIN_ID, "backup_download", name, "")
    await context.bot.send_document(qry.from_user.id, open(path, "rb"), filename=name,
                                    caption=f"⬇️ {name} ({_fmt_size(os.path.getsize(path))})")


async def bkinfo_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    name = os.path.basename((qry.data or "").split(":", 1)[1])
    path = os.path.join(BACKUP_DIR, name)
    if not os.path.isfile(path):
        await qry.answer("الملف غير موجود", show_alert=True)
        return
    if name.endswith(".zip"):
        await swap(qry, bkinfo_summary_html(path), InlineKeyboardMarkup(
            [[InlineKeyboardButton("🧪 فحص سلامة كامل", style="primary", callback_data=f"bkchk:{name}")],
             [InlineKeyboardButton("🔙 القائمة", style="primary", callback_data="bklist")]]), parse_mode=ParseMode.HTML)
    else:
        ok, msg = backup_integrity(path)
        await swap(qry, ui.admin_card_html("معلومات نسخة القاعدة", name,
                    [f"الحجم: {_fmt_size(os.path.getsize(path))}", f"الفحص: {ui.esc(msg)}"]),
                    InlineKeyboardMarkup([[InlineKeyboardButton("🔙 القائمة", style="primary", callback_data="bklist")]]),
                    parse_mode=ParseMode.HTML)


def bkinfo_summary_html(zip_path):
    """ملخص معلومات النسخة بصيغة HTML فاخرة."""
    ok, info = lbackup.verify_backup_zip(zip_path)
    man = info.get("manifest") or {}
    state = "✅ سليمة وجاهزة" if ok else "❌ فاشلة"
    return ui.admin_card_html(
        "بطاقة النسخة الاحتياطية", os.path.basename(zip_path),
        [f"⚖ الحجم: {info.get('size', 0) / (1024 * 1024):.2f} MB",
         f"🕰 الإنشاء: {ui.esc(man.get('created_at', '—'))}",
         f"🏷 إصدار النسخة: {ui.esc(man.get('version', '—'))}",
         f"🗄 القاعدة: <b>{info.get('db_tables', 0)}</b> جدول · <b>{info.get('db_rows', 0)}</b> صف",
         f"🗂 ملفات المشروع: {man.get('files', 0)} · 🖼 شهادات: {man.get('media_pdfs', 0)}",
         f"🔐 الفحص الشامل: <b>{state}</b>"],
        [("⚠️ الأخطاء", ["• " + ui.esc(e) for e in info.get("errors", [])]) ] if not ok else None,
        "لا استعادة قبل فحص سليم")


async def bkchk_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """فحص سلامة كامل للنسخة (ZIP + SHA256 + لقطة القاعدة)."""
    qry = update.callback_query
    await qry.answer("🧪 يفحص الآن…", show_alert=False)
    if not is_admin(qry.from_user.id):
        return
    name = os.path.basename((qry.data or "").split(":", 1)[1])
    path = os.path.join(BACKUP_DIR, name)
    if not os.path.isfile(path):
        await qry.answer("الملف غير موجود", show_alert=True)
        return
    ok, info = await asyncio.to_thread(lbackup.verify_backup_zip, path)
    man = info.get("manifest") or {}
    alog(ADMIN_ID, "backup_check", name, "سليمة" if ok else "فاشلة")
    await swap(qry, ui.backup_report_html({
        "name": name, "size": f"{info.get('size', 0) / (1024 * 1024):.2f} MB",
        "created": man.get("created_at", "—"), "verified": ok,
        "db_status": f"{info.get('db_tables', 0)} جدول · {info.get('db_rows', 0)} صف",
        "files": man.get("files", 0), "media": f"{man.get('media_pdfs', 0)} PDF",
        "notes": info.get("errors", []) or ["كل الفحوص ناجحة: ZIP سليم، بصمات SHA256 مطابقة، لقطة القاعدة كاملة."],
    }), parse_mode=ParseMode.HTML)


# ------------------------- الاستعادة -------------------------
async def bkupl_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للمدير الأساسي فقط", show_alert=True)
        return
    context.user_data[BACKUP_UPLOAD_FLAG] = True
    await qry.message.reply_text(
        "📤 أرسل الآن ملف النسخة الاحتياطية ZIP (أو لقطة قاعدة JSON).\n"
        "سأفحصها شاملاً قبل أي استعادة — ولن يلمس أي شيء حتى تأكيدك المزدوج.\n"
        "اكتب «إلغاء» لإلغاء وضع الاستقبال.")


async def bkupl_cancel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    context.user_data.pop(BACKUP_UPLOAD_FLAG, None)
    try:
        await qry.message.edit_text("أُلغي وضع استقبال ملف الاستعادة.")
    except Exception:
        pass




async def _handle_backup_upload(update, context) -> bool:
    """اعتراض ملف ZIP/JSON المرفوع من الإدارة أثناء وضع الاستقبال. يرجع True إذا عولج."""
    msg = update.message
    ud = context.user_data
    uid = update.effective_user.id
    if not ud.get(BACKUP_UPLOAD_FLAG):
        return False
    if not is_admin(uid):
        ud.pop(BACKUP_UPLOAD_FLAG, None)
        return False
    if not msg.document:
        if (msg.text or "").strip() in CANCEL_WORDS:
            ud.pop(BACKUP_UPLOAD_FLAG, None)
            await msg.reply_text("أُلغي وضع استقبال ملف الاستعادة.")
            return True
        await msg.reply_text("أرسل ملفاً واحداً بصيغة ZIP (نسخة كاملة) أو JSON (لقطة قاعدة).")
        return True
    doc = msg.document
    fname = doc.file_name or ""
    size = doc.file_size or 0
    if size > lbackup.MAX_UPLOAD_BYTES:
        await msg.reply_text(f"❌ الملف أكبر من الحد الآمن ({size / (1024 * 1024):.0f} MB).")
        return True
    dest_dir = os.path.join(tempfile.gettempdir(),
                            f"lamhah_restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, os.path.basename(fname) or "upload.zip")
    try:
        tg_file = await doc.get_file()
        await tg_file.download_to_drive(dest)
    except Exception as exc:
        await msg.reply_text("⚠️ تعذر تنزيل الملف الآن — أعد المحاولة بعد لحظات.")
        return True
    ud.pop(BACKUP_UPLOAD_FLAG, None)
    ud["bk_restore_path"] = dest
    alog(uid, "restore_upload", os.path.basename(dest), f"{size} بايت")
    await _restore_wizard(msg, context, dest)
    return True


async def _restore_wizard(target_msg, context, path):
    """خطوة 1: فحص النسخة وعرض ملخصها مع خيارات الاستعادة (بلا أي تنفيذ)."""
    if path.endswith(".json"):
        ok, info = await asyncio.to_thread(backup_integrity, path)
        text = ui.admin_card_html("لقطة قاعدة بيانات", os.path.basename(path),
                                  [f"الحجم: {_fmt_size(os.path.getsize(path))}",
                                   f"الفحص: {'✅ سليمة' if ok else '❌ ' + ui.esc(info)}"],
                                  ["الاستعادة تستبدل محتوى كل جداول القاعدة الحالية داخل معاملة واحدة.",
                                   "تُنشأ نسخة أمان تلقائياً قبل التنفيذ."])
        kb = [[InlineKeyboardButton("🚨 متابعة استعادة القاعدة", style="danger", callback_data="bkrstjson:1")],
              [InlineKeyboardButton("✖️ إلغاء", style="danger", callback_data="bkrst:cancel")]] if ok else None
        await target_msg.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)
        return
    ok, info = await asyncio.to_thread(lbackup.verify_backup_zip, path)
    man = info.get("manifest") or {}
    ver = man.get("version", "—")
    same_ver = (ver == VERSION)
    token = f"{abs(hash(path + str(int(datetime.now().timestamp() // 3600)))) % 99999:05d}"
    context.user_data["bk_restore_token"] = token
    context.user_data["bk_restore_versions_ok"] = same_ver
    warn = []
    if not ok:
        warn.extend("• " + ui.esc(e) for e in info.get("errors", []))
    elif not same_ver:
        warn.append(f"• إصدار النسخة ({ui.esc(ver)}) يختلف عن إصدار النظام الحالي ({VERSION}).")
        warn.append("• سيُسمح افتراضياً باستعادة البيانات والوسائط فقط؛ كود المشروع لن يُستبدل إلا بخيار صريح.")
    lines = [f"🏷 إصدار النسخة: {ui.esc(ver)} (الحالي: {VERSION})",
             f"🗄 القاعدة: <b>{info.get('db_tables', 0)}</b> جدول · <b>{info.get('db_rows', 0)}</b> صف",
             f"🗂 ملفات المشروع داخل النسخة: {man.get('files', 0)}",
             f"🔐 الفحص الشامل: {'✅ سليم' if ok else '❌ فاشل'}"]
    text = ui.admin_card_html("فحص النسخة قبل الاستعادة", os.path.basename(path), lines,
                              [("⚠️ تنبيهات", warn)] if warn else
                              [("📌 ماذا سيحدث عند الاستعادة الكاملة؟",
                                ["1) نسخة أمان كاملة من الوضع الحالي تُنشأ أولاً.",
                                 "2) بيانات القاعدة تُستبدل ذرّياً (كل الجداول) — بعد تأكيدك.",
                                 "3) ملفات المشروع تُدمج دون حذف، مع نسخة rollback وفحص بناء.",
                                 "4) مطلوب إعادة تشغيل البوت بعد اكتمالها."])],
                              "التأكيد المزدوج مطلوب — لا تنفيذ بدون زر التأكيد")
    base = os.path.basename(path)
    if not ok:
        kb = [[InlineKeyboardButton("✖️ إلغاء", style="danger", callback_data="bkrst:cancel")]]
    else:
        kb = [
            [InlineKeyboardButton("🧪 استعادة تجريبية (مخطط معزول — آمنة تماماً)", style="primary", callback_data=f"bkrtest:{base}")],
            [InlineKeyboardButton("🗄 استعادة البيانات فقط (قاعدة+وسائط)", style="danger", callback_data=f"bkrdo:{base}:data:{token}")],
            [InlineKeyboardButton("🚨 استعادة كاملة (بيانات+ملفات المشروع)", style="danger", callback_data=f"bkrdo:{base}:full:{token}")],
            [InlineKeyboardButton("✖️ إلغاء", style="danger", callback_data="bkrst:cancel")],
        ]
    await target_msg.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


async def bkrst_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """بدء معالج الاستعادة من نسخة محفوظة على السيرفر (bkrst:<name> / bkrst:cancel)."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    arg = (qry.data or "").split(":", 1)[1] if ":" in (qry.data or "") else ""
    if arg == "cancel":
        context.user_data.pop("bk_restore_path", None)
        context.user_data.pop("bk_restore_token", None)
        await qry.message.edit_text("أُلغيت الاستعادة — لم يُغيَّر أي شيء.")
        return
    path = os.path.join(BACKUP_DIR, os.path.basename(arg))
    if not os.path.isfile(path):
        await qry.answer("الملف غير موجود", show_alert=True)
        return
    context.user_data["bk_restore_path"] = path
    await _restore_wizard(qry.message, context, path)


async def bkrtest_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """استعادة تجريبية إلى مخطط PostgreSQL معزول — تثبت صحة اللقطة دون المساس بالحية."""
    qry = update.callback_query
    await qry.answer("🧪 تجري الآن الاستعادة التجريبية…", show_alert=False)
    if not is_admin(qry.from_user.id):
        return
    base = os.path.basename((qry.data or "").split(":", 1)[1])
    path = context.user_data.get("bk_restore_path") or os.path.join(BACKUP_DIR, base)
    if not os.path.isfile(path):
        await qry.answer("الملف غير موجود", show_alert=True)
        return
    try:
        extract_dir = tempfile.mkdtemp(prefix="lamhah_restore_")
        await asyncio.to_thread(lbackup.safe_extract, path, extract_dir)
        db_json = os.path.join(extract_dir, "database", "lamhah_db.json")
        schema = f"lamhah_restore_test_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        done, res = await asyncio.to_thread(lbackup.restore_db_from_json, db_json, schema, True)
        if not done:
            await qry.message.reply_text(ui.alert_card_html("danger", "فشلت الاستعادة التجريبية",
                                        [ui.esc(str(res))]), parse_mode=ParseMode.HTML)
            return
        import psycopg
        counts = {}
        with psycopg.connect(os.getenv("DATABASE_URL"), sslmode=_PG_SSLMODE) as con:
            with con.cursor() as cur:
                for t in ("students", "courses", "lessons", "enrollments", "certificates"):
                    cur.execute(f'SELECT count(*) FROM "{schema}"."{t}"')
                    counts[t] = cur.fetchone()[0]
        await asyncio.to_thread(lbackup.drop_test_schema, schema)
        await qry.message.reply_text(ui.restore_report_html({
            "title": "استعادة تجريبية على مخطط معزول — نجحت بالكامل",
            "verify": "✅ الفحص الشامل سليم",
            "dryrun": f"✅ أعيدت {res['tables']} جدولاً و {res['rows']} صفاً في مخطط {schema} ثم حُذف المخطط",
            "safety": "— (تجريبية، لا نسخة أمان مطلوبة)",
            "db": "لم تُمس القاعدة الحية إطلاقاً",
            "files": "لم تُمس ملفات السيرفر",
            "post": f"عينات: طلاب={counts.get('students')} · دورات={counts.get('courses')} · دروس={counts.get('lessons')} · تسجيلات={counts.get('enrollments')} · شهادات={counts.get('certificates')}",
            "notes": ["هذا الدليل يثبت أن اللقطة قابلة للاستعادة فعلياً قبل أي استعادة حية."],
        }), parse_mode=ParseMode.HTML)
        alog(ADMIN_ID, "restore_dryrun", base, f"مخطط {schema} نجح")
    except Exception as exc:
        log.exception("فشلت الاستعادة التجريبية")
        await qry.message.reply_text(ui.alert_card_html(
            "danger", "فشلت الاستعادة التجريبية", [f"السبب: {ui.esc(exc)}"],
            ["القاعدة الحية لم تُمس بشيء."]), parse_mode=ParseMode.HTML)


async def bkrstjson_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """استعادة لقطة JSON (قاعدة فقط) — نسخة أمان أولاً ثم تنفيذ ذرّي."""
    qry = update.callback_query
    await qry.answer("🗄 تجري الاستعادة…", show_alert=False)
    if not is_admin(qry.from_user.id):
        return
    path = context.user_data.get("bk_restore_path")
    if not path or not os.path.isfile(path):
        await qry.message.reply_text("انتهت جلسة الاستعادة — أعد إرسال الملف.")
        return
    safety = await asyncio.to_thread(backup_db, "before_restore")
    if not safety:
        await qry.message.reply_text("❌ تعذر إنشاء نسخة الأمان — أُلغيت الاستعادة دون تغيير.")
        return
    done, rmsg = await asyncio.to_thread(_pg_restore_json, path)
    if done:
        alog(ADMIN_ID, "restore_db_json", os.path.basename(path), f"أمان: {os.path.basename(safety)}")
    await qry.message.reply_text(ui.restore_report_html({
        "title": "استعادة لقطة قاعدة البيانات",
        "verify": "✅",
        "dryrun": "—",
        "safety": os.path.basename(safety),
        "db": "✅ نجحت ذرّياً" if done else f"❌ {ui.esc(rmsg)} — تراجع كامل",
        "files": "لم تُمس",
        "post": "تحقق سريع: الإدارة موجودة وسليمة" if done else "—",
        "notes": [] if done else ["القاعدة عادت لحالتها السابقة تلقائياً عند الفشل."],
    }), parse_mode=ParseMode.HTML)


async def bkrdo_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """الاستعادة الحقيقية: تأكيد مزدوج (توكن) → نسخة أمان → قاعدة + ملفات → تحقق → تقرير."""
    qry = update.callback_query
    await qry.answer("🚨 تجري الاستعادة الكاملة…", show_alert=False)
    if not is_admin(qry.from_user.id):
        return
    parts = (qry.data or "").split(":")  # bkrdo:<name>:<full|data>:<token>
    if len(parts) != 4:
        await qry.answer("طلب غير صالح", show_alert=True)
        return
    _, name, mode, token = parts
    expected = context.user_data.get("bk_restore_token")
    if not expected or token != expected:
        await qry.message.reply_text("⛔ انتهت جلسة التأكيد أو التوكن غير مطابق — ابدأ من جديد (حماية من الضغط الخاطئ).")
        return
    path = context.user_data.get("bk_restore_path") or os.path.join(BACKUP_DIR, os.path.basename(name))
    if not os.path.isfile(path):
        await qry.message.reply_text("الملف غير موجود — أعد البدء.")
        return
    status = await qry.message.reply_text("🛟 1/5: إنشاء نسخة أمان كاملة من الوضع الحالي…")
    try:
        safety_zip, safety_report = await asyncio.to_thread(
            lbackup.build_full_backup, APP_ROOT, BACKUP_DIR, CERT_DIR, VERSION, ADMIN_ID)
        if not safety_report.get("verified"):
            await status.edit_text("❌ نسخة الأمان فشلت في التحقق — أُلغيت الاستعادة بالكامل. لا شيء تغيّر.")
            return
        alog(ADMIN_ID, "restore_safety", os.path.basename(safety_zip), "قبل الاستعادة")
        await status.edit_text("🔍 2/5: إعادة فحص شامل للنسخة المراد استعادتها…")
        ok, info = await asyncio.to_thread(lbackup.verify_backup_zip, path)
        if not ok:
            await status.edit_text("❌ فشل الفحص النهائي للنسخة — أُلغيت الاستعادة. لا شيء تغيّر.\n" +
                                   "\n".join(info.get("errors", [])))
            return
        await status.edit_text("🗄 3/5: استعادة قاعدة البيانات داخل معاملة واحدة ذرّية…")
        extract_dir = tempfile.mkdtemp(prefix="lamhah_restore_")
        await asyncio.to_thread(lbackup.safe_extract, path, extract_dir)
        db_json = os.path.join(extract_dir, "database", "lamhah_db.json")
        _set_restore(True)
        try:
            db_done, db_res = await asyncio.to_thread(lbackup.restore_db_from_json, db_json, "public")
        finally:
            _set_restore(False)
        if not db_done:
            await status.edit_text(f"❌ فشلت استعادة القاعدة وتراجعت كاملة تلقائياً: {db_res}\n"
                                   f"نسخة الأمان: {os.path.basename(safety_zip)}")
            return
        await status.edit_text("🗂 4/5: استعادة ملفات المشروع والوسائط (دمج آمن + rollback)…")
        include_code = (mode == "full") and context.user_data.get("bk_restore_versions_ok", False)
        fres = await asyncio.to_thread(lbackup.restore_project_files,
                                       extract_dir, APP_ROOT, CERT_DIR, include_code)
        await status.edit_text("✅ 5/5: التحقق النهائي من سلامة البيانات…")
        app._validate_persistent_runtime_storage()
        adm = get_student(ADMIN_ID)
        post_ok = bool(adm and (adm["role"] or "") == "admin")
        fres_note = []
        if fres.get("replaced"):
            fres_note.append(f"استُبدل {fres['replaced']} ملفاً (rollback محفوظ في {fres['rollback_dir']})")
        if fres.get("broken"):
            fres_note.append("ملفات ببناء خاطئ عادت للنسخة السابقة تلقائياً: " + ", ".join(fres["broken"]))
        if mode == "full" and not context.user_data.get("bk_restore_versions_ok", False):
            fres_note.append("اختلاف الإصدار: كود المشروع لم يُستبدل (بيانات ووسائط فقط).")
        alog(ADMIN_ID, "restore_full", os.path.basename(path),
             f"وضع:{mode}؛ قاعدة:نجحت؛ ملفات:{fres['copied']}؛ إدارة:{'سليمة' if post_ok else '⚠️'}")
        await status.edit_text(ui.restore_report_html({
            "title": "استعادة كاملة — مكتملة",
            "verify": "✅ سليم",
            "dryrun": "—",
            "safety": os.path.basename(safety_zip),
            "db": f"✅ أعيدت {db_res['tables'] if isinstance(db_res, dict) else '?'} جدولاً ذرّياً",
            "files": f"نُسخ {fres['copied']} · استُبدل {fres['replaced']} · تجاهل {fres['skipped']}",
            "post": "✅ المخطط والإدارة سليمان بعد الاستعادة" if post_ok else "⚠️ راجع حالة الإدارة يدوياً",
            "notes": fres_note + ["🔄 أعد تشغيل البوت من Infrlo لتفعيل أي ملفات محدثة."],
        }), parse_mode=ParseMode.HTML)
    except Exception as exc:
        log.exception("فشلت الاستعادة الكاملة")
        await status.edit_text(ui.alert_card_html(
            "danger", "توقفت الاستعادة بسبب خطأ",
            [f"المرحلة فشلت فيها: {ui.esc(exc)}"],
            ["القاعدة ذرّية: أي فشل فيها يعني تراجعاً كاملاً تلقائياً.",
             "استخدم نسخة الأمان المذكورة في الرسائل السابقة عند الحاجة."]), parse_mode=ParseMode.HTML)


async def setk_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    kb = [[InlineKeyboardButton("🏷 اسم الأكاديمية", style="primary", callback_data="setkx:bot_name"),
           InlineKeyboardButton("☎️ معرف الدعم", style="primary", callback_data="setkx:support_handle")],
          [InlineKeyboardButton(f"٪ المكافأة ({get_setting('reward_percent', '10')}%)", style="primary",
                                callback_data="setkx:reward_percent")],
          [InlineKeyboardButton(f"⏳ التأمين ({get_setting('reward_hold_days', '3')} يوم)", style="primary",
                                callback_data="setkx:reward_hold_days")],
          [InlineKeyboardButton(f"💸 أدنى سحب ({get_setting('min_withdraw', '10')})", style="primary",
                                callback_data="setkx:min_withdraw")],
          [InlineKeyboardButton(f"👨‍🏫 نسبة المدرب الافتراضية ({get_setting('instructor_share', '50')}%)", style="primary",
                                callback_data="setkx:instructor_share")],
          [InlineKeyboardButton("✍️ توقيع الشهادات", style="primary", callback_data="setkx:cert_sign"),
           InlineKeyboardButton("🏛 جهة الشهادات", style="primary", callback_data="setkx:cert_org")],
          [InlineKeyboardButton("👋 رسالة الترحيب", style="primary", callback_data="setkx:welcome_text")],
          [InlineKeyboardButton(f"🏆 حد شهادات الحضور ({get_setting('attendance_cert_min', '70')}%)", style="primary",
                                callback_data="setkx:attendance_cert_min")],
          [InlineKeyboardButton("🔙", style="primary", callback_data="noop")]]
    await swap(qry, "⚙️ الإعدادات العامة — اختر قيمة لتعديلها:\n"
                    "(رسالة الترحيب تقبل المتغيرات {name} و{academy})", InlineKeyboardMarkup(kb))


async def setkx_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    key = qry.data.split(":")[1]
    context.user_data["ps:set_key"] = key
    labels = {"bot_name": "اسم الأكاديمية", "support_handle": "معرف الدعم (@أو رقم)",
              "reward_percent": "نسبة المكافأة %", "reward_hold_days": "أيام التأمين",
              "min_withdraw": "أدنى مبلغ سحب", "instructor_share": "نسبة مستحقات المدرب %",
              "cert_sign": "توقيع الشهادات (نص)", "cert_org": "جهة/شعار نصي على الشهادة",
              "welcome_text": "رسالة الترحيب ({name}/{academy})", "attendance_cert_min": "حد نسبة الحضور %"}
    await qry.message.reply_text(f"⚙️ أرسل القيمة الجديدة لـ «{labels.get(key, key)}»:")


async def ps_set_key(update, context, key):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:set_key", None)
    if key in ("reward_percent", "instructor_share"):
        try:
            v = float(text.replace(",", "."))
            if not (0 <= v <= 90):
                raise ValueError
        except ValueError:
            await update.message.reply_text("قيمة غير صحيحة (0-90).")
            return
        set_setting(key, v)
    elif key == "attendance_cert_min":
        try:
            v = float(text.replace(",", "."))
            if not (0 <= v <= 100):
                raise ValueError
        except ValueError:
            await update.message.reply_text("نسبة غير صحيحة (0-100).")
            return
        set_setting(key, v)
    elif key in ("reward_hold_days", "min_withdraw"):
        try:
            v = float(text.replace(",", "."))
            if v < 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("قيمة غير صحيحة.")
            return
        set_setting(key, v)
    else:
        limit = 600 if key == "welcome_text" else 200
        if len(text) < 2:
            await update.message.reply_text("قيمة قصيرة جداً.")
            return
        set_setting(key, text[:limit])
    await update.message.reply_text("✅ حُفظت الإعدادات.")


async def sysinfo_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    import telegram as tg
    size = os.path.getsize(DB) if os.path.exists(DB) else 0
    bu = bot_username(context)
    await qry.message.reply_text(
        "ℹ️ أكاديمية لمحة التعليمية — النسخة الاحترافية\n\n"
        f"🏷 إصدار الأكاديمية: V{VERSION}\n"
        f"🤖 python-telegram-bot: {getattr(tg, '__version__', '؟')}\n"
        f"🗄 قاعدة البيانات: {DB} ({fmt_amt(size / 1024)} KB)\n"
        f"🔗 معرف البوت: @{bu or 'غير معروف'}\n"
        f"👑 المدير: {ADMIN_ID}\n"
        f"🤖 المساعد الذكي: {'مفعّل عبر API خارجي' if (AI_BASE and AI_KEY) else 'وضع البحث المحلي'}\n"
        f"💾 النسخ الاحتياطية: {BACKUP_DIR} (آخر 14 نسخة)\n"
        f"🌐 صفحة التحقق: {'تعمل على المنفذ ' + str(WEB_PORT) if WEB_PORT else 'معطلة (LAMHAH_WEB_PORT)'}\n"
        f"⏱ حد الاستخدام: {RATE_LIMIT} تحديث/30 ثانية")


async def vac_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer("جارٍ الضغط…")
    if not is_admin(qry.from_user.id):
        return
    try:
        con = sqlite3.connect(DB)
        con.execute("VACUUM")
        con.close()
        await qry.message.reply_text("🧹 تم ضغط قاعدة البيانات بنجاح.")
    except Exception as exc:
        await qry.message.reply_text("⚠️ تعذر الضغط الآن — أعد المحاولة بعد لحظات.")

# ------------------------- قائمة الاختبارات (إدارة) -------------------------
async def admin_exams(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    rows = q("""SELECT e.*, c.title AS ctitle FROM exams e LEFT JOIN courses c ON c.id=e.course_id
             ORDER BY e.id DESC LIMIT 25""", fetch="all")
    n_pending = q("SELECT COUNT(*) AS c FROM exam_retake_requests WHERE status='pending'", fetch="one")["c"]
    fee = exam_retake_fee_amt()
    kb = []
    if rows:
        kb.extend([[InlineKeyboardButton(f"📝 #{r['id']} {r['title'][:26]}", callback_data=f"exv:{r['id']}")]
                   for r in rows])
    else:
        kb.append([InlineKeyboardButton("✨ لا توجد اختبارات بعد — استخدم «✨ إنشاء اختبار»", style="primary", callback_data="noop")])
    kb.append([InlineKeyboardButton(f"📨 طلبات إعادة الاختبارات ({n_pending})", style="primary", callback_data="exrlist")])
    kb.append([InlineKeyboardButton(
        f"🤝 شروط الإعادة بالدعوات: {'مفعّلة — ' + str(retake_referral_target()) + ' دعوة' if retake_referral_enabled() else 'معطّلة'}", style="primary",
        callback_data="exrref")])
    kb.append([InlineKeyboardButton(
        f"💎 رسوم إعادة الاختبار: {'معطّلة' if fee <= 0 else fmt_amt(fee) + ' ' + pricing_currency()}", style="primary",
        callback_data="exrfee")])
    await lux_screen(
        update,
        elite_card("مركز الاختبارات الملكي", "إدارة الاختبارات وطلبات الإعادة ورسومها",
                   [elite_stat("الاختبارات", len(rows), "📝"),
                    elite_stat("طلبات الإعادة المعلقة", n_pending, "📨"),
                    elite_stat("رسوم الإعادة", "معطّلة" if fee <= 0 else f"{fmt_amt(fee)} {pricing_currency()}", "💎")],
                   ["✦ لا يستطيع الطالب إعادة الاختبار إلا بعد موافقتك، أو دفع الرسوم، أو إكمال مهمة الدعوات التي تضبطها.",
                    "✦ الإجابة الصحيحة لا تُظهر للطالب عند الخطأ أبداً — سياسة الأكاديمية.",
                    "✦ من بطاقة كل اختبار: المحاولات، العشوائية، مراجعة إجابات الطالب، الأسئلة."],
                   "أكاديمية لمحة التعليمية • مركز الاختبارات", icon="🧠"),
        kb=InlineKeyboardMarkup(kb))


async def exrlist_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """مركز مراجعة طلبات إعادة الاختبارات — موافقة/رفض بضغطة واحدة."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    rows = q("""SELECT r.*, s.full_name AS sname, e.title AS etitle
             FROM exam_retake_requests r
             JOIN students s ON s.id=r.student_id
             JOIN exams e ON e.id=r.exam_id
             ORDER BY CASE WHEN r.status='pending' THEN 0 ELSE 1 END, r.id DESC
             LIMIT 20""", fetch="all")
    n_pending = q("SELECT COUNT(*) AS c FROM exam_retake_requests WHERE status='pending'", fetch="one")["c"]
    kb = []
    lines = []
    for r in rows:
        mark = {"pending": "⏳ بانتظار القرار", "approved": "✅ موافق عليه",
                "rejected": "❌ مرفوض", "paid": "💎 مدفوع",
                "referral": "🤝 مهمة دعوات"}.get(r["status"], r["status"])
        used_note = " — استُهلك الاعتماد" if (r["status"] in ("approved", "paid") and r["used"]) else ""
        lines.append(f"{mark}{used_note} · #{r['id']} · {r['sname'][:18]} · {r['etitle'][:24]} · {r['created_at']}")
        if r["status"] == "pending":
            kb.append([InlineKeyboardButton(f"✅ موافقة #{r['id']}", style="success", callback_data=f"exrr:{r['id']}:ok"),
                       InlineKeyboardButton(f"❌ رفض #{r['id']}", style="danger", callback_data=f"exrr:{r['id']}:no")])
    card = elite_card(
        "مركز طلبات إعادة الاختبارات",
        "لا يفتح الطالب الإعادة إلا بقرارك هنا أو بدفع الرسوم",
        [elite_stat("الطلبات المعلقة", n_pending, "⏳"),
         elite_stat("آخر الطلبات المعروضة", len(rows), "📨")],
        (lines if lines else ["لا توجد طلبات إعادة حتى الآن — عندما يطلب طالب إعادة ستصلك هنا فوراً."]),
        "أكاديمية لمحة التعليمية • طلبات الإعادة", icon="📨")
    kb.append([InlineKeyboardButton("🤝 شروط الإعادة بالدعوات", style="primary", callback_data="exrref")])
    kb.append([InlineKeyboardButton("💎 رسوم إعادة الاختبار", style="primary", callback_data="exrfee")])
    kb.append([InlineKeyboardButton("🔙 مركز الاختبارات", style="primary", callback_data="exadm")])
    await swap(qry, card, InlineKeyboardMarkup(kb))


async def exrfee_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تعيين رسوم إعادة الاختبار — 0 يعطّل المسار المدفوع، وأكبر من 0 يفتح الإعادة الفورية بالدفع."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    fee = exam_retake_fee_amt()
    cur = pricing_currency()
    context.user_data["ps:retake_fee"] = True
    await qry.message.reply_text(elite_card(
        "💎 رسوم إعادة الاختبار",
        "الطالب يدفع الرسوم من محفظته فيفتح له الإعادة فوراً بلا انتظار",
        [elite_stat("القيمة الحالية", "معطّلة (المسار المدفوع مغلق)" if fee <= 0 else f"{fmt_amt(fee)} {cur}", "◆"),
         elite_stat("العملة", cur, "💱")],
        ["✦ أرسل الآن قيمة الرسوم رقماً واحداً — مثال: 1000",
         "✦ أرسل 0 لتعطيل المسار المدفوع والاكتفاء بموافقة الإدارة.",
         "✦ الموافقة اليدوية على الطلبات تعمل دائماً حتى مع تفعيل الرسوم."],
        "أكاديمية لمحة التعليمية • إعدادات الاختبارات", icon="💎"), parse_mode=ParseMode.HTML)


async def ps_retake_fee(update, context, payload):
    """استلام قيمة رسوم الإعادة من الإدارة وحفظها."""
    context.user_data.pop("ps:retake_fee", None)
    raw = (update.message.text or "").strip().replace(",", "").replace("٬", "")
    try:
        v = float(raw)
        if not math.isfinite(v) or v < 0 or v > 100000000:
            raise ValueError
    except ValueError:
        context.user_data["ps:retake_fee"] = True
        await update.message.reply_text("قيمة غير صحيحة. أرسل رقماً موجباً (مثال: 1000) أو 0 للتعطيل:")
        return
    set_setting("exam_retake_fee", str(v))
    cur = pricing_currency()
    await update.message.reply_text(elite_card(
        "✅ حُفظت رسوم إعادة الاختبار",
        "الإعداد يعمل فوراً على كل الاختبارات",
        [elite_stat("القيمة الجديدة", "معطّلة" if v <= 0 else f"{fmt_amt(v)} {cur}", "💎"),
         elite_stat("المسار المدفوع", "مفتوح للطلاب" if v > 0 else "مغلق — موافقة الإدارة فقط", "🔓")],
        ["✦ سيظهر للطالب زر «إعادة فورية برسوم» في بطاقة الاختبار عند تفعيل الرسوم."],
        "أكاديمية لمحة التعليمية • إعدادات الاختبارات", icon="💎"), parse_mode=ParseMode.HTML)


async def exv_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    e = q("SELECT e.*, c.title AS ctitle FROM exams e LEFT JOIN courses c ON c.id=e.course_id WHERE e.id=?",
          (int(qry.data.split(":")[1]),), "one")
    if not e:
        return
    nq = q("SELECT COUNT(*) AS c FROM exam_questions WHERE exam_id=?", (e["id"],), "one")["c"]
    n_att = q("SELECT COUNT(*) AS c FROM exam_attempts WHERE exam_id=? AND finished_at IS NOT NULL",
              (e["id"],), "one")["c"]
    n_pass = q("SELECT COUNT(*) AS c FROM exam_attempts WHERE exam_id=? AND passed=1", (e["id"],), "one")["c"]
    kb = [[InlineKeyboardButton("📊 المحاولات", style="primary", callback_data=f"exatt:{e['id']}")],
          [InlineKeyboardButton(f"🔀 عشوائية: {'نعم' if e['shuffle'] else 'لا'}", style="primary", callback_data=f"exsh:{e['id']}"),
           InlineKeyboardButton(f"👁 الإجابات: {'تظهر' if e['show_answers'] else 'مخفية'}", style="primary", callback_data=f"exsa:{e['id']}")],
          [InlineKeyboardButton("➕ إضافة سؤال", style="primary", callback_data=f"exaq:{e['id']}"),
           InlineKeyboardButton(f"📋 الأسئلة ({nq})", style="primary", callback_data=f"exql:{e['id']}")],
          [InlineKeyboardButton("🗑 حذف الاختبار", style="danger", callback_data=f"exd:{e['id']}")],
          [InlineKeyboardButton("🔙", style="primary", callback_data="exadm")]]
    await swap(qry, f"📝 {e['title']}\nالدورة: {e['ctitle'] or '—'}\n\n"
                    f"❓ الأسئلة: {nq}\n⏱ المدة: {e['duration_minutes']} د\n"
                    f"🎯 النجاح: {e['pass_score']}%\n🔁 المحاولات: {e['max_attempts'] or '∞'}\n"
                    f"🏁 نهائي: {'نعم' if e['is_final'] else 'لا'}\n\n"
                    f"📈 محاولات مكتملة: {n_att} | ناجحون: {n_pass}",
               InlineKeyboardMarkup(kb))


async def exadm_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    await admin_exams(update, context)


async def exatt_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    eid = int(qry.data.split(":")[1])
    rows = q("""SELECT a.*, s.full_name FROM exam_attempts a JOIN students s ON s.id=a.student_id
             WHERE a.exam_id=? AND a.finished_at IS NOT NULL ORDER BY a.score DESC LIMIT 20""",
             (eid,), "all")
    lines = [f"📊 محاولات الاختبار #{eid}:", ""]
    for r in rows:
        lines.append(f"• {r['full_name'][:20]} — {fmt_amt(r['score'])}% "
                     f"{'✅' if r['passed'] else '❌'} — {r['finished_at']}")
    await swap(qry, "\n".join(lines) if rows else "لا توجد محاولات مكتملة.")


async def exd_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    eid = int(qry.data.split(":")[1])
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("⚠️ نعم احذف", style="danger", callback_data=f"exd2:{eid}")],
                               [InlineKeyboardButton("🔙", style="primary", callback_data=f"exv:{eid}")]])
    await qry.message.reply_text("حذف الاختبار وأسئلته ومحاولاته نهائياً؟", reply_markup=kb)


async def exd2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return  # V14.8.0: حذف اختبار = عملية إدارية صرفة — نفس حارس كل العمليات الخطرة
    eid = int(qry.data.split(":")[1])
    with tx() as con:
        con.execute("DELETE FROM exam_questions WHERE exam_id=?", (eid,))
        con.execute("DELETE FROM exam_attempts WHERE exam_id=?", (eid,))
        con.execute("DELETE FROM exams WHERE id=?", (eid,))
    await qry.message.reply_text("🗑 حُذف الاختبار.")


# ------------------------- إدارة الأسئلة الكاملة (V14.8.0) -------------------------
async def exql_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """📋 قائمة أسئلة الاختبار مع تعديل وحذف لكل سؤال — كانت الإضافة والقراءة
    وحيدة بلا أي أداة مراجعة (الخطأ الدائم حتى حذف الاختبار كله)."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    eid = int(qry.data.split(":")[1])
    exam = q("SELECT title FROM exams WHERE id=?", (eid,), "one")
    if not exam:
        await qry.answer("الاختبار غير موجود", show_alert=True)
        return
    rows = q("SELECT * FROM exam_questions WHERE exam_id=? ORDER BY position,id", (eid,), "all")
    if not rows:
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("➕ إضافة سؤال", style="primary", callback_data=f"exaq:{eid}")],
                                   [InlineKeyboardButton("🔙 بطاقة الاختبار", style="primary", callback_data=f"exv:{eid}")]])
        await swap(qry, elite_card(
            "أسئلة الاختبار", f"«{exam['title']}» — لا توجد أسئلة بعد",
            [elite_stat("عدد الأسئلة", 0, "❓")],
            ["✦ اضغط «➕ إضافة سؤال» لبدء بناء الاختبار."],
            "أكاديمية لمحة التعليمية • استوديو الاختبارات", icon="📝"), kb)
        return
    kb = []
    for r in rows:
        qtype = "صح/خطأ" if r["qtype"] == "tf" else "اختيار"
        correct_no = (r["correct"] or 0) + 1
        kb.append([InlineKeyboardButton(
            f"{r['position']}· {r['question'][:26]} ({qtype} ✓{correct_no})",
            callback_data=f"exqview:{r['id']}")])
        kb.append([InlineKeyboardButton("✏️ تعديل", style="primary", callback_data=f"exqedit:{r['id']}"),
                   InlineKeyboardButton("🗑 حذف", style="danger", callback_data=f"exqdel:{r['id']}")])
    kb.append([InlineKeyboardButton("➕ إضافة سؤال", style="primary", callback_data=f"exaq:{eid}")])
    kb.append([InlineKeyboardButton("🔙 بطاقة الاختبار", style="primary", callback_data=f"exv:{eid}")])
    await swap(qry, elite_card(
        "أسئلة الاختبار", f"«{exam['title']}» — {len(rows)} سؤالاً",
        [elite_stat("عدد الأسئلة", len(rows), "❓")],
        ["✦ اضغط أي سؤال لعرض تفاصيله كاملة، أو عدّل/احذف من أزرار كل سؤال.",
         "✦ التعديل يستبدل نص السؤال وخياراته وإجابته الصحيحة في رسالة واحدة."],
        "أكاديمية لمحة التعليمية • استوديو الاختبارات", icon="📝"),
        InlineKeyboardMarkup(kb))


async def exqview_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    r = q("SELECT * FROM exam_questions WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not r:
        await qry.answer("السؤال غير موجود", show_alert=True)
        return
    opts = (r["options"] or "").splitlines()
    body = []
    for i, o in enumerate(opts):
        o = o.strip()
        if o:
            body.append(("✅ " if i == (r["correct"] or 0) else "   ") + f"{i + 1}. {o[:60]}")
    body.append("✦ علامة ✅ هنا لأغراض الإدارة حصراً — لا تظهر للطالب أبداً.")
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✏️ تعديل", style="primary", callback_data=f"exqedit:{r['id']}"),
         InlineKeyboardButton("🗑 حذف", style="danger", callback_data=f"exqdel:{r['id']}")],
        [InlineKeyboardButton("🔙 قائمة الأسئلة", style="primary", callback_data=f"exql:{r['exam_id']}")]])
    await swap(qry, elite_card(
        f"سؤال #{r['position']}", "صح أم خطأ" if r["qtype"] == "tf" else "اختيار من متعدد",
        [elite_stat("نص السؤال", r["question"][:120], "❓")], body,
        "أكاديمية لمحة التعليمية • استوديو الاختبارات", icon="📝"), kb)


async def exqdel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    qid = int(qry.data.split(":")[1])
    r = q("SELECT * FROM exam_questions WHERE id=?", (qid,), "one")
    if not r:
        return
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("⚠️ نعم احذف السؤال", style="danger", callback_data=f"exqdel2:{qid}")],
                               [InlineKeyboardButton("🔙 تراجع", style="primary", callback_data=f"exql:{r['exam_id']}")]])
    await qry.message.reply_text(
        elite_card("تأكيد حذف سؤال", "الحذف نهائي — والتالي تُعاد ترقيته فعلياً",
                   [elite_stat("السؤال", r["question"][:100], "❓")],
                   ["✦ الحذف مغلق أثناء وجود محاولات مفتوحة حفظاً لعدالة التصحيح.",
                    "✦ محاولات الطلاب السابقة تبقى محفوظة كما هي بلا أي تغيير."],
                   "أكاديمية لمحة التعليمية • استوديو الاختبارات", icon="🗑"),
        parse_mode=ParseMode.HTML, reply_markup=kb)


async def exqdel2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    qid = int(qry.data.split(":")[1])
    r = q("SELECT exam_id FROM exam_questions WHERE id=?", (qid,), "one")
    if not r:
        return
    # V15.0.0 — حماية المحاولات المفتوحة: الحذف أثناء محاولة يجارية يشوّه التصحيح
    open_n = q("""SELECT COUNT(*) AS c FROM exam_attempts
                WHERE exam_id=? AND finished_at IS NULL""", (r["exam_id"],), "one")["c"]
    if open_n:
        await qry.answer(f"⛔ لا يمكن الحذف الآن: {open_n} محاولة اختبار مفتوحة — انتظر انتهاءها.", show_alert=True)
        return
    with tx() as con:
        con.execute("DELETE FROM exam_questions WHERE id=?", (qid,))
        # إعادة ترقيم فعلية (كان الوعد في التأكيد كاذباً — الثغرات تبقى والمحاولات تشوه)
        rest = con.execute("SELECT id FROM exam_questions WHERE exam_id=? ORDER BY position,id",
                           (r["exam_id"],)).fetchall()
        for i, row in enumerate(rest):
            con.execute("UPDATE exam_questions SET position=? WHERE id=?", (i, row["id"]))
    await qry.message.reply_text("🗑 حُذف السؤال وأُعيد ترقيم الأسئلة التالية تلقائياً.")


async def exqedit_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    qid = int(qry.data.split(":")[1])
    r = q("SELECT * FROM exam_questions WHERE id=?", (qid,), "one")
    if not r:
        await qry.answer("السؤال غير موجود", show_alert=True)
        return
    clear_pseudo(context)
    context.user_data["ps:exq_edit"] = {"qid": qid, "stage": 1}
    await qry.message.reply_text(
        "✏️ تعديل السؤال — أرسل كل شيء في رسالة واحدة بهذا الشكل:\n\n"
        "السطر الأول: نص السؤال المعدّل\n"
        "الأسطر التالية: الخيارات سطراً لكل خيار (2-6)\n"
        "السطر الأخير: رقم الإجابة الصحيحة (مثل: 2)\n\n"
        "مثال:\nما عاصمة اليمن؟\nصنعاء\nعدن\nتعز\n1\n\n"
        "🚫 للإلغاء: اكتب «إلغاء».")


async def ps_exq_edit(update, context, payload):
    """تطبيق تعديل سؤال من رسالة واحدة منظمة (نص + خيارات + رقم الصحيح)."""
    ud = context.user_data
    text = (update.message.text or "").strip()
    if not _ps_payload_valid(payload):
        ud.pop("ps:exq_edit", None)
        await update.message.reply_text("↩️ أُلغيت عملية قديمة معلّقة — ابدأ التعديل من جديد من قائمة الأسئلة.")
        return
    r = q("SELECT * FROM exam_questions WHERE id=?", (payload["qid"],), "one")
    if not r:
        ud.pop("ps:exq_edit", None)
        await update.message.reply_text("السؤال غير موجود — ربما حُذف.")
        return
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(lines) < 4:
        await update.message.reply_text(
            "الرسالة ناقصة — تحتاج 4 أسطر على الأقل: نص السؤال، خياران على الأقل، ورقم الإجابة الصحيحة آخر سطر.\nأعد الإرسال أو اكتب «إلغاء».")
        return
    correct_raw = lines[-1]
    opts = lines[1:-1]
    qtext = lines[0]
    if not correct_raw.isdigit() or not (1 <= int(correct_raw) <= len(opts)):
        await update.message.reply_text(
            f"آخر سطر يجب أن يكون رقم الإجابة الصحيحة من 1 إلى {len(opts)} — أعد الإرسال أو اكتب «إلغاء».")
        return
    if len(opts) < 2 or len(opts) > 6:
        await update.message.reply_text("عدد الخيارات يجب أن يكون من 2 إلى 6 — أعد الإرسال أو اكتب «إلغاء».")
        return
    # إذا كان السؤال أصله صح/خطأ فنقیده إلى mcq عند تغيير الخيارات يدوياً
    qtype = "tf" if (len(opts) == 2 and [o.lower() for o in opts] == ["صح", "خطأ"]) else "mcq"
    q("UPDATE exam_questions SET question=?, options=?, correct=?, qtype=? WHERE id=?",
      (qtext[:1000], "\n".join(opts), int(correct_raw) - 1, qtype, payload["qid"]))
    ud.pop("ps:exq_edit", None)
    await update.message.reply_text("✅ حُدّث السؤال بنجاح — الأسئلة التالية لم تُمَس.")
    alog(update.effective_user.id, "exam_question_edit", f"question:{payload['qid']}", qtext[:60])
# =====================================================================
#  موجّه الأزرار + القائمة الذكية + المحادثات + التشغيل
#  البنية: كل المعالجات في مجموعة واحدة، والمحادثات تسبق القائمة،
#  فلا تُطبع قائمة عامة أبداً فوق محادثة نشطة (الإصلاح الجذري).
# =====================================================================
import time
import traceback


def conv_fallbacks():
    """بوابات خروج موحدة من أي محادثة: /cancel /start /verify /lang أو كلمة إلغاء."""
    return [
        CommandHandler("cancel", cmd_cancel),
        CommandHandler("start", cmd_start_reset),
        CommandHandler("verify", cmd_verify),
        CommandHandler("lang", cmd_lang),
        MessageHandler(filters.Regex(r"^(?:إلغاء|الغاء|cancel|Cancel|❌)$"), conv_cancel_text),
    ]


def _conv(name, entry_points, states, persist, extra_fallbacks=None):
    return ConversationHandler(entry_points=entry_points, states=states,
                               fallbacks=conv_fallbacks() + (extra_fallbacks or []),
                               allow_reentry=True,
                               name=name, persistent=persist, per_chat=True)

# =====================================================================
#  V5.1 PREMIUM EXTENSIONS — الإضافات الفاخرة
#  سجل عمليات إدارية، صلاحيات مشرفين، حظر متقدم، استردادات، كوبونات،
#  شهادات حضور وإلغاء/إعادة إصدار، مقاعد ونوافذ تسجيل، أسئلة شائعة،
#  مسابقات، متفوقون، استعادة نسخ احتياطية، تصدير CSV، حد استخدام،
#  وصفحة تحقق ويب اختيارية.
# =====================================================================
import time as _time
from collections import deque as _deque

RATE_LIMIT = int(os.getenv("LAMHAH_RATE_LIMIT", "30") or "30")  # رسالة/ضغطة في 30 ثانية (0 = تعطيل)
_RATE = {}


def rate_ok(uid):
    """حد استخدام بسيط منزلق (30 ثانية) لمنع الإغراق. يعيد True إن سُمح."""
    if RATE_LIMIT <= 0:
        return True
    t = _time.time()
    dq = _RATE.setdefault(uid, _deque())
    while dq and t - dq[0] > 30:
        dq.popleft()
    if len(dq) >= RATE_LIMIT:
        return False
    dq.append(t)
    return True


_RATE_NUDGED = {}   # V14.8.0: آخر لحظة أبلغنا فيها المستخدم المكتوم — لا صمت يبدو كأن البوت ميت


async def rate_nudge(update):
    """رد لطيف مرة كل 15 ثانية كحد أقصى للمستخدم الذي كتمه حد الاستخدام —
    كان يُترك بلا أي رد فيبدو البوت ميتاً وهو محمي فقط."""
    try:
        uid = update.effective_user.id
        t = _time.time()
        if t - _RATE_NUDGED.get(uid, 0) >= 15:
            _RATE_NUDGED[uid] = t
            msg = update.effective_message
            if msg:
                await msg.reply_text("تباطؤ قليلاً 🙏 أرسل طلبك بعد ثوانٍ — المحادثة نشطة جداً الآن.")
    except Exception:
        pass


def alog(admin_id, action, target="", details=""):
    """تسجيل عملية إدارية في سجل العمليات (Audit Log)."""
    try:
        q("INSERT INTO admin_log(admin_id,action,target,details,created_at) VALUES(?,?,?,?,?)",
          (admin_id, action[:60], str(target)[:120], str(details)[:400], now()))
    except Exception:
        log.warning("تعذر تسجيل عملية إدارية: %s", action)


def can(uid, key):
    """صلاحية: المدير الكامل يملك كل شيء؛ المشرف حسب مفاتيحه الممنوحة."""
    if not key:
        return is_admin(uid)
    if is_admin(uid):
        return True
    s = get_student(uid)
    if not s or s["role"] != "supervisor":
        return False
    perms = [p.strip() for p in (s["permissions"] or "").split(",") if p.strip()]
    return key in perms


SUPER_PERM_LABELS = {
    "students": "الطلاب", "instructors": "المدربون", "courses": "الدورات",
    "exams": "الاختبارات", "payments": "المدفوعات", "certs": "الشهادات",
    "tickets": "الدعم الفني", "reports": "التقارير", "library": "المكتبة",
    "coupons": "الكوبونات", "faq": "الأسئلة الشائعة", "competitions": "المسابقات",
    "audit": "سجل العمليات", "supervisors": "إدارة المشرفين", "system": "أدوات النظام",
}


def course_registration_state(course):
    """حالة نافذة التسجيل: نص حالة أو None إن كانت مفتوحة."""
    today_s = today()
    try:
        if course["reg_from"] and today_s < str(course["reg_from"])[:10]:
            return f"لم يبدأ بعد (يبدأ {str(course['reg_from'])[:10]})"
        if course["reg_to"] and today_s > str(course["reg_to"])[:10]:
            return f"انتهى في {str(course['reg_to'])[:10]}"
    except Exception:
        pass
    return None


def course_seats_left(course):
    """المقاعد المتاحة أو None إن غير محددة (0 = بلا حد)."""
    try:
        seats = int(course["seats"] or 0)
    except Exception:
        return None
    if seats <= 0:
        return None
    used = q("SELECT COUNT(*) AS c FROM enrollments WHERE course_id=? AND status='active'",
             (course["id"],), "one")["c"]
    return max(seats - used, 0)


class _SeatsFull(Exception):
    """V15.0.0: امتلأت المقاعد بين الفحص والاعتماد — تُجهض العملية المالية كاملة."""


def enroll_with_seat_guard(sid, cid, source):
    """V15.0.0 — الالتحاق الذري: فحص المقاعد + الإدراج داخل معاملة واحدة.
    كان فحصاً ثم كتابة منفصلتين فتتجاوز المعالجات المتوازية سقف المقاعد."""
    course = course_by_id(cid)
    if not course:
        return False
    with tx() as con:
        try:
            seats = int(course["seats"] or 0)
        except Exception:
            seats = 0
        if seats > 0:
            n = con.execute("SELECT COUNT(*) AS c FROM enrollments WHERE course_id=? AND status='active'",
                            (cid,)).fetchone()["c"]
            already = con.execute("SELECT 1 FROM enrollments WHERE student_id=? AND course_id=? AND status='active'",
                                  (sid, cid)).fetchone()
            if not already and n >= seats:
                return False
        enroll_student(sid, cid, source, con=con)
    return True


def coupon_validate(code, base_amount=None):
    """فحص صلاحية كوبون: (ok, رسالة)."""
    code = (code or "").strip().upper()
    if not code:
        return False, "أدخل كوداً."
    c = q("SELECT * FROM coupons WHERE code=?", (code,), "one")
    if not c or not c["active"]:
        return False, "الكوبون غير موجود أو معطل."
    if c["expires_at"] and c["expires_at"] < now():
        return False, "انتهت صلاحية الكوبون."
    if c["max_uses"] and c["used_count"] >= c["max_uses"]:
        return False, "استُهلك العدد الأقصى للكوبون."
    return True, f"خصم {fmt_amt(c['percent'])}%"


def build_cert_pdf_for(cert_row, bot_user):
    # لا نعيد استخدام PDF مخزّن من قالب سابق؛ نولّد النسخة الحالية دائماً.
    path = build_certificate_pdf(cert_row["student_name"], cert_row["course_title"],
                                 cert_row["code"], cert_row["grade"], bot_user,
                                 kind=cert_row["kind"] or "completion")
    if path and _valid_certificate_pdf(path):
        q("UPDATE certificates SET pdf_path=? WHERE id=?", (path, cert_row["id"]))
        return path
    return None


def backup_integrity(path):
    """فحص سلامة نسخة احتياطية: JSON لقاعدة PostgreSQL أو ملف SQLite محلياً. يرجع (ok, رسالة)."""
    if POSTGRES_MODE:
        if not os.path.exists(path):
            return False, "الملف غير موجود"
        try:
            with open(path, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except Exception as exc:
            return False, f"تعذر قراءة الملف: {exc}"
        if payload.get("format") != "lamhah-pg-json":
            return False, "هذا الإصدار يعمل على PostgreSQL؛ الملف ليس نسخة lamhah-pg-json"
        tables = payload.get("tables") or {}
        if len(tables) < 5:
            return False, f"الملف لا يشبه نسخة الأكاديمية ({len(tables)} جداول فقط)"
        total_rows = sum(len(spec.get("rows") or []) for spec in tables.values())
        return True, f"سليمة ({fmt_amt(os.path.getsize(path) / 1024)} KB، {len(tables)} جداول، {total_rows} صف)"
    if not os.path.exists(path):
        return False, "الملف غير موجود"
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            row = con.execute("PRAGMA integrity_check").fetchone()
            ok = bool(row and row[0] == "ok")
            tables = 0
            if ok:
                tables = con.execute(
                    "SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
        finally:
            con.close()
        if not ok:
            return False, "الملف تالف (integrity_check فشل)"
        if tables < 5:
            return False, f"الملف لا يشبه قاعدة الأكاديمية ({tables} جداول فقط)"
        return True, f"سليمة ({fmt_amt(os.path.getsize(path) / 1024)} KB، {tables} جداول)"
    except Exception as exc:
        return False, f"تعذر الفحص: {exc}"


def restore_db(backup_name):
    """استعادة نسخة احتياطية فوق القاعدة الحالية بأمان:
    في PostgreSQL: فحص نسخة JSON ← نسخة أمان جديدة ← استعادة ذرّية داخل معاملة واحدة."""
    src = os.path.join(BACKUP_DIR, os.path.basename(backup_name))
    ok, msg = backup_integrity(src)
    if not ok:
        return False, f"رفض الاستعادة: {msg}"
    if POSTGRES_MODE:
        safety = backup_db("before_restore")
        if not safety:
            return False, "تعذر إنشاء النسخة الأمان؛ أُلغيت الاستعادة دون تغيير البيانات."
        done, rmsg = _pg_restore_json(src)
        if done:
            alog(ADMIN_ID, "db_restore", os.path.basename(src), f"نسخة أمان: {os.path.basename(safety)}")
        return done, rmsg + f" (نسخة أمان: {os.path.basename(safety)})"
    safety = backup_db("before_restore")
    try:
        src_con = sqlite3.connect(src)
        live_con = sqlite3.connect(DB, timeout=60)
        try:
            src_con.backup(live_con)
            live_con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            live_con.close()
            src_con.close()
    except Exception as exc:
        return False, f"فشلت الاستعادة: {exc}"
    alog(ADMIN_ID, "db_restore", os.path.basename(src), f"نسخة أمان: {safety}")
    log.warning("استعادة قاعدة بيانات من %s (نسخة أمان: %s)", src, safety)
    return True, f"استُعيدت {os.path.basename(src)} بنجاح (نسخة أمان: {os.path.basename(safety) if safety else '—'})"


def _ban_apply(sid, admin_uid, kind, reason, days):
    """تطبيق حظر/إيقاف مع حماية هوية المدير الأساسي وأي حساب إداري."""
    s = student_by_id(sid)
    if not s:
        return None
    # الحماية هنا داخل طبقة البيانات أيضاً، وليس في واجهة الأزرار فقط.
    try:
        is_primary_admin = int(s["telegram_id"]) == int(ADMIN_ID)
    except (TypeError, ValueError):
        is_primary_admin = False
    if is_primary_admin or (s["role"] or "").strip().lower() == "admin":
        log.warning("رفض محاولة حظر حساب إداري: student_id=%s telegram_id=%s", sid, s["telegram_id"])
        return None
    until = ""
    if kind == "suspended" and days and days > 0:
        until = (datetime.now() + timedelta(days=days)).strftime(TS_FMT)
    state = "banned" if kind == "banned" else "suspended"
    q("""UPDATE students SET account_state=?, is_banned=1, ban_reason=?, ban_until=?,
         banned_by=?, banned_at=? WHERE id=?""",
      (state, reason, until, admin_uid, now(), sid))
    alog(admin_uid, f"account_{state}", f"student:{sid}",
         f"{s['full_name']} — السبب: {reason or '—'} — حتى: {until or 'دائم'}")
    return s, until


def _ban_lift(sid, admin_uid):
    s = student_by_id(sid)
    if not s:
        return None
    q("""UPDATE students SET account_state='active', is_banned=0, ban_reason='', ban_until='',
         banned_by=0, banned_at='' WHERE id=?""", (sid,))
    alog(admin_uid, "account_unban", f"student:{sid}", s["full_name"])
    return s


def _account_state_line(s):
    st = s["account_state"] or "active"
    return {"active": "نشط ✅", "banned": "محظور 🚫", "suspended": "موقوف مؤقتاً ⏸",
            "review": "قيد المراجعة 🛡"}.get(st, st)


async def show_instructor_agreement(update, context, s):
    """شاشة اتفاقية المدرب: عرض النسبة الافتراضية وأزرار القبول أو تغيير النسبة."""
    qry = update.callback_query if hasattr(update, "callback_query") and update.callback_query else None
    default_pct = get_setting("instructor_share", "50")
    text = ("📜 اتفاقية تدريب مدرب\n\n"
            f"👤 المدرب: {s['full_name']} (🆔 {s['telegram_id']})\n"
            f"٪ نسبة المدرب من كل عملية شراء معتمدة لدوراته: {fmt_amt(default_pct)}%\n"
            f"💸 نسبة الأكاديمية: {fmt_amt(100 - float(default_pct or 0))}%\n\n"
            "• تُحتسب المستحقات تلقائياً عند اعتماد كل دفع.\n"
            "• يمكن تعديل النسبة لاحقاً من «🎓 المدربون».\n"
            "• الموافقة تمنح لوحة المدرب بصلاحيات محدودة دون صلاحيات الإدارة.")
    kb = [[InlineKeyboardButton(f"✅ موافقة بالنسبة {fmt_amt(default_pct)}%", style="success",
                                callback_data=f"insok:{s['id']}:{default_pct}")],
          [InlineKeyboardButton("٪ تحديد نسبة مختلفة", style="primary", callback_data=f"insrate:{s['id']}:agree")],
          [InlineKeyboardButton("❌ إلغاء", style="danger", callback_data="noop")]]
    if qry:
        await swap(qry, text, InlineKeyboardMarkup(kb))
    else:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(kb))


def wipe_student_history(sid):
    """V14.5.0 — محو كامل لكل أثر حساب الطالب لحظة اعتماده مدرباً (قرار المالك:
    «فوراً بعد اعتماد الطالب إلى مدرب يُحذف كل شيء كان في حسابه كطالب»).
    يحافظ على صف الهوية نفسه (الاسم/الهاتف/الدور الجديد/اتفاقية النسبة) ويحذف:
    التسجيلات، التقدم، المفضلة، الملاحظات، التقييمات، الاشتراكات، الحضور، تسليمات
    الواجبات، محاولات الاختبارات، طلبات الإعادة، مشاركات المسابقات، الشهادات وطلباتها،
    الإحالات والمحفظة، تراخيص التنزيل، الإشعارات، محادثات الدعم والتذاكر، وأي طلب
    دفع معلّق (حتى لا يُعتمد لاحقاً ويعيد تعبئة حساب طالب لم يعد موجوداً).
    السجلات المالية المعتمدة تبقى أرشيفاً محاسبياً للأكاديمية (لا تُمس)."""
    backup_db("before_trainer_promotion")  # نسخة احتياطية إلزامية قبل المحو
    con = sqlite3.connect(DB, timeout=60)
    con.row_factory = sqlite3.Row
    counts = {}
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT id, telegram_id FROM students WHERE id=?", (sid,)).fetchone()
        if not row:
            con.execute("ROLLBACK")
            return counts
        sid_i, tg = int(row["id"]), int(row["telegram_id"])

        def d(table, col, val, where_extra=""):
            try:
                cur = con.execute(f'DELETE FROM "{table}" WHERE "{col}"=? {where_extra}', (val,))
                counts[table] = counts.get(table, 0) + max(cur.rowcount or 0, 0)
            except Exception as exc:
                log.warning("تعذر محو %s (%s) للطالب #%s: %s", table, col, sid_i, exc)

        # 1) محادثات الدعم والتذاكر (الرسائل قبل الخيوط/التذاكر حفاظاً على سلامة المفاتيح)
        try:
            thread_ids = [int(r["id"]) for r in con.execute(
                "SELECT id FROM academy_chat_threads WHERE student_id=?", (sid_i,)).fetchall()]
            for th in thread_ids:
                d("academy_chat_messages", "thread_id", th)
        except Exception:
            pass
        d("academy_chat_messages", "sender_telegram_id", tg)
        d("academy_chat_threads", "student_id", sid_i)
        try:
            ticket_ids = [int(r["id"]) for r in con.execute(
                "SELECT id FROM tickets WHERE student_id=?", (sid_i,)).fetchall()]
            for tkt in ticket_ids:
                d("ticket_msgs", "ticket_id", tkt)
        except Exception:
            pass
        d("ticket_msgs", "sender_telegram_id", tg)
        d("tickets", "student_id", sid_i)
        # 2) تراخيص التنزيل (الرخص قبل الطلبات) ثم بقية بيانات التعلم
        d("course_download_licenses", "student_id", sid_i)
        d("course_download_requests", "student_id", sid_i)
        d("certificate_requests", "student_id", sid_i)
        d("certificates", "telegram_id", tg)
        d("exam_attempts", "student_id", sid_i)
        d("exam_attempts", "telegram_id", tg)
        d("exam_retake_requests", "student_id", sid_i)
        d("exam_retake_requests", "telegram_id", tg)
        d("competition_entries", "student_id", sid_i)
        d("competition_entries", "telegram_id", tg)
        d("assignment_subs", "student_id", sid_i)
        d("attendance", "student_id", sid_i)
        d("subscriptions", "student_id", sid_i)
        d("wallet_tx", "student_id", sid_i)
        d("referrals", "referrer_id", sid_i)
        d("reviews", "student_id", sid_i)
        d("lesson_notes", "student_id", sid_i)
        d("favorites", "student_id", sid_i)
        d("lesson_progress", "student_id", sid_i)
        d("enrollments", "student_id", sid_i)
        d("results", "telegram_id", tg)
        d("notifications", "telegram_id", tg)
        # 3) طلبات الدفع المعلّقة فقط — المعتمدة تبقى أرشيفاً مالياً
        d("payment_requests", "telegram_id", tg, "AND status='pending'")
        con.execute("COMMIT")
        log.info("محو سجل الطالب #%s اكتمل: %s", sid_i, counts)
    except Exception as exc:
        try:
            con.execute("ROLLBACK")
        except Exception:
            pass
        log.warning("تعذر محو سجل الطالب #%s داخل المعاملة: %s", sid, exc)
    finally:
        try:
            con.close()
        except Exception:
            pass
    return counts


def promote_to_instructor(sid, admin_uid, percent):
    s = student_by_id(sid)
    if not s:
        return None
    q("UPDATE students SET role='instructor', commission_percent=? WHERE id=?", (percent, sid))
    # V14.5.0: محو فوري لكل أثر حسابه كطالب — يبدأ حياته الجديدة نظيفاً بالكامل
    wipe_student_history(sid)
    forget_student(int(s["telegram_id"]))  # إبطال الكاش — الدور الجديد يسري فوراً
    alog(admin_uid, "instructor_promote", f"student:{sid}",
         f"{s['full_name']} — نسبة الاتفاقية {fmt_amt(percent)}% — مُحي سجل الطالب بالكامل")
    return s


def export_csv_period(days):
    """توليد ملف CSV شامل للفترة المحددة. يرجع المسار أو None."""
    try:
        out_dir = "reports"
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"lamhah_report_{today()}_{days}d.csv")
        cutoff = ts_minus(days=days) if days else "0000-01-01 00:00"
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["=== الطلاب المسجلون خلال الفترة ==="])
            w.writerow(["id", "الاسم", "telegram_id", "الهاتف", "الدولة", "الحالة", "تاريخ التسجيل"])
            for r in q("SELECT * FROM students WHERE created_at>=? ORDER BY id", (cutoff,), "all"):
                w.writerow([r["id"], r["full_name"], r["telegram_id"], r["phone"] or "",
                            r["country"] or "", _account_state_line(r), r["created_at"]])
            w.writerow([])
            w.writerow(["=== المدفوعات المعتمدة خلال الفترة ==="])
            w.writerow(["id", "telegram_id", "النوع", "المبلغ", "العملة", "الوسيلة", "الكوبون", "التاريخ"])
            for r in q("""SELECT * FROM payment_requests WHERE status='approved' AND reviewed_at>=?
                       ORDER BY id""", (cutoff,), "all"):
                w.writerow([r["id"], r["telegram_id"], r["kind"], fmt_amt(r["pay_amount"] or r["amount"]),
                            r["pay_currency"] or "", r["method_name"] or "", r["coupon_code"] or "",
                            r["reviewed_at"]])
            w.writerow([])
            w.writerow(["=== الاستردادات خلال الفترة ==="])
            w.writerow(["id", "request_id", "telegram_id", "المبلغ", "العملة", "السبب", "التاريخ"])
            for r in q("SELECT * FROM refunds WHERE created_at>=? ORDER BY id", (cutoff,), "all"):
                w.writerow([r["id"], r["request_id"], r["telegram_id"], fmt_amt(r["amount"]),
                            r["currency"], r["reason"], r["created_at"]])
            w.writerow([])
            w.writerow(["=== الشهادات الصادرة خلال الفترة ==="])
            w.writerow(["code", "الطالب", "الدورة", "النوع", "الحالة", "الدرجة", "التاريخ"])
            for r in q("SELECT * FROM certificates WHERE created_at>=? ORDER BY id", (cutoff,), "all"):
                w.writerow([r["code"], r["student_name"], r["course_title"],
                            "حضور" if r["kind"] == "attendance" else "إتمام",
                            r["status"] or "active", fmt_amt(r["grade"]) if r["grade"] is not None else "",
                            r["created_at"]])
            w.writerow([])
            w.writerow(["=== التسجيلات في الدورات خلال الفترة ==="])
            w.writerow(["الطالب", "الدورة", "المصدر", "التاريخ"])
            for r in q("""SELECT s.full_name, c.title, e.source, e.created_at FROM enrollments e
                       JOIN students s ON s.id=e.student_id JOIN courses c ON c.id=e.course_id
                       WHERE e.created_at>=? ORDER BY e.id""", (cutoff,), "all"):
                w.writerow([r["full_name"], r["title"], r["source"], r["created_at"]])
        return path
    except Exception as exc:
        log.warning("تعذر تصدير CSV: %s", exc)
        return None


# ------------------------- المشرفون -------------------------
async def admin_supervisors(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ للإدارة الكاملة فقط.")
        return
    rows = q("SELECT * FROM students WHERE role='supervisor' ORDER BY id", fetch="all")
    lines = ["🛡 المشرفون والصلاحيات", ""]
    kb = [[InlineKeyboardButton("➕ إضافة مشرف بالـ ID", style="primary", callback_data="supadd")]]
    for r in rows:
        perms = [p.strip() for p in (r["permissions"] or "").split(",") if p.strip()]
        labels = "، ".join(SUPER_PERM_LABELS.get(p, p) for p in perms) or "بلا صلاحيات بعد"
        lines.append(f"• {r['full_name']} (🆔 {r['telegram_id']}):\n  صلاحياته: {labels}")
        kb.append([InlineKeyboardButton(f"👤 ملف {r['full_name'][:18]} · #{r['id']}", style="primary",callback_data=f"stu:{r['id']}")])
        kb.append([InlineKeyboardButton(f"🆔 Telegram · {r['telegram_id']}", style="primary",url=f"tg://user?id={r['telegram_id']}")])
        if r["username"]: kb.append([InlineKeyboardButton(f"🔗 @{r['username']}", style="primary",url=f"https://t.me/{r['username']}")])
        if r["phone"]: kb.append([InlineKeyboardButton(f"☎ {r['phone']}", style="primary",url="tg://resolve?phone="+re.sub(r"[^0-9]","",str(r["phone"])))])
        kb.append([InlineKeyboardButton(f"⚙️ صلاحيات {r['full_name'][:14]}", style="primary",
                                        callback_data=f"supperm:{r['id']}"),
                   InlineKeyboardButton("🗑 إزالة", style="danger", callback_data=f"supdel:{r['id']}")])
    await lux_screen(update, "\n".join(lines) if rows else
                     "لا يوجد مشرفون بعد.\nالمشرف يستطيع دخول أقسام محددة من لوحة الإدارة حسب صلاحياته.",
                     kb=InlineKeyboardMarkup(kb))


async def supadd_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    context.user_data["ps:sup_add"] = True
    await qry.message.reply_text("🛡 أرسل معرف تيليجرام (Telegram ID) للشخص المراد تعيينه مشرفاً:")


async def ps_sup_add(update, context, _payload):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:sup_add", None)
    if not is_admin(update.effective_user.id):
        return
    try:
        uid = int(text)
    except ValueError:
        await update.message.reply_text("أرسل معرفاً رقمياً صحيحاً.")
        return
    s = get_student(uid)
    if not s:
        await update.message.reply_text("لا يوجد مستخدم مسجل بهذا المعرف. يجب أن يفتح البوت ويسجل أولاً.")
        return
    q("UPDATE students SET role='supervisor', permissions='' WHERE id=?", (s["id"],))
    alog(update.effective_user.id, "supervisor_add", f"student:{s['id']}", s["full_name"])
    await update.message.reply_text(
        f"✅ أصبح {s['full_name']} مشرفاً (بلا صلاحيات بعد).\n"
        "حدد صلاحياته من «🛡 المشرفون» ← ⚙️ صلاحيات.")
    await notify(context.bot, uid,
                 "🛡 منحتك الإدارة صفة مشرف في أكاديمية لمحة.\nستجد أقسامك المسموحة داخل لوحة الإدارة.")


async def supperm_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    sid = int(qry.data.split(":")[1])
    s = student_by_id(sid)
    if not s or s["role"] != "supervisor":
        await qry.answer("غير موجود", show_alert=True)
        return
    perms = [p.strip() for p in (s["permissions"] or "").split(",") if p.strip()]
    kb = []
    row = []
    for key, label in SUPER_PERM_LABELS.items():
        mark = "✅" if key in perms else "⚪"
        row.append(InlineKeyboardButton(f"{mark} {label}", callback_data=f"suppreset:{sid}:{key}"))
        if len(row) == 2:
            kb.append(row)
            row = []
    if row:
        kb.append(row)
    kb.append([InlineKeyboardButton("🔙 المشرفون", style="primary", callback_data="noop2")])
    await swap(qry, f"⚙️ صلاحيات {s['full_name']} — اضغط للتفعيل/التعطيل:",
               InlineKeyboardMarkup(kb))


async def suppreset_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    _, sid, key = qry.data.split(":")
    s = student_by_id(int(sid))
    if not s or key not in SUPER_PERM_LABELS:
        return
    perms = [p.strip() for p in (s["permissions"] or "").split(",") if p.strip()]
    if key in perms:
        perms.remove(key)
    else:
        perms.append(key)
    q("UPDATE students SET permissions=? WHERE id=?", (",".join(perms), s["id"]))
    alog(qry.from_user.id, "supervisor_perms", f"student:{s['id']}", f"{key} → {','.join(perms)}")
    await supperm_cb(update, context)


async def supdel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    sid = int(qry.data.split(":")[1])
    s = student_by_id(sid)
    if not s:
        return
    q("UPDATE students SET role='student', permissions='' WHERE id=?", (sid,))
    alog(qry.from_user.id, "supervisor_remove", f"student:{sid}", s["full_name"])
    await qry.message.reply_text(f"🗑 أُزيلت صفة المشرف عن {s['full_name']} (أصبح طالباً — لم يُحذف حسابه).")


# ------------------------- المحظورون وسجل العمليات -------------------------
async def banned_list_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not (is_admin(update.effective_user.id) or can(update.effective_user.id, "students")):
        await update.message.reply_text("⛔ ليس لديك صلاحية.")
        return
    rows = q("""SELECT * FROM students WHERE COALESCE(account_state,'active') IN ('banned','suspended')
             ORDER BY id DESC""", fetch="all")
    lines = [f"🚫 الحسابات الممنوعة ({len(rows)}):", ""]
    kb = []
    for r in rows:
        st = _account_state_line(r)
        lines.append(f"• #{r['id']} {r['full_name']} (🆔 {r['telegram_id']}) — {st}\n"
                     f"  السبب: {r['ban_reason'] or '—'} | حتى: {r['ban_until'] or 'دائم'}")
        kb.append([InlineKeyboardButton(f"🟢 فك عن {r['full_name'][:18]}", style="success",
                                        callback_data=f"unban:{r['id']}")])
    await lux_screen(update, "\n".join(lines) if rows else "لا توجد حسابات ممنوعة ✅",
                     kb=InlineKeyboardMarkup(kb) if kb else None)


async def banned_list_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    await banned_list_view(update, context)


async def unban_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "students")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    s = _ban_lift(int(qry.data.split(":")[1]), qry.from_user.id)
    if not s:
        return
    await qry.message.reply_text(f"🟢 أُعيد تفعيل حساب {s['full_name']} وسُجل ذلك في سجل العمليات.")
    await notify(context.bot, s["telegram_id"],
                 "✅ تمت إعادة تفعيل حسابك في أكاديمية لمحة.\nيمكنك الآن استخدام جميع الخدمات — أهلاً بعودتك!")


async def binfo_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "students")):
        return
    s = student_by_id(int(qry.data.split(":")[1]))
    if not s:
        return
    by = student_by_id(s["banned_by"]) if s["banned_by"] else None
    await qry.message.reply_text(
        f"📋 تفاصيل الإيقاف — {s['full_name']}\n\n"
        f"الحالة: {_account_state_line(s)}\nالسبب: {s['ban_reason'] or '—'}\n"
        f"حتى: {s['ban_until'] or 'دائم'}\nنفّذه: {by['full_name'] if by else s['banned_by'] or '—'}\n"
        f"التاريخ: {s['banned_at'] or '—'}")


async def sreview_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "students")):
        return
    s = student_by_id(int(qry.data.split(":")[1]))
    if not s:
        return
    q("UPDATE students SET account_state='review' WHERE id=?", (s["id"],))
    alog(qry.from_user.id, "account_review", f"student:{s['id']}", s["full_name"])
    await qry.message.reply_text(f"🛡 وُضع حساب {s['full_name']} قيد المراجعة (وظائفه تتطلب حساباً نشطاً).")


async def stupay_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "students")):
        return
    s = student_by_id(int(qry.data.split(":")[1]))
    if not s:
        return
    rows = q("""SELECT * FROM payment_requests WHERE telegram_id=? ORDER BY id DESC LIMIT 15""",
             (s["telegram_id"],), "all")
    lines = [f"💳 سجل مدفوعات {s['full_name']}:", ""]
    slabel = {"approved": "معتمدة ✅", "pending": "قيد المراجعة ⏳", "rejected": "مرفوضة ❌",
              "awaiting_proof": "بانتظار الإثبات 📤", "cancelled": "ملغاة"}
    for r in rows:
        lines.append(f"#{r['id']} | {r['kind']} | {fmt_amt(r['pay_amount'] or r['amount'])} "
                     f"{r['pay_currency'] or ''} | {slabel.get(r['status'], r['status'])}"
                     f"{' | استرداد' if r['refund_status'] == 'refunded' else ''} | {r['created_at']}")
    n_ref = q("SELECT COUNT(*) AS c FROM refunds WHERE telegram_id=?", (s["telegram_id"],), "one")["c"]
    lines.append(f"\n💸 استردادات: {n_ref}")
    await swap(qry, "\n".join(lines) if rows else "لا توجد عمليات.")


async def admin_auditlog(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not (is_admin(update.effective_user.id) or can(update.effective_user.id, "audit")):
        await update.message.reply_text("⛔ ليس لديك صلاحية.")
        return
    rows = q("SELECT * FROM admin_log ORDER BY id DESC LIMIT 20", fetch="all")
    n = q("SELECT COUNT(*) AS c FROM admin_log", fetch="one")["c"]
    lines = [f"🧾 سجل العمليات الإدارية ({n} عملية — آخر 20):", ""]
    kb = []
    if n > 20:
        kb.append([InlineKeyboardButton("⬇️ عرض 30 سابقة", style="primary", callback_data=f"auditmore:{rows[-1]['id']}")])
    for r in rows:
        who = student_by_id(r["admin_id"])
        lines.append(f"[{r['created_at']}] {r['action']} — {who['full_name'] if who else r['admin_id']}"
                     f" — {r['target']}" + (f" — {r['details']}" if r["details"] else ""))
    await lux_screen(update, "\n".join(lines) if rows else "السجل فارغ بعد.",
                     kb=InlineKeyboardMarkup(kb) if kb else None)


async def audit_more_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "audit")):
        return
    before = int(qry.data.split(":")[1])
    rows = q("SELECT * FROM admin_log WHERE id<? ORDER BY id DESC LIMIT 30", (before,), "all")
    lines = ["🧾 عمليات سابقة:", ""]
    for r in rows:
        who = student_by_id(r["admin_id"])
        lines.append(f"[{r['created_at']}] {r['action']} — {who['full_name'] if who else r['admin_id']}"
                     f" — {r['target']}" + (f" — {r['details']}" if r["details"] else ""))
    kb = []
    if rows and rows[-1]["id"] > 1:
        kb.append([InlineKeyboardButton("⬇️ عرض 30 سابقة", style="primary", callback_data=f"auditmore:{rows[-1]['id']}")])
    await swap(qry, "\n".join(lines) if rows else "لا مزيد.",
               InlineKeyboardMarkup(kb) if kb else None)


async def ntlog_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    rows = q("SELECT * FROM notifications ORDER BY id DESC LIMIT 25", fetch="all")
    n_fail = q("SELECT COUNT(*) AS c FROM notifications WHERE status='failed'", fetch="one")["c"]
    lines = [f"🔔 سجل الإشعارات (فاشلة: {n_fail}) — آخر 25:", ""]
    for r in rows:
        mark = "✅" if r["status"] == "sent" else "⚠️"
        to = r["telegram_id"] or "بث"
        lines.append(f"{mark} [{r['created_at']}] ← {to} ({r['kind']}): {r['text'][:60]}")
    await swap(qry, "\n".join(lines) if rows else "لا إشعارات مسجلة بعد.")


# ------------------------- المدربون: إضافة بالـ ID والنسبة -------------------------
async def insadd_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    context.user_data["ps:ins_add"] = True
    await qry.message.reply_text("🧑‍🏫 أرسل معرف تيليجرام (Telegram ID) للطالب المراد ترقيته مدرباً:")


async def ps_ins_add(update, context, _payload):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:ins_add", None)
    if not is_admin(update.effective_user.id):
        return
    try:
        uid = int(text)
    except ValueError:
        await update.message.reply_text("أرسل معرفاً رقمياً صحيحاً.")
        return
    s = get_student(uid)
    if not s:
        await update.message.reply_text("لا يوجد طالب مسجل بهذا المعرف.")
        return
    if s["role"] == "instructor":
        await update.message.reply_text(f"{s['full_name']} مدرب أصلاً.")
        return
    await show_instructor_agreement(update, context, s)


async def insagree_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    s = student_by_id(int(qry.data.split(":")[1]))
    if not s:
        return
    await show_instructor_agreement(update, context, s)


async def insok_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    _, sid, pct_raw = qry.data.split(":")
    try:
        pct = float(pct_raw)
        if not (0 <= pct <= 90):
            raise ValueError
    except ValueError:
        pct = float(get_setting("instructor_share", "50"))
    s = promote_to_instructor(int(sid), qry.from_user.id, pct)
    if not s:
        return
    await qry.message.reply_text(
        f"✅ أصبح {s['full_name']} مدرباً معتمداً بنسبة {fmt_amt(pct)}% (سُجلت الاتفاقية في سجل العمليات، ومُحي سجل حسابه كطالب بالكامل).")
    # V14.5.0: زر «🚀 ابدأ كمدرب» يظهر فوراً بعد الاعتماد — بوابة الدخول للوحة المدرب
    kb_start = InlineKeyboardMarkup(
        [[InlineKeyboardButton("🚀 ابدأ كمدرب", style="success", callback_data="gostart")]])
    await notify(context.bot, s["telegram_id"], elite_card(
        "🎉 أصبحت مدرباً معتمداً",
        "بوابة المدربين — أكاديمية لمحة التعليمية",
        [elite_stat("نسبة الاتفاقية", f"{fmt_amt(pct)}%", "٪"),
         elite_stat("لوحتك", "🧑‍🏫 لوحة المدرب", "◆"),
         elite_stat("حسابك", "مدرب بالكامل الآن", "✨")],
        ["✦ تم تجهيز حسابك وفتح لوحة المدرب الخاصة بك فوراً.",
         "✦ اضغط الزر أدناه للبدء — أنشئ دورتك الأولى عبر «✨ دورة جديدة»."],
        "أكاديمية لمحة التعليمية • بوابة المدربين", icon="🎓", footer_icon="👑"), kb_start)


async def gostart_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """🚀 بوابة «ابدأ كمدرب» (V14.5.0): تظهر فور اعتماد الطالب مدرباً.
    تفتح لوحة المدرب الملكية وتستبدل لوحة المفاتيح فوراً — لا يعود له أي واجهة طالب."""
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    if role_of(uid) != "instructor":
        await qry.answer("هذه البوابة لحسابات المدربين المعتمدين", show_alert=True)
        return
    clear_pseudo(context)
    s = get_student(uid)
    mine = _teachable_courses(uid)
    n_pub = sum(1 for c in mine if c["is_published"] and c["approval"] == "approved")
    card = elite_card(
        "أهلاً بك في بوابة المدربين",
        f"🧑‍🏫 {s['full_name'] if s else 'حسابك'} — حسابك جاهز للتعليم",
        [elite_stat("برامجك", len(mine), "📚"),
         elite_stat("منشورة", n_pub, "📢"),
         elite_stat("خطوتك الأولى", "«✨ دورة جديدة»", "✨")],
        ["✦ أنشئ دورتك عبر «✨ دورة جديدة» وستُنشر بعد اعتماد الإدارة.",
         "✦ أضف الدروس والواجبات والاختبارات وأدر طلابك بالكامل من لوحتك.",
         "✦ حسابك الآن حساب مدرب بالكامل — واجهات الطالب لم تعد متاحة."],
        "أكاديمية لمحة التعليمية • بوابة المدربين", icon="🚀", footer_icon="👑")
    await send_branded_panel(qry.message, card, INSTRUCTOR_KB)


async def insrate_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    sid = int(qry.data.split(":")[1])
    s = student_by_id(sid)
    if not s:
        return
    context.user_data["ps:ins_rate"] = sid
    await qry.message.reply_text(
        f"٪ أرسل نسبة المدرب الجديدة لـ {s['full_name']} (0-90):\n"
        f"الحالية: {fmt_amt(s['commission_percent']) if s['commission_percent'] is not None else get_setting('instructor_share', '50') + ' (عامة)'}%")


async def ps_ins_rate(update, context, sid):
    text = (update.message.text or "").strip().replace(",", ".")
    context.user_data.pop("ps:ins_rate", None)
    if not is_admin(update.effective_user.id):
        return
    try:
        pct = float(text)
        if not (0 <= pct <= 90):
            raise ValueError
    except ValueError:
        await update.message.reply_text("نسبة غير صحيحة (0-90). أعد من «🎓 المدربون».")
        return
    s = student_by_id(sid)
    if not s:
        return
    if s["role"] == "instructor":
        q("UPDATE students SET commission_percent=? WHERE id=?", (pct, sid))
        alog(update.effective_user.id, "instructor_rate", f"student:{sid}", f"{pct}%")
        await update.message.reply_text(f"✅ صارت نسبة {s['full_name']}: {fmt_amt(pct)}%")
        await notify(context.bot, s["telegram_id"],
                     f"⚙️ حدّثت الإدارة نسبتك الاتفاقية إلى {fmt_amt(pct)}% من مبيعات دوراتك.")
    else:
        # جزء من تدفق الترقية: احفظ النسبة ثم أكمل الموافقة
        context.user_data["ps:ins_rate_pending"] = {"sid": sid, "pct": pct}
        await update.message.reply_text(
            f"سُجلت النسبة {fmt_amt(pct)}%. أرسل «موافق» لإتمام الترقية بهذه النسبة، أو «إلغاء»:")


async def insdown_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    sid = int(qry.data.split(":")[1])
    s = student_by_id(sid)
    if not s or s["role"] != "instructor":
        return
    q("UPDATE students SET role='student', commission_percent=NULL WHERE id=?", (sid,))
    alog(qry.from_user.id, "instructor_demote", f"student:{sid}", s["full_name"])
    await qry.message.reply_text(f"⬇️ أُعيد {s['full_name']} طالباً (دوراته تبقى محفوظة بلا مدرب نشط).")
    await notify(context.bot, s["telegram_id"], "ℹ️ أوقفت الإدارة لوحتك كمدرب. تواصل مع الدعم لأي استفسار.")


# ------------------------- تعديل الدورة: حقول ومقاعد ونافذة وأرشفة -------------------------
CEDIT_LABELS = {"title": "العنوان الجديد", "description": "الوصف الجديد", "goals": "أهداف الدورة (سطر لكل هدف)"}


async def cedit_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "courses")):
        return
    _, cid, field = qry.data.split(":")
    course = course_by_id(int(cid))
    if not course or field not in CEDIT_LABELS:
        return
    context.user_data["ps:cedit"] = {"cid": int(cid), "field": field}
    await qry.message.reply_text(f"✏️ أرسل {CEDIT_LABELS[field]} لدورة «{course['title']}» (أو «إلغاء»):")


async def ps_cedit(update, context, payload):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:cedit", None)
    if text in CANCEL_WORDS:
        await update.message.reply_text("أُلغي التعديل.")
        return
    cid, field = payload["cid"], payload["field"]
    col = {"title": "title", "description": "description", "goals": "goals"}.get(field)
    if not col:
        return
    q(f"UPDATE courses SET {col}=? WHERE id=?", (text[:3000], cid))
    alog(update.effective_user.id, "course_edit", f"course:{cid}", f"{field} تحديث")
    course = course_by_id(cid)
    await update.message.reply_text(f"✅ حُدّث {CEDIT_LABELS.get(field, field)} لدورة «{course['title']}».")


async def cseats_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "courses")):
        return
    cid = int(qry.data.split(":")[1])
    context.user_data["ps:seats"] = cid
    course = course_by_id(cid)
    await qry.message.reply_text(
        f"👥 أرسل عدد مقاعد دورة «{course['title']}» (رقم، أو 0 لعدم التحديد):\n"
        f"الحالي: {course['seats'] or 0}")


async def ps_seats(update, context, cid):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:seats", None)
    try:
        seats = int(text)
        if seats < 0 or seats > 100000:
            raise ValueError
    except ValueError:
        await update.message.reply_text("رقم غير صحيح. أعد من بطاقة الدورة.")
        return
    q("UPDATE courses SET seats=? WHERE id=?", (seats, cid))
    alog(update.effective_user.id, "course_seats", f"course:{cid}", f"{seats}")
    await update.message.reply_text(f"✅ المقاعد: {'غير محددة' if not seats else seats}")


async def cregw_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "courses")):
        return
    cid = int(qry.data.split(":")[1])
    context.user_data["ps:regw"] = cid
    course = course_by_id(cid)
    await qry.message.reply_text(
        f"🗓 نافذة التسجيل لـ «{course['title']}»\n"
        "أرسل: تاريخ البداية,تاريخ النهاية بصيغة YYYY-MM-DD,YYYY-MM-DD\n"
        "أو أرسل «-» لإلغاء التحديد (التسجيل مفتوح دائماً):\n"
        f"الحالي: {course['reg_from'] or '—'} ← {course['reg_to'] or '—'}")


async def ps_regw(update, context, cid):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:regw", None)
    if text in CANCEL_WORDS:
        await update.message.reply_text("أُلغي التعديل.")
        return
    if text == "-":
        q("UPDATE courses SET reg_from='', reg_to='' WHERE id=?", (cid,))
        alog(update.effective_user.id, "course_regwindow", f"course:{cid}", "مسح")
        await update.message.reply_text("✅ فُتح التسجيل دائماً (بلا نافذة).")
        return
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 2:
        await update.message.reply_text("صيغة غير صحيحة. أعد من بطاقة الدورة.")
        return
    try:
        datetime.strptime(parts[0], "%Y-%m-%d")
        datetime.strptime(parts[1], "%Y-%m-%d")
    except ValueError:
        await update.message.reply_text("تواريخ غير صحيحة (YYYY-MM-DD). أعد من بطاقة الدورة.")
        return
    q("UPDATE courses SET reg_from=?, reg_to=? WHERE id=?", (parts[0], parts[1], cid))
    alog(update.effective_user.id, "course_regwindow", f"course:{cid}", f"{parts[0]} → {parts[1]}")
    await update.message.reply_text(f"✅ نافذة التسجيل: من {parts[0]} إلى {parts[1]}")


async def carch_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "courses")):
        return
    cid = int(qry.data.split(":")[1])
    course = course_by_id(cid)
    if not course:
        return
    new_val = 0 if course["archived"] else 1
    q("UPDATE courses SET archived=?, is_published=? WHERE id=?",
      (new_val, 0 if new_val else course["is_published"], cid))
    alog(qry.from_user.id, "course_archive" if new_val else "course_unarchive", f"course:{cid}",
         course["title"])
    if new_val:
        await qry.message.reply_text(f"🗄 أُرشفت «{course['title']}» — اختفت من الكتالوج، والطلاب المسجلون يحتفظون بوصولهم.")
    else:
        await qry.message.reply_text(f"♻️ أُعيدت «{course['title']}» من الأرشيف (أعد نشرها من زر النشر).")


async def acert_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إصدار شهادات حضور جماعية لمن حقق نسبة الحضور المطلوبة في الدورة."""
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "certs")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    cid = int(qry.data.split(":")[1])
    course = course_by_id(cid)
    if not course:
        return
    n_sessions = q("SELECT COUNT(*) AS c FROM attendance_sessions WHERE course_id=?", (cid,), "one")["c"]
    if not n_sessions:
        await qry.message.reply_text("لا توجد جلسات حضور في هذه الدورة بعد.")
        return
    try:
        min_pct = float(get_setting("attendance_cert_min", "70"))
    except ValueError:
        min_pct = 70
    rows = q("""SELECT student_id, COUNT(*) AS n FROM attendance WHERE course_id=?
             GROUP BY student_id""", (cid,), "all")
    issued, skipped = [], 0
    for r in rows:
        pct = r["n"] * 100 / n_sessions
        if pct < min_pct:
            skipped += 1
            continue
        s = student_by_id(r["student_id"])
        if not s:
            continue
        cert = issue_certificate(s["id"], cid, grade=round(pct, 1), kind="attendance")
        if cert and not cert["pdf_path"]:
            q("UPDATE certificates SET pdf_path='' WHERE id=?", (cert["id"],))
        issued.append(s["full_name"])
    alog(qry.from_user.id, "certs_attendance", f"course:{cid}",
         f"أُصدرت {len(issued)} — استثني {skipped}")
    lines = [f"🏆 شهادات حضور «{course['title']}»", "",
             f"📊 الجلسات: {n_sessions} | الحد المطلوب: {fmt_amt(min_pct)}%",
             f"✅ أُصدرت/موجودة مسبقاً: {len(issued)}",
             f"⏳ استُثنوا (تحت الحد): {skipped}", ""]
    lines += [f"• {nm}" for nm in issued[:15]]
    await qry.message.reply_text("\n".join(lines))


# ------------------------- الاختبارات: عشوائية/إظهار إجابات/سؤال إضافي -------------------------
async def exsh_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "exams")):
        return
    eid = int(qry.data.split(":")[1])
    e = q("SELECT shuffle, title FROM exams WHERE id=?", (eid,), "one")
    if not e:
        return
    q("UPDATE exams SET shuffle=? WHERE id=?", (0 if e["shuffle"] else 1, eid))
    await qry.message.reply_text(f"🔀 «{e['title']}»: ترتيب الأسئلة {'صار عشوائياً' if not e['shuffle'] else 'عاد ترتيباً ثابتاً'}.")
    await exv_cb(update, context)


async def exsa_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "exams")):
        return
    eid = int(qry.data.split(":")[1])
    e = q("SELECT show_answers, title FROM exams WHERE id=?", (eid,), "one")
    if not e:
        return
    q("UPDATE exams SET show_answers=? WHERE id=?", (0 if e["show_answers"] else 1, eid))
    await qry.message.reply_text(
        f"👁 «{e['title']}»: مراجعة إجابات الطالب بعد التسليم {'تظهر الآن (دون كشف الإجابات الصحيحة أبداً)' if not e['show_answers'] else 'أُخفيت الآن'}.")
    await exv_cb(update, context)


async def exaq_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "exams")):
        return
    eid = int(qry.data.split(":")[1])
    context.user_data["ps:exq"] = {"eid": eid, "stage": 1}
    await qry.message.reply_text("➕ سؤال جديد: أرسل نوعه (mcq لاختيار متعدد / tf لصح وخطأ):")


async def ps_exq(update, context, payload):
    text = (update.message.text or "").strip()
    ud = context.user_data
    eid = payload["eid"]
    if payload["stage"] == 1:
        if text not in ("mcq", "tf"):
            await update.message.reply_text("أرسل mcq أو tf:")
            return
        ud["ps:exq"] = {"eid": eid, "stage": 2, "qtype": text}
        await update.message.reply_text("اكتب نص السؤال:")
        return
    if payload["stage"] == 2:
        if len(text) < 3:
            await update.message.reply_text("اكتب نصاً أوضح للسؤال:")
            return
        ud["ps:exq"] = {"eid": eid, "stage": 3, "qtype": payload["qtype"], "qtext": text}
        if payload["qtype"] == "tf":
            await update.message.reply_text("أرسل رقم الإجابة الصحيحة: 1 للصح أو 2 للخطأ:")
        else:
            await update.message.reply_text("أرسل الخيارات سطراً لكل خيار (2-6 أسطر):")
        return
    if payload["stage"] == 3:
        if payload["qtype"] == "tf":
            if text not in ("1", "2"):
                await update.message.reply_text("أرسل 1 (صح) أو 2 (خطأ):")
                return
            opts = ["صح", "خطأ"]
            correct = int(text) - 1
        else:
            opts = [o.strip() for o in text.splitlines() if o.strip()]
            if len(opts) < 2:
                await update.message.reply_text("أرسل خيارين على الأقل، سطراً لكل خيار:")
                return
            opts = opts[:6]
            correct = 0
            ud["ps:exq"] = {"eid": eid, "stage": 4, "qtype": "mcq", "qtext": payload["qtext"],
                            "opts": "\n".join(opts)}
            await update.message.reply_text("أرسل رقم الخيار الصحيح (1-" + str(len(opts)) + "):")
            return
        _save_q_state = _save_question(eid, payload["qtype"], payload["qtext"], "\n".join(opts), correct)
        ud.pop("ps:exq", None)
        if _save_q_state == "dup":
            await update.message.reply_text("⚠️ هذا السؤال موجود في الاختبار مسبقاً — لم يُكرّر.")
        else:
            await update.message.reply_text("✅ أُضيف السؤال للاختبار.")
        return
    if payload["stage"] == 4:
        if not text.isdigit() or not (1 <= int(text) <= len(payload["opts"].splitlines())):
            await update.message.reply_text("أرسل رقم الخيار الصحيح من القائمة:")
            return
        _save_q_state = _save_question(eid, "mcq", payload["qtext"], payload["opts"], int(text) - 1)
        ud.pop("ps:exq", None)
        if _save_q_state == "dup":
            await update.message.reply_text("⚠️ هذا السؤال موجود في الاختبار مسبقاً — لم يُكرّر.")
        else:
            await update.message.reply_text("✅ أُضيف السؤال للاختبار.")


def _save_question(eid, qtype, qtext, opts, correct):
    """إدراج سؤال جديد مع منع التكرار الحرفي (V14.8.0) — يعيد "ok" أو "dup"."""
    norm = " ".join(str(qtext or "").split()).lower()
    if norm:
        dup = q("SELECT 1 FROM exam_questions WHERE exam_id=? AND LOWER(TRIM(question))=?",
                (eid, norm), "one")
        if dup:
            return "dup"
    pos = q("SELECT COALESCE(MAX(position),0)+1 AS p FROM exam_questions WHERE exam_id=?",
            (eid,), "one")["p"]
    q("""INSERT INTO exam_questions(exam_id,qtype,question,options,correct,position)
        VALUES(?,?,?,?,?,?)""", (eid, qtype, qtext[:1000], opts[:600], correct, pos))
    return "ok"


# ------------------------- الكوبونات -------------------------
async def pmn_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    mid = int(qry.data.split(":")[1])
    m = q("SELECT method_name FROM payment_methods WHERE id=?", (mid,), "one")
    if not m:
        return
    context.user_data["ps:pm_name"] = mid
    await qry.message.reply_text(f"🏷 أرسل الاسم الجديد لوسيلة «{m['method_name']}» (أو «إلغاء»):")


async def ps_pm_name(update, context, mid):
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:pm_name", None)
    if text in CANCEL_WORDS:
        await update.message.reply_text("أُلغي التعديل.")
        return
    if len(text) < 2:
        await update.message.reply_text("اسم قصير جداً.")
        return
    q("UPDATE payment_methods SET method_name=?, updated_at=? WHERE id=?", (text[:100], now(), mid))
    alog(update.effective_user.id, "method_rename", f"method:{mid}", text[:60])
    await update.message.reply_text(f"✅ صار اسم الوسيلة: {text[:100]}")


# ------------------------- V15.1.0: تعديل حقول الوسيلة المنفصلة -------------------------
PM_FIELD_META = {
    "account_holder": ("pmh:", "اسم صاحب الحساب", "👤",
                       "أرسل الاسم الجديد لصاحب الحساب/المحفظة كما هو مسجل لدى المزود:"),
    "account_number": ("pmnum:", "رقم الحساب", "🔢",
                       "أرسل رقم الحساب أو رقم الهاتف (المحفظة) أو عنوان الشبكة الجديد:"),
    "network": ("pmnet:", "الشبكة", "🌐",
                "أرسل اسم الشبكة الجديد (مثال: وسترن يونيون، أو TRC20):"),
}


async def pmfield_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """طلب تعديل حقل منفصل واحد من حقول الوسيلة الفاخرة (صاحب/رقم/شبكة)."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    key, _, mid = qry.data.rpartition(":")  # "pmh:5" → ("pmh", ":", "5")
    field = {"pmh": "account_holder", "pmnum": "account_number",
             "pmnet": "network"}.get(key)
    if not field or not mid.isdigit():
        return
    meta = PM_FIELD_META[field]
    label, icon, hint = meta[1], meta[2], meta[3]
    m = q("SELECT method_name FROM payment_methods WHERE id=?", (int(mid),), "one")
    if not m:
        await qry.message.reply_text("الوسيلة غير موجودة.")
        return
    context.user_data["ps:pm_field"] = {"mid": int(mid), "field": field}
    await qry.message.reply_text(
        f"{icon} تعديل {label} لوسيلة «{m['method_name']}»\n\n{hint}\n"
        "أرسل «مسح» لإفراغ الحقل، أو «إلغاء»:")


async def ps_pm_field(update, context, payload):
    """حفظ الحقل المنفصل المعدَّل (اسم العمود من قاموس مغلق — لا تلوين إدخال المستخدم)."""
    msg = update.message
    text = (msg.text or "").strip()
    if not _ps_expect(payload, "mid", "field") or payload["field"] not in PM_FIELD_META:
        context.user_data.pop("ps:pm_field", None)
        await msg.reply_text("↩️ أُلغيت عملية قديمة معلّقة. ابدأ من إعدادات الوسيلة من جديد.")
        return
    if not is_admin(update.effective_user.id):
        context.user_data.pop("ps:pm_field", None)
        return
    context.user_data.pop("ps:pm_field", None)
    if text in CANCEL_WORDS:
        await msg.reply_text("أُلغي التعديل.")
        return
    val = "" if text == "مسح" else text[:200]
    field = payload["field"]
    label = PM_FIELD_META[field][1]
    q(f"UPDATE payment_methods SET {field}=?, updated_at=? WHERE id=?",
      (val, now(), int(payload["mid"])))
    alog(update.effective_user.id, f"method_{field}", f"method:{payload['mid']}", val[:60])
    shown = val if val else "(فُرغ الحقل)"
    card = elite_card("تم تحديث بيانات الوسيلة", f"{label} الجديد محفوظ فوراً",
        [elite_stat(label, shown, PM_FIELD_META[field][2])],
        ["✦ افتح الوسيلة من «⚙️ إعدادات الدفع» لمراجعة البطاقة النهائية كما سيراها الطالب."],
        "أكاديمية لمحة التعليمية • وسائل الدفع", icon="✅")
    try:
        await msg.reply_text(card, parse_mode=ParseMode.HTML)
    except Exception:
        await msg.reply_text(_strip_html_tags(str(card)))


async def admin_coupons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not (is_admin(update.effective_user.id) or can(update.effective_user.id, "coupons")):
        await update.message.reply_text("⛔ ليس لديك صلاحية.")
        return
    rows = q("SELECT * FROM coupons ORDER BY id DESC LIMIT 15", fetch="all")
    lines = ["🎟 كوبونات الخصم", ""]
    kb = [[InlineKeyboardButton("➕ كوبون جديد", style="primary", callback_data="cpnew")]]
    for r in rows:
        state = "🟢" if r["active"] else "⚪"
        uses = f"{r['used_count']}/{r['max_uses']}" if r["max_uses"] else str(r["used_count"])
        lines.append(f"{state} {r['code']} — خصم {fmt_amt(r['percent'])}% — استُخدم {uses}"
                     + (f" — ينتهي {r['expires_at'][:10]}" if r["expires_at"] else ""))
        kb.append([InlineKeyboardButton(f"{'⚪ تعطيل' if r['active'] else '🟢 تفعيل'} {r['code'][:12]}",
                                        callback_data=f"cptog:{r['id']}"),
                   InlineKeyboardButton("🗑", style="danger", callback_data=f"cpdel:{r['id']}")])
    await lux_screen(update, "\n".join(lines) if rows else "لا توجد كوبونات بعد.",
                     kb=InlineKeyboardMarkup(kb))


async def coupons_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    await admin_coupons(update, context)


async def coupon_new_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "coupons")):
        return
    context.user_data["ps:coupon_new"] = {"stage": 1}
    await qry.message.reply_text(
        "🎟 كوبون جديد: أرسل الكود (أحرف إنجليزية وأرقام)، أو أرسل «تلقائي» لتوليده:")


async def ps_coupon_new(update, context, payload):
    if not _ps_expect(payload, "stage"):
        context.user_data.pop("ps:coupon_new", None)
        await update.message.reply_text("↩️ أُلغيت جلسة إنشاء كوبون قديمة معلّقة — ابدأ من «🎟 كوبون جديد».")
        return
    text = (update.message.text or "").strip().upper()
    ud = context.user_data
    if payload["stage"] == 1:
        if text == "تلقائي" or text == "AUTO":
            code = "CP" + "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=6))
        else:
            code = re.sub(r"[^A-Z0-9]", "", text)
            if len(code) < 3:
                await update.message.reply_text("كود غير صالح (3 أحرف إنجليزية/أرقام على الأقل):")
                return
            if q("SELECT 1 FROM coupons WHERE code=?", (code,), "one"):
                await update.message.reply_text("هذا الكود مستخدم، أرسل كوداً آخر:")
                return
        ud["ps:coupon_new"] = {"stage": 2, "code": code}
        await update.message.reply_text(f"الكود: {code}\nأرسل نسبة الخصم (1-90):")
        return
    if payload["stage"] == 2:
        try:
            pct = float(text.replace(",", "."))
            if not (1 <= pct <= 90):
                raise ValueError
        except ValueError:
            await update.message.reply_text("نسبة غير صحيحة (1-90):")
            return
        ud["ps:coupon_new"] = {"stage": 3, "code": payload["code"], "percent": pct}
        await update.message.reply_text("أرسل أقصى عدد استخدامات (أرقام، أو 0 لغير محدود):")
        return
    if payload["stage"] == 3:
        try:
            max_uses = int(text)
            if max_uses < 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("أرسل رقماً صحيحاً (أو 0):")
            return
        ud["ps:coupon_new"] = {"stage": 4, "code": payload["code"], "percent": payload["percent"],
                               "max_uses": max_uses}
        await update.message.reply_text("أرسل تاريخ انتهاء الصلاحية YYYY-MM-DD، أو «-» لبدون انتهاء:")
        return
    ud.pop("ps:coupon_new", None)
    expires = ""
    if text != "-":
        try:
            datetime.strptime(text, "%Y-%m-%d")
            expires = text + " 23:59"
        except ValueError:
            await update.message.reply_text("تاريخ غير صحيح — أُنشئ الكوبون بدون انتهاء.")
    q("""INSERT INTO coupons(code,percent,max_uses,expires_at,active,created_at)
        VALUES(?,?,?,?,1,?)""", (payload["code"], payload["percent"], payload["max_uses"], expires, now()))
    alog(update.effective_user.id, "coupon_create", payload["code"],
         f"{payload['percent']}% — حد {payload['max_uses']}")
    await update.message.reply_text(f"✅ أُنشئ كوبون {payload['code']} (خصم {fmt_amt(payload['percent'])}%).")


async def coupon_toggle_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "coupons")):
        return
    cid = int(qry.data.split(":")[1])
    c = q("SELECT active, code FROM coupons WHERE id=?", (cid,), "one")
    if not c:
        return
    q("UPDATE coupons SET active=? WHERE id=?", (0 if c["active"] else 1, cid))
    await qry.message.reply_text(f"{'⚪ عُطّل' if c['active'] else '🟢 فُعّل'} كوبون {c['code']}.")


async def coupon_del_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "coupons")):
        return
    # V15.0.0 — تأكيد ثنائي: كان الحذف فورياً بضغطة واحدة خلافاً لنمط القصر
    cid_ = int(qry.data.split(":")[1])
    r = q("SELECT code FROM coupons WHERE id=?", (cid_,), "one")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("⚠️ نعم احذف الكوبون", style="danger", callback_data=f"cpdel2:{cid_}")],
                               [InlineKeyboardButton("🔙 تراجع", style="primary", callback_data="coupon")]])
    await qry.message.reply_text(
        elite_card("تأكيد حذف كوبون", "الحذف نهائي ويتوقف استخدامه فوراً",
                   [elite_stat("الكود", (r["code"] if r else str(cid_)), "🎟")],
                   ["✦ طلبات الخصم القائمة تبقى بحالاتها دون تغيير."],
                   "أكاديمية لمحة التعليمية • استوديو الكوبونات", icon="🗑"),
        parse_mode=ParseMode.HTML, reply_markup=kb)


async def coupon_del2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "coupons")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    q("DELETE FROM coupons WHERE id=?", (int(qry.data.split(":")[1]),))
    await qry.message.reply_text("🗑 حُذف الكوبون نهائياً.")


async def coupon_start_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    cid = int(qry.data.split(":")[1])
    context.user_data["ps:coupon"] = {"cid": cid}
    await qry.message.reply_text("🎟 أرسل كود الكوبون (أو «إلغاء»):")


async def ps_coupon(update, context, payload):
    text = (update.message.text or "").strip().upper()
    context.user_data.pop("ps:coupon", None)
    if text in CANCEL_WORDS:
        await update.message.reply_text("أُلغي إدخال الكوبون.")
        return
    ok, msg = coupon_validate(text)
    if not ok:
        await update.message.reply_text(f"⚠️ {msg}\nيمكنك المتابعة بدون كوبون.")
        return
    c = q("SELECT * FROM coupons WHERE code=?", (text,), "one")
    context.user_data["coupon"] = {"code": c["code"], "percent": c["percent"], "cid": payload["cid"],
                                   "target": payload["cid"], "is_sub": False}
    await update.message.reply_text(
        f"✅ كوبون {c['code']} جاهز (خصم {fmt_amt(c['percent'])}%).\n"
        "اختر وسيلة الدفع من بطاقة الدورة وسيُطبق الخصم في ملخص الطلب.")


# ------------------------- الاستردادات -------------------------
async def refunds_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "payments")):
        return
    rows = q("""SELECT r.*, s.full_name FROM payment_requests r
             LEFT JOIN students s ON s.telegram_id=r.telegram_id
             WHERE r.status='approved' ORDER BY r.reviewed_at DESC LIMIT 12""", fetch="all")
    lines = ["💸 الاستردادات", "", "اختر عملية معتمدة لبدء استرداد (المبلغ كاملاً افتراضياً):", ""]
    kb = []
    n_done = q("SELECT COUNT(*) AS c FROM payment_requests WHERE refund_status='refunded'", fetch="one")["c"]
    for r in rows:
        if r["refund_status"] == "refunded":
            continue
        lines.append(f"#{r['id']} | {fmt_amt(r['pay_amount'] or r['amount'])} {r['pay_currency'] or ''} "
                     f"| 👤 {r['full_name'] or r['telegram_id']} | {r['reviewed_at']}")
        kb.append([InlineKeyboardButton(f"💸 استرداد #{r['id']}", style="danger", callback_data=f"refstart:{r['id']}")])
    lines.append(f"\n✅ عمليات مستردة سابقاً: {n_done}")
    await swap(qry, "\n".join(lines) if kb else "لا توجد عمليات معتمدة قابلة للاسترداد الآن.")


async def refund_start_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "payments")):
        return
    rid = int(qry.data.split(":")[1])
    req = q("SELECT * FROM payment_requests WHERE id=?", (rid,), "one")
    if not req or req["status"] != "approved" or req["refund_status"] == "refunded":
        await qry.answer("غير قابلة للاسترداد", show_alert=True)
        return
    context.user_data["ps:refund"] = {"rid": rid, "stage": 1}
    await qry.message.reply_text(
        f"💸 استرداد الطلب #{rid} ({fmt_amt(req['pay_amount'] or req['amount'])} {req['pay_currency'] or ''})\n"
        "أرسل سبب الاسترداد (يُسجل ويُبلغ للطالب):")


async def ps_refund(update, context, payload):
    text = (update.message.text or "").strip()
    ud = context.user_data
    if not _ps_expect(payload, "rid", "stage"):
        ud.pop("ps:refund", None)
        await update.message.reply_text("↩️ أُلغيت عملية استرداد قديمة معلّقة — ابدأ من طلب الدفع من جديد.")
        return
    rid = payload["rid"]
    if payload["stage"] == 1:
        if len(text) < 2:
            await update.message.reply_text("اكتب سبباً واضحاً:")
            return
        req = q("SELECT * FROM payment_requests WHERE id=?", (rid,), "one")
        if not req:
            ud.pop("ps:refund", None)
            return
        amt = req["pay_amount"] or req["amount"]
        cur = req["pay_currency"] or pricing_currency()
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"⚠️ تأكيد استرداد {fmt_amt(amt)} {cur} + إلغاء الالتحاق", style="danger",
                                  callback_data=f"refok:{rid}:1")],
            [InlineKeyboardButton(f"⚠️ استرداد فقط دون إلغاء الالتحاق", style="danger", callback_data=f"refok:{rid}:0")],
            [InlineKeyboardButton("❌ تراجع", style="primary", callback_data=f"refno:{rid}")]])
        ud.pop("ps:refund", None)
        await update.message.reply_text(
            f"تأكيد الاسترداد:\nالطلب #{rid} — {fmt_amt(amt)} {cur}\nالسبب: {text}", reply_markup=kb)
        ud["ps:refund_reason"] = {rid: text[:400]}


async def refund_ok_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "payments")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    _, rid_raw, drop = qry.data.split(":")
    rid, drop = int(rid_raw), drop == "1"
    req = q("SELECT * FROM payment_requests WHERE id=?", (rid,), "one")
    if not req or req["status"] != "approved" or req["refund_status"] == "refunded":
        await qry.answer("مراجَع مسبقاً", show_alert=True)
        return
    reason_map = context.user_data.pop("ps:refund_reason", {}) or {}
    reason = reason_map.get(rid, "—")
    amt = req["pay_amount"] or req["amount"]
    cur = req["pay_currency"] or pricing_currency()
    buyer = get_student(req["telegram_id"])
    # ─── معاملة واحدة ذرّية: الطلب + سجل الاسترداد + عكس المستحق + إلغاء الالتحاق ───
    with tx() as con:
        con.execute("""UPDATE payment_requests SET refund_status='refunded', refunded_at=?, refunded_by=? WHERE id=?""",
                    (now(), qry.from_user.id, rid))
        con.execute("""INSERT INTO refunds(request_id,telegram_id,amount,currency,reason,status,decided_by,created_at,decided_at)
            VALUES(?,?,?,?,?,'approved',?,?,?)""",
                    (rid, req["telegram_id"], amt, cur, reason, qry.from_user.id, now(), now()))
        finance_log("refund_out", amt, cur, "payment", rid, f"استرداد طلب {rid} — {reason[:80]}", con=con)
        # خصم مستحق المدرب إن وُجد (عكس القيد) بأرضية صفرية: لا يصير الرصيد المتاح سالباً
        course = course_by_id(req["course_id"]) if req["kind"] == "course" else None
        if course and course["instructor_id"]:
            ins_row = student_by_id(course["instructor_id"])
            share = float(ins_row["commission_percent"]) if ins_row and ins_row["commission_percent"] is not None \
                else float(get_setting("instructor_share", "50"))
            rate, in_pricing = convert(amt, cur, pricing_currency())
            base = in_pricing if in_pricing is not None else amt
            due_back = round(base * share / 100, 2)
            if due_back:
                avail_row = con.execute("""SELECT COALESCE(SUM(amount),0) FROM wallet_tx
                    WHERE student_id=? AND status='available' AND kind IN ('reward','due','adjust')""",
                                        (course["instructor_id"],)).fetchone()
                held_row = con.execute("""SELECT COALESCE(SUM(amount),0) FROM wallet_tx
                    WHERE student_id=? AND kind='withdrawal' AND status IN ('paid','requested')""",
                                       (course["instructor_id"],)).fetchone()
                available = round(float(avail_row[0] if avail_row else 0) - float(held_row[0] if held_row else 0), 2)
                apply_back = min(due_back, max(0.0, available))
                if apply_back > 0:
                    wallet_add(course["instructor_id"], "adjust", -apply_back, "available",
                               note=f"عكس مستحق بسبب استرداد الطلب #{rid}", ref=f"refund:{rid}", con=con)
                    finance_log("instructor_due_reverse", apply_back, pricing_currency(), "refund", rid,
                                f"مدرب {course['instructor_id']}", con=con)
        if drop and req["kind"] == "course" and buyer:
            con.execute("UPDATE enrollments SET status='refunded' WHERE student_id=? AND course_id=?",
                        (buyer["id"], req["course_id"]))
        alog(qry.from_user.id, "refund", f"request:{rid}", f"{fmt_amt(amt)} {cur} — {reason[:100]}")
    alog(qry.from_user.id, "refund", f"request:{rid}", f"{fmt_amt(amt)} {cur} — {reason[:100]}")
    await qry.message.reply_text(f"💸 سُجل الاسترداد للطلب #{rid} ({fmt_amt(amt)} {cur}) وأُبلغ الطالب.")
    buyer = get_student(req["telegram_id"])
    if buyer:
        await notify(context.bot, buyer["telegram_id"],
                     f"ℹ️ اعتُمد استرداد مبلغ {fmt_amt(amt)} {cur} للطلب #{rid}.\n"
                     f"السبب: {reason}\nسيتم تحويل المبلغ عبر نفس وسيلة الدفع قريباً.")


async def refund_no_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    context.user_data.pop("ps:refund_reason", None)
    await qry.message.reply_text("تراجعت — لم يُنفذ أي استرداد.")


# ------------------------- الحظر: حالة شبه محادثة -------------------------
async def ps_ban(update, context, payload):
    text = (update.message.text or "").strip()
    ud = context.user_data
    if not _ps_expect(payload, "sid", "stage"):
        ud.pop("ps:ban", None)
        await update.message.reply_text("↩️ أُلغيت عملية حظر قديمة معلّقة — ابدأ من ملف الطالب من جديد.")
        return
    sid = payload["sid"]
    # إعادة التحقق عند كل خطوة؛ فقد تكون جلسة الحظر قديمة أو تغيّر الحساب.
    target = student_by_id(sid)
    if not target:
        ud.pop("ps:ban", None)
        await update.message.reply_text("تعذر تنفيذ الحظر: الحساب غير موجود.")
        return
    if int(target["telegram_id"]) == int(ADMIN_ID) or (target["role"] or "").strip().lower() == "admin":
        ud.pop("ps:ban", None)
        await update.message.reply_text("⛔ تم رفض العملية: هذا حساب إداري محمي ولا يمكن حظره.")
        return
    if payload["stage"] == 1:
        reason = "" if text == "-" else text[:400]
        ud["ps:ban"] = {"sid": sid, "stage": 2, "reason": reason}
        await update.message.reply_text(
            "⏳ أرسل مدة الإيقاف بالأيام (رقم موجب)، أو أرسل «0» لحظر دائم:")
        return
    ud.pop("ps:ban", None)
    if not (is_admin(update.effective_user.id) or can(update.effective_user.id, "students")):
        return
    try:
        days = int(float(text))
        if days < 0 or days > 3650:
            raise ValueError
    except ValueError:
        await update.message.reply_text("رقم أيام غير صحيح. أعد من ملف الطالب.")
        return
    kind = "banned" if days == 0 else "suspended"
    res = _ban_apply(sid, update.effective_user.id, kind, payload.get("reason", ""), days)
    if not res:
        return
    s, until = res
    until_txt = until if until else "دائم"
    await update.message.reply_text(
        f"{'🚫 حُظر' if kind == 'banned' else '⏸ أُوقف مؤقتاً'} حساب {s['full_name']} حتى {until_txt}.\n"
        "سُجل السبب والمسؤول والتاريخ، وأُبلغ الطالب — ولم يُحذف أي سجل.")
    await notify(context.bot, s["telegram_id"],
                 f"⛔ تم {'حظر' if kind == 'banned' else 'إيقاف'} حسابك في أكاديمية لمحة.\n"
                 f"السبب: {payload.get('reason') or '—'}\n"
                 f"المدة: {'دائمة — تواصل مع الدعم' if kind == 'banned' else f'حتى {until_txt}'}\n"
                 "للاعتراض أو الاستفسار تواصل عبر ☎️ الدعم الفني المباشر.")


# ------------------------- إدارة شهادة واحدة: إلغاء/إعادة إصدار/إرسال -------------------------


async def v12_certificate_auto_toggle_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "certs")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    current = get_setting("v12_auto_approve_certificates", "0") == "1"
    new_value = "0" if current else "1"
    set_setting("v12_auto_approve_certificates", new_value)
    _v12_audit(qry.from_user.id, "certificate_auto_approval_changed", "setting", None)
    await qry.message.reply_text(
        "⚡ الاعتماد التلقائي للشهادات " + ("مُفعّل. ستصدر الشهادة فور تحقق الأهلية دون انتظار مراجعة." if new_value == "1"
                                            else "متوقف. ستصل الطلبات إلى الإدارة للمراجعة اليدوية."))


async def v12_certificate_requests_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "certs")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    rows = q("""SELECT r.*, s.full_name, s.telegram_id FROM certificate_requests r
                JOIN students s ON s.id=r.student_id WHERE r.status='pending'
                ORDER BY r.requested_at ASC LIMIT 30""", fetch="all")
    if not rows:
        await swap(qry, "لا توجد طلبات شهادات معلقة حالياً ✅")
        return
    kb = []
    lines = ["🎓 طلبات الشهادات المعلقة:", ""]
    for r in rows:
        lines.append(f"#{r['id']} — {r['full_name']}\nالدورة: {r['course_title_snapshot']}\nتاريخ الطلب: {r['requested_at']}")
        kb.append([InlineKeyboardButton(f"✅ اعتماد #{r['id']}", style="success", callback_data=f"v12cert:{r['id']}:ok"),
                   InlineKeyboardButton(f"❌ رفض #{r['id']}", style="danger", callback_data=f"v12cert:{r['id']}:no")])
    await swap(qry, "\n\n".join(lines), InlineKeyboardMarkup(kb))


async def v12_certificate_review_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    actor = qry.from_user.id
    if not (is_admin(actor) or can(actor, "certs")):
        await qry.answer("لا تملك صلاحية مراجعة الشهادات", show_alert=True)
        return
    try:
        _, raw_id, action = qry.data.split(":")
        request_id = int(raw_id)
    except Exception:
        await qry.answer("طلب غير صالح", show_alert=True)
        return
    req = q("SELECT * FROM certificate_requests WHERE id=?", (request_id,), "one")
    if not req or req["status"] != "pending":
        await qry.answer("تمت مراجعة هذا الطلب مسبقاً", show_alert=True)
        return
    if action == "no":
        context.user_data["ps:v12cert_reject"] = request_id
        await qry.message.reply_text(f"اكتب سبب رفض طلب الشهادة #{request_id} ليصل إلى الطالب:")
        return
    cert, state = _issue_certificate_from_request(request_id, actor)
    if not cert:
        await qry.answer("تعذر إصدار الشهادة أو تمت مراجعة الطلب", show_alert=True)
        return
    student = student_by_id(req["student_id"])
    await qry.message.reply_text(f"✅ تم اعتماد طلب الشهادة #{request_id} وإصدار {cert['code']}.")
    if student:
        await _deliver_v12_certificate(context.bot, student, cert, bot_username(context))


async def ps_v12cert_reject(update, context, request_id):
    reason = (update.message.text or "").strip()[:500]
    if len(reason) < 3:
        await update.message.reply_text("اكتب سبباً واضحاً (3 أحرف على الأقل)، أو أرسل /cancel للإلغاء:")
        return
    context.user_data.pop("ps:v12cert_reject", None)
    req = None
    with tx() as con:
        req = con.execute("SELECT * FROM certificate_requests WHERE id=?", (int(request_id),)).fetchone()
        if req and req["status"] == "pending":
            con.execute("""UPDATE certificate_requests SET status='rejected', reviewed_at=?, reviewed_by=?, rejection_reason=?
                           WHERE id=? AND status='pending'""", (now(), update.effective_user.id, reason, int(request_id)))
        else:
            req = None
    if not req:
        await update.message.reply_text("الطلب غير موجود أو تمت مراجعته مسبقاً.")
        return
    _v12_audit(update.effective_user.id, "certificate_request_rejected", "certificate_request", request_id)
    student = student_by_id(req["student_id"])
    await update.message.reply_text(f"❌ رُفض طلب الشهادة #{request_id} وتم إشعار الطالب.")
    if student:
        await notify(context.bot, student["telegram_id"],
                     f"تم رفض طلب شهادة دورة «{req['course_title_snapshot']}».\nالسبب: {reason}\nيمكنك التواصل مع الإدارة للاستفسار.")


async def certadmin_list_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """قائمة إدارية موحدة لجميع الشهادات مع ترشيح وحركة صفحات."""
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "certs")):
        await qry.answer("ليس لديك صلاحية إدارة الشهادات", show_alert=True)
        return
    try:
        _, raw_page, status = qry.data.split(":", 2)
        page = max(0, int(raw_page))
    except Exception:
        page, status = 0, "all"
    if status not in ("all", "active", "suspended", "revoked", "replaced"):
        status = "all"
    where = "" if status == "all" else "WHERE COALESCE(status,'active')=?"
    params = () if status == "all" else (status,)
    total = q(f"SELECT COUNT(*) AS c FROM certificates {where}", params, "one")["c"]
    page_size = 8
    rows = q(f"SELECT * FROM certificates {where} ORDER BY id DESC LIMIT ? OFFSET ?",
             (*params, page_size, page * page_size), "all")
    labels = {"all":"الكل", "active":"السارية", "suspended":"الموقوفة", "revoked":"الملغاة", "replaced":"المستبدلة"}
    lines = [f"📚 سجل الشهادات — {labels[status]}", f"الإجمالي: {total} | الصفحة: {page+1}", "━━━━━━━━━━━━━━━━━━"]
    kb = []
    for row in rows:
        st = {"active":"سارية ✅", "suspended":"موقوفة ⏸", "revoked":"ملغاة ⛔", "replaced":"مستبدلة ♻️"}.get(row["status"] or "active", row["status"])
        lines.append(f"🏅 {row['code']} · {st}\n👤 {row['student_name'] or '—'} · {row['course_title'] or '—'}")
        kb.append([InlineKeyboardButton(f"إدارة {row['code']}", style="primary", callback_data=f"certdetail:{row['id']}")])
    kb.append([InlineKeyboardButton(labels[k], callback_data=f"certadmin:0:{k}") for k in ("all","active","suspended","revoked","replaced")])
    nav=[]
    if page > 0: nav.append(InlineKeyboardButton("⬅️ السابق", style="primary", callback_data=f"certadmin:{page-1}:{status}"))
    if (page+1)*page_size < total: nav.append(InlineKeyboardButton("التالي ➡️", style="primary", callback_data=f"certadmin:{page+1}:{status}"))
    if nav: kb.append(nav)
    kb.append([InlineKeyboardButton("↩️ لوحة الشهادات", style="primary", callback_data="certadminhome")])
    await swap(qry, "\n\n".join(lines) if rows else f"لا توجد شهادات ضمن تصنيف {labels[status]}.", InlineKeyboardMarkup(kb))


async def certadmin_home_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry=update.callback_query; await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "certs")):
        await qry.answer("للإدارة فقط", show_alert=True); return
    await admin_certs_from_callback(qry, context)


async def admin_certs_from_callback(qry, context):
    counts = {k: q("SELECT COUNT(*) AS c FROM certificates WHERE COALESCE(status,'active')=?", (k,), "one")["c"] for k in ("active","suspended","revoked","replaced")}
    total = q("SELECT COUNT(*) AS c FROM certificates", fetch="one")["c"]
    pending = q("SELECT COUNT(*) AS c FROM certificate_requests WHERE status='pending'", fetch="one")["c"]
    text = (f"🏆 مركز الشهادات\nإجمالي السجلات: {total}\n"
            f"سارية: {counts['active']} · موقوفة: {counts['suspended']}\n"
            f"ملغاة: {counts['revoked']} · مستبدلة: {counts['replaced']}\nطلبات معلقة: {pending}")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("📚 استعراض جميع الشهادات", style="primary", callback_data="certadmin:0:all")],
                               [InlineKeyboardButton("🎓 الطلبات المعلقة", style="primary", callback_data="v12certlist")]])
    await swap(qry, text, kb)


async def certdetail_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry=update.callback_query; await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "certs")):
        await qry.answer("للإدارة فقط", show_alert=True); return
    try: cid=int(qry.data.split(":",1)[1])
    except Exception: return
    row=q("SELECT * FROM certificates WHERE id=?", (cid,), "one")
    if not row: await qry.answer("الشهادة غير موجودة", show_alert=True); return
    status=row["status"] or "active"
    state={"active":"سارية ✅", "suspended":"موقوفة ⏸", "revoked":"ملغاة ⛔", "replaced":"مستبدلة ♻️"}.get(status,status)
    lines=[f"🏅 الشهادة {row['code']}", f"الحالة: {state}", f"الطالب: {row['student_name']}", f"الدورة: {row['course_title']}", f"تاريخ الإصدار: {row['created_at']}"]
    if row["revoke_reason"]: lines.append(f"السبب: {row['revoke_reason']}")
    kb=[]
    if status == "active":
        kb += [[InlineKeyboardButton("⏸ إيقاف مؤقت", style="danger", callback_data=f"certstatus:{cid}:suspended")],
               [InlineKeyboardButton("⛔ إلغاء نهائي", style="danger", callback_data=f"certstatus:{cid}:revoked")]]
    elif status == "suspended":
        kb.append([InlineKeyboardButton("▶️ إعادة تفعيل", style="success", callback_data=f"certstatus:{cid}:active"), InlineKeyboardButton("⛔ إلغاء نهائي", style="danger", callback_data=f"certstatus:{cid}:revoked")])
    if status in ("revoked", "replaced") and is_admin(qry.from_user.id):
        kb.append([InlineKeyboardButton("♻️ إصدار بديل برقم جديد", style="primary", callback_data=f"certreissue:{cid}")])
    if status == "active":
        kb.append([InlineKeyboardButton("📤 إرسال PDF للطالب", style="primary", callback_data=f"certsend:{cid}"), InlineKeyboardButton("🔄 إعادة تصدير PDF", style="primary", callback_data=f"certexport:{cid}")])
    kb.append([InlineKeyboardButton("↩️ العودة للسجل", style="primary", callback_data="certadmin:0:all")])
    await swap(qry, "\n".join(lines), InlineKeyboardMarkup(kb))


async def certstatus_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry=update.callback_query; await qry.answer()
    actor=qry.from_user.id
    if not (is_admin(actor) or can(actor,"certs")):
        await qry.answer("للإدارة فقط",show_alert=True); return
    try: _, raw_id, new_status = qry.data.split(":",2); cid=int(raw_id)
    except Exception: return
    if new_status not in ("active","suspended","revoked"): return
    row=q("SELECT * FROM certificates WHERE id=?",(cid,),"one")
    if not row: await qry.answer("الشهادة غير موجودة",show_alert=True); return
    old=row["status"] or "active"
    if old == "replaced": await qry.answer("لا يمكن تعديل شهادة مستبدلة",show_alert=True); return
    reason=""
    if new_status == "revoked":
        reason="أُلغيت من لوحة الإدارة"
        q("UPDATE certificates SET status='revoked', revoked_at=?, revoked_by=?, revoke_reason=? WHERE id=?",(now(),actor,reason,cid))
    else:
        q("UPDATE certificates SET status=? WHERE id=?",(new_status,cid))
    _v12_audit(actor, f"certificate_{new_status}", "certificate", cid)
    student=get_student(row["telegram_id"])
    if student:
        note={"active":"أعادت الإدارة تفعيل شهادتك.","suspended":"أوقفت الإدارة شهادتك مؤقتاً.","revoked":"ألغت الإدارة شهادتك."}[new_status]
        await notify(context.bot, row["telegram_id"], f"تحديث حالة الشهادة {row['code']}: {note}")
    await certdetail_cb_refresh(qry, context, cid, "تم تحديث حالة الشهادة بنجاح.")


async def certdetail_cb_refresh(qry, context, cid, notice=""):
    row=q("SELECT * FROM certificates WHERE id=?",(cid,),"one")
    if not row: return
    status=row["status"] or "active"
    state={"active":"سارية ✅", "suspended":"موقوفة ⏸", "revoked":"ملغاة ⛔", "replaced":"مستبدلة ♻️"}.get(status,status)
    kb=[]
    if status=="active": kb += [[InlineKeyboardButton("⏸ إيقاف مؤقت", style="danger",callback_data=f"certstatus:{cid}:suspended")],[InlineKeyboardButton("⛔ إلغاء نهائي", style="danger",callback_data=f"certstatus:{cid}:revoked")]]
    elif status=="suspended": kb.append([InlineKeyboardButton("▶️ إعادة تفعيل", style="success",callback_data=f"certstatus:{cid}:active"),InlineKeyboardButton("⛔ إلغاء نهائي", style="danger",callback_data=f"certstatus:{cid}:revoked")])
    if status in ("revoked","replaced") and is_admin(qry.from_user.id): kb.append([InlineKeyboardButton("♻️ إصدار بديل برقم جديد", style="primary",callback_data=f"certreissue:{cid}")])
    if status == "active": kb.append([InlineKeyboardButton("📤 إرسال PDF", style="primary",callback_data=f"certsend:{cid}"),InlineKeyboardButton("🔄 إعادة تصدير PDF", style="primary",callback_data=f"certexport:{cid}")])
    kb.append([InlineKeyboardButton("↩️ سجل الشهادات", style="primary",callback_data="certadmin:0:all")])
    await swap(qry, f"{notice}\n🏅 {row['code']}\nالحالة: {state}\nالطالب: {row['student_name']}\nالدورة: {row['course_title']}", InlineKeyboardMarkup(kb))


async def certexport_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry=update.callback_query; await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id,"certs")):
        await qry.answer("للإدارة فقط",show_alert=True); return
    try: cid=int(qry.data.split(":",1)[1])
    except Exception: return
    row=q("SELECT * FROM certificates WHERE id=?",(cid,),"one")
    if not row or (row["status"] or "active") != "active":
        await qry.answer("لا يمكن تصدير شهادة موقوفة أو ملغاة أو مستبدلة",show_alert=True); return
    # فرض إعادة بناء الملف بدلاً من إعادة استخدام PDF مخزن سابقاً.
    # V14.8.0: خارج حلقة الأحداث — لا تجميد للأكاديمية أثناء إعادة التصدير.
    path = await asyncio.to_thread(
        build_certificate_pdf, row["student_name"], row["course_title"],
        row["code"], row["grade"], bot_username(context), kind=row["kind"] or "completion")
    if not _valid_certificate_pdf(path):
        await qry.message.reply_text("تعذر إعادة إنشاء PDF. تحقق من الخط ومكتبات reportlab."); return
    q("UPDATE certificates SET pdf_path=? WHERE id=?",(path,cid))
    with open(path,"rb") as fh:
        await context.bot.send_document(row["telegram_id"],fh,filename=f"LAMHAH_Certificate_{row['code']}.pdf",caption=f"🏆 النسخة المعاد تصديرها من شهادتك\n{row['code']}",protect_content=False)
    with open(path,"rb") as fh:
        await context.bot.send_document(qry.from_user.id,fh,filename=f"LAMHAH_Certificate_{row['code']}.pdf",caption=f"نسخة إدارية · {row['code']}",protect_content=False)
    await qry.message.reply_text("✅ أُعيد إنشاء ملف PDF وإرساله للطالب ونسخة للإدارة، والتنزيل متاح.")


async def certmg_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "certs")):
        return
    context.user_data["ps:cert_code"] = True
    await qry.message.reply_text("🛠 أرسل رقم الشهادة (مثال: LMHA-XXXXXXX):")


async def certfind_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "certs")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    context.user_data["ps:cert_code"] = True
    await qry.message.reply_text("🔍 أرسل رقم الشهادة (مثال: LMHA-XXXXXXX):")


async def ps_cert_code(update, context, _payload):
    code = (update.message.text or "").strip().upper()
    context.user_data.pop("ps:cert_code", None)
    row = q("SELECT * FROM certificates WHERE code=?", (code,), "one")
    if not row:
        await update.message.reply_text("❌ لا توجد شهادة بهذا الرقم.")
        return
    status = row["status"] or "active"
    st_txt = {"active": "سارية ✅", "suspended": "موقوفة مؤقتاً ⏸", "revoked": "ملغاة ⛔", "replaced": "مستبدلة ♻️"}.get(status, status)
    text = (f"🏆 الشهادة {row['code']}\n"
            f"👤 {row['student_name']} — 🎓 {row['course_title']}\n"
            f"🏷 النوع: {'حضور' if row['kind'] == 'attendance' else 'إتمام'} | الحالة: {st_txt}\n"
            f"📅 {row['created_at']}" + (f" | الدرجة: {fmt_amt(row['grade'])}%" if row["grade"] is not None else ""))
    kb = []
    if status == "active":
        kb.append([InlineKeyboardButton("⛔ إلغاء الشهادة", style="danger", callback_data=f"certrev:{row['id']}")])
        kb.append([InlineKeyboardButton("📤 إرسال PDF للطالب", style="primary", callback_data=f"certsend:{row['id']}")])
    if status in ("revoked", "replaced"):
        kb.append([InlineKeyboardButton("♻️ إعادة إصدار برقم جديد", style="primary", callback_data=f"certreissue:{row['id']}")])
    await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(kb) if kb else None)


async def certrev_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "certs")):
        return
    cid = int(qry.data.split(":")[1])
    context.user_data["ps:cert_revoke"] = cid
    await qry.message.reply_text("⛔ أرسل سبب إلغاء الشهادة (يظهر في صفحة التحقق):")


async def ps_cert_revoke(update, context, cid):
    reason = (update.message.text or "").strip()[:400]
    context.user_data.pop("ps:cert_revoke", None)
    row = q("SELECT * FROM certificates WHERE id=?", (cid,), "one")
    if not row:
        return
    q("""UPDATE certificates SET status='revoked', revoked_at=?, revoked_by=?, revoke_reason=? WHERE id=?""",
      (now(), update.effective_user.id, reason, cid))
    alog(update.effective_user.id, "cert_revoke", f"cert:{row['code']}", reason[:120])
    await update.message.reply_text(f"⛔ أُلغيت الشهادة {row['code']} — صفحة التحقق ستوضح أنها ملغاة.")
    s = get_student(row["telegram_id"])
    if s:
        await notify(context.bot, s["telegram_id"],
                     f"⛔ أُلغيت شهادتك رقم {row['code']} في «{row['course_title']}».\n"
                     f"السبب: {reason}\nللاستفسار تواصل مع الإدارة.")


async def certreissue_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """إعادة إصدار شهادة برقم جديد (بصلاحية إدارية) — السجل القديم يبقى محفوظاً."""
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة الكاملة فقط", show_alert=True)
        return
    old_id = int(qry.data.split(":")[1])
    old = q("SELECT * FROM certificates WHERE id=?", (old_id,), "one")
    if not old:
        return
    code = gen_unique_code("LMHA-")
    q("""INSERT INTO certificates(telegram_id,course_id,code,created_at,student_name,course_title,grade,kind,status,reissue_of)
        VALUES(?,?,?,?,?,?,?,?,'active',?)""",
      (old["telegram_id"], old["course_id"], code, now(), old["student_name"], old["course_title"],
       old["grade"], old["kind"] or "completion", old["id"]))
    q("UPDATE certificates SET status='replaced' WHERE id=?", (old_id,))
    new_row = q("SELECT * FROM certificates WHERE code=?", (code,), "one")
    alog(qry.from_user.id, "cert_reissue", f"cert:{old['code']}→{code}", old["student_name"])
    await qry.message.reply_text(f"♻️ أُعيد إصدار الشهادة بالرقم الجديد {code} (القديم بقي مسجلاً كمستبدل).")
    try:
        bu = bot_username(context)
        path = build_cert_pdf_for(new_row, bu)
        if path and os.path.exists(path):
            await context.bot.send_document(old["telegram_id"], open(path, "rb"),
                                            caption=f"♻️ شهادتك الجديدة في «{old['course_title']}»\n🔑 {code}",
                                            filename=f"certificate_{code}.pdf", protect_content=False)
    except Exception as exc:
        log.warning("تعذر إرسال الشهادة المعاد إصدارها: %s", exc)


async def certsend_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "certs")):
        return
    cid = int(qry.data.split(":")[1])
    row = q("SELECT * FROM certificates WHERE id=?", (cid,), "one")
    if not row or (row["status"] or "active") != "active":
        await qry.answer("غير سارية", show_alert=True)
        return
    bu = bot_username(context)
    path = build_cert_pdf_for(row, bu)
    try:
        if path and os.path.exists(path):
            await context.bot.send_document(row["telegram_id"], open(path, "rb"),
                                            caption=f"🏆 شهادتك في «{row['course_title']}»\n🔑 {row['code']}", protect_content=False)
            await qry.message.reply_text("📤 أُرسلت الشهادة للطالب.")
        else:
            await qry.message.reply_text("تعذر توليد PDF (تأكد من مكتبات الشهادات والخط).")
    except Exception as exc:
        await qry.message.reply_text("⚠️ تعذر إرسال الشهادة — تأكد من مكتبات الشهادات ثم أعد المحاولة.")


# ------------------------- التقارير: فترات + أداء مدربين + تصدير -------------------------
async def repf_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "reports")):
        return
    days = int(qry.data.split(":")[1])
    cutoff = ts_minus(days=days)
    label = {1: "آخر 24 ساعة", 7: "آخر 7 أيام", 30: "آخر 30 يوماً"}.get(days, f"آخر {days} يوم")
    n_stu = q("SELECT COUNT(*) AS c FROM students WHERE created_at>=?", (cutoff,), "one")["c"]
    pays = q("""SELECT COUNT(*) AS n, COALESCE(SUM(COALESCE(pay_amount,amount)),0) AS s
             FROM payment_requests WHERE status='approved' AND reviewed_at>=?""", (cutoff,), "one")
    refs = q("SELECT COUNT(*) AS n, COALESCE(SUM(amount),0) AS s FROM refunds WHERE created_at>=?",
             (cutoff,), "one")
    certs = q("SELECT COUNT(*) AS c FROM certificates WHERE created_at>=?", (cutoff,), "one")["c"]
    enrs = q("SELECT COUNT(*) AS c FROM enrollments WHERE created_at>=?", (cutoff,), "one")["c"]
    pc = pricing_currency()
    await swap(qry,
               f"📅 تقرير {label}\n\n"
               f"👥 طلاب جدد: {n_stu}\n🎓 تسجيلات دورات: {enrs}\n"
               f"💳 مدفوعات معتمدة: {pays['n']} بإجمالي {fmt_amt(pays['s'])} {pc}\n"
               f"💸 استردادات: {refs['n']} بإجمالي {fmt_amt(refs['s'])} {pc}\n"
               f"🏆 شهادات صادرة: {certs}\n\n"
               "للتصدير: زر «📥 تصدير CSV» في «📊 التقارير».")


async def insperf_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "reports")):
        return
    rows = q("SELECT * FROM students WHERE role='instructor' ORDER BY id", fetch="all")
    lines = ["👨‍🏫 أداء المدربين:", ""]
    if not rows:
        lines.append("لا يوجد مدربون بعد.")
    for r in rows:
        n_courses = q("SELECT COUNT(*) AS c FROM courses WHERE instructor_id=?", (r["id"],), "one")["c"]
        n_students = q("""SELECT COUNT(DISTINCT e.student_id) AS c FROM enrollments e
                       JOIN courses c ON c.id=e.course_id
                       WHERE c.instructor_id=? AND e.status='active'""", (r["id"],), "one")["c"]
        dues = q("""SELECT COALESCE(SUM(amount),0) AS s FROM wallet_tx
                 WHERE student_id=? AND kind='due'""", (r["id"],), "one")["s"]
        avg_r, n_r = 0, 0
        crs = q("SELECT id FROM courses WHERE instructor_id=?", (r["id"],), "all")
        for c in crs:
            a, cnt = course_rating(c["id"])
            if cnt:
                avg_r += a * cnt
                n_r += cnt
        avg_r = round(avg_r / n_r, 1) if n_r else 0
        pct = fmt_amt(r["commission_percent"]) if r["commission_percent"] is not None \
            else get_setting("instructor_share", "50") + " (عامة)"
        lines.append(f"• {r['full_name']} — دورات: {n_courses} | طلاب: {n_students} | "
                     f"مستحقات: {fmt_amt(dues)} {pricing_currency()} | تقييم: {avg_r}/5 | نسبته: {pct}%")
    await swap(qry, "\n".join(lines))


async def repcsv_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "reports")):
        return
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📥 فترة اليوم", style="primary", callback_data="repcsvx:1"),
         InlineKeyboardButton("📥 7 أيام", style="primary", callback_data="repcsvx:7"),
         InlineKeyboardButton("📥 30 يوماً", style="primary", callback_data="repcsvx:30"),
         InlineKeyboardButton("📥 الكل", style="primary", callback_data="repcsvx:0")]])
    await swap(qry, "اختر فترة تصدير CSV (طلاب + مدفوعات + استردادات + شهادات + تسجيلات):", kb)


async def _repcsv_send(update, context, days):
    path = await asyncio.to_thread(export_csv_period, days)
    if not path:
        await update.message.reply_text("تعذر توليد الملف.")
        return
    try:
        with open(path, "rb") as f:
            await context.bot.send_document(update.effective_user.id, f,
                                            caption=f"📥 تقرير CSV ({'الكل' if not days else str(days) + ' أيام'})")
        alog(update.effective_user.id, "report_export", f"csv:{days}d")
    except Exception as exc:
        await update.message.reply_text("⚠️ تعذر تجهيز التقرير — أعد المحاولة بعد لحظات.")


async def repcsvx_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer("جارٍ التوليد…")
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "reports")):
        return
    await _repcsv_send(update, context, int(qry.data.split(":")[1]))


# ------------------------- النسخ الاحتياطية: قائمة/فحص/استعادة -------------------------
def _backup_files():
    if not os.path.isdir(BACKUP_DIR):
        return []
    return sorted((f for f in os.listdir(BACKUP_DIR) if f.startswith("lamhah_")), reverse=True)


async def bklist_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    files = _backup_files()
    lines = [f"📦 النسخ المحفوظة ({len(files)} — الأخيرة أولاً):", ""]
    kb = []
    for fn in files[:14]:
        p = os.path.join(BACKUP_DIR, fn)
        ok, msg = backup_integrity(p)
        mark = "✅" if ok else "⚠️"
        lines.append(f"{mark} {fn} — {msg}")
        kb.append([InlineKeyboardButton(f"♻️ استعادة {fn[-15:]}", style="danger", callback_data=f"bkr:{fn}"),
                   InlineKeyboardButton("🔎", style="primary", callback_data=f"bkv:{fn}")])
    kb.append([InlineKeyboardButton("🔎 فحص كل النسخ", style="primary", callback_data="bkall")])
    await swap(qry, "\n".join(lines) if files else "لا توجد نسخ محفوظة بعد.",
               InlineKeyboardMarkup(kb) if files else None)


async def bkv_one_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    fn = qry.data.split(":", 1)[1]
    ok, msg = backup_integrity(os.path.join(BACKUP_DIR, fn))
    await qry.message.reply_text(f"🔎 {fn}\nالنتيجة: {'✅ ' if ok else '⚠️ '}{msg}")


async def bkall_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer("جارٍ الفحص…")
    if not is_admin(qry.from_user.id):
        return
    files = _backup_files()
    lines = ["🔎 فحص سلامة كل النسخ:", ""]
    for fn in files:
        ok, msg = backup_integrity(os.path.join(BACKUP_DIR, fn))
        lines.append(f"{'✅' if ok else '⚠️'} {fn} — {msg}")
    await qry.message.reply_text("\n".join(lines) if files else "لا توجد نسخ.")


async def bkr_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not is_admin(qry.from_user.id):
        return
    fn = qry.data.split(":", 1)[1]
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("⚠️ نعم، استعد الآن (استبدل القاعدة الحالية)", style="danger", callback_data=f"bkr2:{fn}")],
        [InlineKeyboardButton("🔙 تراجع", style="primary", callback_data="bklst")]])
    await qry.message.reply_text(
        f"♻️ استعادة النسخة {fn}؟\nسيُستبدل محتوى قاعدة البيانات الحالية كاملاً بمحتوى النسخة.\n"
        "💾 تُنشأ نسخة أمان من الوضع الحالي تلقائياً قبل الاستعادة.", reply_markup=kb)


async def bkr2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer("جارٍ الاستعادة…")
    if not is_admin(qry.from_user.id):
        return
    fn = qry.data.split(":", 1)[1]
    ok, msg = restore_db(fn)
    await qry.message.reply_text(("✅ " if ok else "⚠️ ") + msg +
                                 "\n\nيُنصح بإعادة تشغيل البوت لتحديث أي ذاكرة مؤقتة.")


# ------------------------- الأسئلة الشائعة -------------------------
async def admin_faq(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not (is_admin(update.effective_user.id) or can(update.effective_user.id, "faq")):
        await update.message.reply_text("⛔ ليس لديك صلاحية.")
        return
    rows = q("SELECT * FROM faqs ORDER BY position,id", fetch="all")
    lines = ["❓ الأسئلة الشائعة (إدارة):", ""]
    kb = [[InlineKeyboardButton("➕ سؤال جديد", style="primary", callback_data="faqnew")]]
    for r in rows:
        state = "🟢" if r["active"] else "⚪"
        lines.append(f"{state} #{r['id']} {r['question'][:60]}")
        kb.append([InlineKeyboardButton(f"{'⚪' if r['active'] else '🟢'} #{r['id']}",
                                        callback_data=f"fqtog:{r['id']}"),
                   InlineKeyboardButton("🗑", style="danger", callback_data=f"fqdel:{r['id']}")])
    await lux_screen(update, "\n".join(lines) if rows else "لا توجد أسئلة بعد.",
                     kb=InlineKeyboardMarkup(kb))


async def faq_new_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "faq")):
        return
    context.user_data["ps:faq_new"] = {"stage": 1}
    await qry.message.reply_text("❓ أرسل نص السؤال:")


async def ps_faq_new(update, context, payload):
    text = (update.message.text or "").strip()
    ud = context.user_data
    if payload["stage"] == 1:
        if len(text) < 5:
            await update.message.reply_text("اكتب سؤالاً أوضح:")
            return
        ud["ps:faq_new"] = {"stage": 2, "q": text[:300]}
        await update.message.reply_text("أرسل الجواب الكامل:")
        return
    if payload["stage"] == 2:
        if len(text) < 2:
            await update.message.reply_text("جواب قصير جداً — أعد الإرسال:")
            return
        ud["ps:faq_new"] = {"stage": 3, "q": payload["q"], "a": text[:2000]}
        await update.message.reply_text(
            "🗂 أرسل اسم القسم الذي يظهر تحته السؤال للطلاب\n"
            "مثل: التسجيل · الدفع · الشهادات\nأو اكتب «-» لوضعه في القسم العام:")
        return
    ud.pop("ps:faq_new", None)
    cat = "عام" if text in ("-", "", "عام") else text[:60]
    pos = q("SELECT COALESCE(MAX(position),0)+1 AS p FROM faqs", fetch="one")["p"]
    q("INSERT INTO faqs(question,answer,position,active,created_at,category) VALUES(?,?,?,1,?,?)",
      (payload["q"], payload["a"], pos, now(), cat))
    alog(update.effective_user.id, "faq_add", payload["q"][:60], f"cat={cat}")
    await update.message.reply_text(f"✅ أُضيف السؤال للقسم «{cat}» وسيظهر للطلاب ببطاقة تفاعلية فاخرة.")


async def faq_toggle_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "faq")):
        return
    fid = int(qry.data.split(":")[1])
    r = q("SELECT active FROM faqs WHERE id=?", (fid,), "one")
    if r:
        q("UPDATE faqs SET active=? WHERE id=?", (0 if r["active"] else 1, fid))
        await qry.message.reply_text("✅ حُدّثت حالة السؤال.")


async def faq_del_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "faq")):
        return
    # V15.0.0 — تأكيد ثنائي مطابق لنمط القصر
    fid = int(qry.data.split(":")[1])
    r = q("SELECT question FROM faqs WHERE id=?", (fid,), "one")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("⚠️ نعم احذف السؤال", style="danger", callback_data=f"fqdel2:{fid}")],
                               [InlineKeyboardButton("🔙 تراجع", style="primary", callback_data="faq")]])
    await qry.message.reply_text(
        elite_card("تأكيد حذف سؤال شائع", "الحذف نهائي ويختفي من واجهة الطلاب فوراً",
                   [elite_stat("السؤال", (r["question"][:80] if r else str(fid)), "❓")],
                   [],
                   "أكاديمية لمحة التعليمية • الأسئلة الشائعة", icon="🗑"),
        parse_mode=ParseMode.HTML, reply_markup=kb)


async def faq_del2_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "faq")):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    q("DELETE FROM faqs WHERE id=?", (int(qry.data.split(":")[1]),))
    await qry.message.reply_text("🗑 حُذف السؤال نهائياً.")


def _faq_cat(r):
    """قسم السؤال الشائع — آمن مع أي طبقة قاعدة (عمود مفقود = «عام»)."""
    try:
        return (r["category"] or "عام") or "عام"
    except Exception:
        return "عام"


async def faq_student_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """❓ الأسئلة الشائعة — تفاعلية بأقسام (V14.8.0): كانت قائمة واحدة مسطحة
    تُخنق بعد 15 سؤالاً؛ الآن أقسام ملكية تفتح أسئلتها ثم جواب كل سؤال."""
    if await guest_or_banned_reply(update):
        return
    rows = q("SELECT * FROM faqs WHERE active=1 ORDER BY position,id", fetch="all")
    if not rows:
        await lux_screen(update, elite_card(
            "الأسئلة الشائعة", "أجوبة سريعة عن أكثر ما يسأل عنه طلابنا",
            [elite_stat("الأسئلة المنشورة", 0, "❓")],
            ["✦ لا توجد أسئلة منشورة بعد — تُنشر هنا فور تجهيزها من الإدارة.",
             "✦ لأي سؤال الآن: استخدم «☎️ الدعم الفني المباشر» من القائمة."],
            "أكاديمية لمحة التعليمية • الأسئلة الشائعة", icon="❓"))
        return
    # الأقسام بالترتيب نفسه دائماً — فهرس القسم ثابت بين العرض والضغط
    cats = []
    for r in rows:
        c = _faq_cat(r)
        if c not in cats:
            cats.append(c)
    kb = []
    for i, c in enumerate(cats):
        n = sum(1 for r in rows if _faq_cat(r) == c)
        kb.append([InlineKeyboardButton(f"🗂 {c} ({n} سؤالاً)", style="primary", callback_data=f"fqcat:{i}")])
    await lux_screen(update, elite_card(
        "الأسئلة الشائعة", "اختر القسم ثم اضغط السؤال لعرض جوابه الكامل",
        [elite_stat("الأقسام", len(cats), "🗂"), elite_stat("الأسئلة المنشورة", len(rows), "❓")],
        ["✦ لم تجد جوابك؟ «☎️ الدعم الفني المباشر» يخدمك فوراً."],
        "أكاديمية لمحة التعليمية • الأسئلة الشائعة", icon="❓"),
        kb=InlineKeyboardMarkup(kb))


async def faq_category_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    rows = q("SELECT * FROM faqs WHERE active=1 ORDER BY position,id", fetch="all")
    if not rows:
        return
    cats = []
    for r in rows:
        c = _faq_cat(r)
        if c not in cats:
            cats.append(c)
    try:
        ci = int(qry.data.split(":")[1])
        cat = cats[ci]
    except (ValueError, IndexError):
        return
    items = [r for r in rows if _faq_cat(r) == cat]
    kb = [[InlineKeyboardButton(f"❓ {r['question'][:40]}", style="primary", callback_data=f"fq:{r['id']}")]
          for r in items]
    kb.append([InlineKeyboardButton("🔙 كل الأقسام", style="primary", callback_data="fqback")])
    await swap(qry, elite_card(
        f"قسم: {cat}", f"{len(items)} سؤالاً — اضغط السؤال لعرض جوابه",
        [elite_stat("الأسئلة", len(items), "❓")],
        ["✦ كل جواب بطاقة كاملة قابلة للقراءة مباشرة."],
        "أكاديمية لمحة التعليمية • الأسئلة الشائعة", icon="❓"),
        InlineKeyboardMarkup(kb))


async def faq_back_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    u = make_eff_update(qry)
    await faq_student_view(u, context)


async def faq_view_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    r = q("SELECT * FROM faqs WHERE id=? AND active=1", (int(qry.data.split(":")[1]),), "one")
    if not r:
        return
    cat = _faq_cat(r)
    await swap(qry, elite_card(
        r["question"], f"سؤال شائع · قسم {cat}",
        [],
        [r["answer"][:800]],
        "أكاديمية لمحة التعليمية • الأسئلة الشائعة", icon="❓"))


# ------------------------- المسابقات التعليمية -------------------------
async def admin_competitions(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not (is_admin(update.effective_user.id) or can(update.effective_user.id, "competitions")):
        await update.message.reply_text("⛔ ليس لديك صلاحية.")
        return
    rows = q("SELECT * FROM competitions ORDER BY id DESC LIMIT 10", fetch="all")
    lines = ["🏁 المسابقات التعليمية (إدارة):", ""]
    kb = [[InlineKeyboardButton("➕ مسابقة جديدة", style="primary", callback_data="cmpnew")]]
    for r in rows:
        n_ent = q("SELECT COUNT(*) AS c FROM competition_entries WHERE competition_id=?",
                  (r["id"],), "one")["c"]
        n_ok = q("SELECT COUNT(*) AS c FROM competition_entries WHERE competition_id=? AND is_correct=1",
                 (r["id"],), "one")["c"]
        state = "🟢 نشطة" if (r["status"] == "active" and (not r["ends_at"] or r["ends_at"] > now())) else "⚪ منتهية"
        lines.append(f"{state} #{r['id']} {r['title'][:40]} — إجابات: {n_ent} (صحيحة: {n_ok})"
                     + (f" — تنتهي {r['ends_at']}" if r["ends_at"] else ""))
        kb.append([InlineKeyboardButton(f"⏹ إنهاء #{r['id']}", style="success", callback_data=f"cmpx:{r['id']}"),
                   InlineKeyboardButton("📢 كشف النتائج", style="primary", callback_data=f"cmpreveal:{r['id']}")])
    if not rows and not kb:
        # V15.0.0 — حالة فارغة ملكية بدل سطر جاف
        await lux_screen(update, elite_card(
            "ميدان المسابقات", "تحدّي ومرح مع مكافآت معرفية",
            [elite_stat("المسابقات النشطة", 0, "⚔")],
            ["✦ لا مسابقة نشطة الآن — الإدارة تفتح تحديات دورية بجوائز.",
             "✦ سيصلك إشعار فوري عند فتح المسابقة القادمة."],
            "أكاديمية لمحة التعليمية • الميدان", icon="⚔"))
        return
    await lux_screen(update, "\n".join(lines),
                     kb=InlineKeyboardMarkup(kb))


async def comp_new_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(update.effective_user.id) or can(update.effective_user.id, "competitions")):
        return
    context.user_data["ps:comp_new"] = {"stage": 1}
    await qry.message.reply_text("🏁 مسابقة جديدة: أرسل عنوان المسابقة:")


async def ps_comp_new(update, context, payload):
    text = (update.message.text or "").strip()
    ud = context.user_data
    st = payload.get("stage")
    if st == 1:
        if len(text) < 3:
            await update.message.reply_text("عنوان أطول، أعد الكتابة:")
            return
        ud["ps:comp_new"] = {"stage": 2, "title": text[:150]}
        await update.message.reply_text("أرسل نص السؤال:")
        return
    if st == 2:
        if len(text) < 5:
            await update.message.reply_text("اكتب سؤالاً أوضح:")
            return
        ud["ps:comp_new"] = {"stage": 3, "title": payload["title"], "question": text[:600]}
        await update.message.reply_text("أرسل الخيارات سطراً لكل خيار (2-6 أسطر):")
        return
    if st == 3:
        opts = [o.strip() for o in text.splitlines() if o.strip()]
        if len(opts) < 2:
            await update.message.reply_text("أرسل خيارين على الأقل:")
            return
        ud["ps:comp_new"] = {"stage": 4, "title": payload["title"], "question": payload["question"],
                             "opts": "\n".join(opts[:6])}
        await update.message.reply_text(f"أرسل رقم الخيار الصحيح (1-{len(opts[:6])}):")
        return
    if st == 4:
        n = len(payload["opts"].splitlines())
        if not text.isdigit() or not (1 <= int(text) <= n):
            await update.message.reply_text(f"أرسل رقماً من 1 إلى {n}:")
            return
        ud["ps:comp_new"] = {"stage": 5, "title": payload["title"], "question": payload["question"],
                             "opts": payload["opts"], "correct": int(text) - 1}
        await update.message.reply_text("أرسل نص الجائزة/الإعلان (أو «-»):")
        return
    ud.pop("ps:comp_new", None)
    prize = "" if text == "-" else text[:300]
    ends = (datetime.now() + timedelta(days=2)).strftime(TS_FMT)
    q("""INSERT INTO competitions(title,question,options,correct,prize_text,ends_at,status,created_by,created_at)
        VALUES(?,?,?,?,?,?,'active',?,?)""",
      (payload["title"], payload["question"], payload["opts"], payload["correct"], prize, ends,
       update.effective_user.id, now()))
    alog(update.effective_user.id, "competition_create", payload["title"][:60])
    comp = q("SELECT * FROM competitions ORDER BY id DESC LIMIT 1", fetch="one")
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🏁 شارك الآن", style="primary", callback_data=f"cmp:{comp['id']}")]])
    sent, failed = await broadcast_all(
        context.bot,
        f"🏁 مسابقة تعليمية جديدة: {payload['title']}\n\n"
        + (f"🎁 الجائزة: {prize}\n" if prize else "")
        + "أول إجابة صحيحة تُحسب لك — ادخل من زر «🏁 المسابقات» أو الزر أدناه.", kb)
    await update.message.reply_text(f"✅ أُطلقت المسابقة وأُذيعت ({sent} وصل / {failed} فشل).")


async def comp_student_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await guest_or_banned_reply(update):
        return
    rows = q("""SELECT * FROM competitions WHERE status='active' AND (ends_at='' OR ends_at>?)
             ORDER BY id DESC LIMIT 5""", (now(),), "all")
    if not rows:
        await update.message.reply_text("🏁 لا توجد مسابقات نشطة حالياً — تابعنا!")
        return
    kb = [[InlineKeyboardButton(f"🏁 {r['title'][:40]}", style="primary", callback_data=f"cmp:{r['id']}")] for r in rows]
    await lux_screen(update, "🏁 المسابقات النشطة — شارك واربح:", kb=InlineKeyboardMarkup(kb))


async def comp_answer_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    if not s:
        await qry.answer("سجّل أولاً", show_alert=True)
        return
    comp = q("SELECT * FROM competitions WHERE id=?", (int(qry.data.split(":")[1]),), "one")
    if not comp or comp["status"] != "active" or (comp["ends_at"] and comp["ends_at"] < now()):
        await qry.answer("المسابقة منتهية", show_alert=True)
        return
    opts = comp["options"].splitlines()
    kb = [[InlineKeyboardButton(o[:40], callback_data=f"cmpa:{comp['id']}:{i}")] for i, o in enumerate(opts)]
    kb.append([InlineKeyboardButton("🔙", style="primary", callback_data="noop")])
    await swap(qry, f"🏁 {comp['title']}\n\n{comp['question']}"
                    + (f"\n\n🎁 {comp['prize_text']}" if comp["prize_text"] else ""),
               InlineKeyboardMarkup(kb))


async def comp_entry_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    uid = qry.from_user.id
    s = get_student(uid)
    _, cid, ans = qry.data.split(":")
    cid, ans = int(cid), int(ans)
    comp = q("SELECT * FROM competitions WHERE id=?", (cid,), "one")
    if not comp or comp["status"] != "active" or (comp["ends_at"] and comp["ends_at"] < now()):
        await qry.answer("المسابقة منتهية", show_alert=True)
        return
    try:
        q("""INSERT INTO competition_entries(competition_id,student_id,telegram_id,answer,is_correct,created_at)
            VALUES(?,?,?,?,?,?)""",
          (cid, s["id"], uid, ans, int(ans == comp["correct"]), now()))
    except sqlite3.IntegrityError:
        await qry.answer("شاركت في هذه المسابقة مسبقاً ✅", show_alert=True)
        return
    await qry.answer("سُجلت إجابتك! النتائج تُكشف بعد انتهاء المسابقة 🤞", show_alert=True)


async def comp_close_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "competitions")):
        return
    q("UPDATE competitions SET status='ended' WHERE id=?", (int(qry.data.split(":")[1]),))
    await qry.message.reply_text("⏹ أُنهيت المسابقة.")


async def comp_reveal_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    if not (is_admin(qry.from_user.id) or can(qry.from_user.id, "competitions")):
        return
    cid = int(qry.data.split(":")[1])
    comp = q("SELECT * FROM competitions WHERE id=?", (cid,), "one")
    if not comp:
        return
    opts = comp["options"].splitlines()
    correct_txt = opts[comp["correct"]] if comp["correct"] < len(opts) else "—"
    rows = q("""SELECT e.*, s.full_name FROM competition_entries e JOIN students s ON s.id=e.student_id
             WHERE e.competition_id=? AND e.is_correct=1 ORDER BY e.created_at LIMIT 10""", (cid,), "all")
    n_all = q("SELECT COUNT(*) AS c FROM competition_entries WHERE competition_id=?", (cid,), "one")["c"]
    lines = [f"📢 نتائج «{comp['title']}»", "",
             f"✅ الإجابة الصحيحة: {correct_txt}",
             f"👥 شارك: {n_all} | إجابات صحيحة: {len(rows)}", ""]
    for i, r in enumerate(rows, 1):
        lines.append(f"{i}. {r['full_name']} (🆔 {r['telegram_id']}) — {r['created_at']}")
    q("UPDATE competitions SET status='ended' WHERE id=?", (cid,))
    await qry.message.reply_text("\n".join(lines))


# ------------------------- ترتيب المتفوقين العام -------------------------
def _top_students_rows(limit=10):
    return q("""SELECT s.id, s.full_name,
             COALESCE((SELECT MAX(a.score) FROM exam_attempts a WHERE a.student_id=s.id AND a.passed=1),0) AS best,
             (SELECT COUNT(*) FROM exam_attempts a WHERE a.student_id=s.id AND a.finished_at IS NOT NULL) AS attempts,
             (SELECT COUNT(*) FROM certificates c WHERE c.telegram_id=s.telegram_id
                AND COALESCE(c.status,'active')='active') AS certs,
             (SELECT COUNT(*) FROM enrollments e WHERE e.student_id=s.id AND e.status='active'
                AND (SELECT COUNT(*) FROM lessons WHERE course_id=e.course_id)>0
                AND (SELECT COUNT(*) FROM lesson_progress lp WHERE lp.student_id=e.student_id
                     AND lp.course_id=e.course_id AND lp.completed_at IS NOT NULL) >= (SELECT COUNT(*) FROM lessons WHERE course_id=e.course_id)
             ) AS completed
             FROM students s
             WHERE COALESCE(s.account_state,'active')='active'
             ORDER BY certs DESC, best DESC, completed DESC LIMIT ?""", (limit,), "all")


async def tops_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await guest_or_banned_reply(update):
        return
    rows = _top_students_rows()
    # V15.0.0 — بطاقة ملكية موحدة + زر تحديث بدل نص جاف بلا مخرج
    if not rows:
        await lux_screen(update, elite_card(
            "لوحة شرف المتفوقين", "اسمك الأول هنا يقترب مع كل إنجاز",
            [elite_stat("المتسابقون", 0, "🏆")],
            ["✦ اللوحة تُحتسب من شهاداتك ودرجاتك ودوراتك المكتملة.",
             "✦ أكمل درساً اليوم واجتز اختباراً — وسترتد على هذه اللوحة قريباً."],
            "أكاديمية لمحة التعليمية • لوحة الشرف", icon="🏆"),
            kb=InlineKeyboardMarkup([[InlineKeyboardButton("🔄 تحديث اللوحة", style="primary", callback_data="topsrefresh")]]))
        return
    lines = ["🏆 لوحة شرف المتفوقين:", ""]
    for i, r in enumerate(rows, 1):
        medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(i, f"{i}.")
        lines.append(f"{medal} {r['full_name']} — شهادات: {r['certs']} | "
                     f"أفضل درجة: {fmt_amt(r['best'])}% | دورات مكتملة: {r['completed']}")
    lines.append("\nاجمع شهاداتاً ودرجات عالية لترتد على اللوحة!")
    await lux_screen(update, "\n".join(lines),
                     kb=InlineKeyboardMarkup([[InlineKeyboardButton("🔄 تحديث اللوحة", style="primary", callback_data="topsrefresh")]]))


# ------------------------- صفحة التحقق العامة (ويب اختيارية) -------------------------
WEB_PORT = int(os.getenv("LAMHAH_WEB_PORT", "0") or "0")


def _verify_page_html(result_html):
    return ("<!DOCTYPE html><html dir='rtl' lang='ar'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>التحقق من شهادة — أكاديمية لمحة</title><style>"
            "body{font-family:sans-serif;background:#FFFDF5;color:#1F3A5F;text-align:center;padding:40px}"
            ".card{max-width:520px;margin:auto;background:#fff;border:3px solid #C9A227;"
            "border-radius:16px;padding:28px;box-shadow:0 4px 18px rgba(31,58,95,.15)}"
            "h1{color:#1F3A5F;font-size:22px} code{background:#f4efe0;padding:4px 10px;border-radius:8px}"
            "</style></head><body><div class='card'><h1>🎓 أكاديمية لمحة — التحقق من الشهادات</h1>"
            + result_html + "<p style='font-size:12px;color:#777'>أكاديمية لمحة التعليمية — PREMIUM</p></div></body></html>")


class _VerifyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            from urllib.parse import urlparse, parse_qs
            qs = parse_qs(urlparse(self.path).query)
            code = (qs.get("code", [""])[0] or "").strip().upper()
            if re.match(r"^LMHA-[A-Z0-9]{5,12}$", code):
                row = q("SELECT * FROM certificates WHERE code=?", (code,), "one")
            else:
                row = None
            _e = ui.esc
            if not code:
                inner = "<p>أضف رقم الشهادة في الرابط: <code>/?code=LMHA-XXXXXXX</code></p>"
            elif not row:
                inner = "<p style='color:#b00'>لا توجد شهادة مسجلة بهذا الرقم.</p>"
            elif (row["status"] or "active") == "revoked":
                inner = ("<p style='color:#b00'>هذه الشهادة ملغاة وغير معتمدة.</p>"
                         f"<p>الرقم: <code>{_e(row['code'])}</code><br>الطالب: {_e(row['student_name'])}<br>"
                         f"السبب: {_e(row['revoke_reason'] or '—')}</p>")
            else:
                inner = ("<p style='color:#080'>شهادة صحيحة وموثقة</p>"
                         f"<p>الرقم: <code>{_e(row['code'])}</code><br>الطالب: {_e(row['student_name'])}<br>"
                         f"الدورة: {_e(row['course_title'])}<br>تاريخ الإصدار: {_e(row['created_at'])}</p>")
            body = _verify_page_html(inner).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception:
            try:
                self.send_error(500)
            except Exception:
                pass

    def log_message(self, *args):
        pass


def start_web_verify():
    """تشغيل صفحة التحقق العامة إن ضُبط LAMHAH_WEB_PORT (اختياري — يعمل بجانب البوت)."""
    if not WEB_PORT:
        return
    try:
        import threading
        bind_host = (os.getenv("LAMHAH_VERIFY_BIND") or "127.0.0.1").strip()
        srv = HTTPServer((bind_host, WEB_PORT), _VerifyHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        log.info("صفحة التحقق العامة تعمل على المنفذ %s", WEB_PORT)
    except Exception as exc:
        log.warning("تعذر تشغيل صفحة التحقق: %s", exc)


async def ps_asub_file(update, context, aid):
    """إنهاء تسليم الواجب بالكتابة «تم» (الملفات تُلتقط في media_handler)."""
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:asub_file", None)
    await update.message.reply_text("✅ اكتمل تسليم الواجب. بالتوفيق!")


async def ps_tkt_file(update, context, payload):
    """إنهاء مرفقات التذكرة بالكتابة «تم» (الملفات تُلتقط في media_handler)."""
    text = (update.message.text or "").strip()
    context.user_data.pop("ps:tkt_file", None)
    tid = payload.get("tid") if isinstance(payload, dict) else None
    if tid:
        await update.message.reply_text(
            f"✅ اكتملت التذكرة #{tid}. سيرد الفريق عليك هنا — تابعها من «☎️ الدعم الفني المباشر».")


# ------------------------- تعريف المحادثات -------------------------
def build_conversations(persist):
    convs = []
    convs.append(_conv("registration",
        [CommandHandler("register", register_start),
         MessageHandler(filters.Regex(btn_re("register")), register_start)],
        {NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, save_name)],
         PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, save_phone)],
         COUNTRY: [MessageHandler(filters.TEXT & ~filters.COMMAND, save_country)]},
        persist))
    convs.append(_conv("course_create",
        [MessageHandler(filters.Regex(r"^(?:✨ إضافة دورة|✨ دورة جديدة|➕ Add Course|➕ New Course)$"), cc_start)],
        {C_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, cc_title)],
         C_DESC: [CallbackQueryHandler(cc_desc_skip_cb, pattern=r"^ccdesc:skip$"),
                  MessageHandler(filters.TEXT & ~filters.COMMAND, cc_desc)],
         C_GOALS: [CallbackQueryHandler(cc_goals_skip_cb, pattern=r"^ccgoals:skip$"),
                   MessageHandler(filters.TEXT & ~filters.COMMAND, cc_goals)],
         C_PRICE: [CallbackQueryHandler(cc_price_choice_cb, pattern=r"^ccprice:(?:free|paid)$"),
                   MessageHandler(filters.TEXT & ~filters.COMMAND, cc_price)],
         C_LEVEL: [MessageHandler(filters.TEXT & ~filters.COMMAND, cc_level)],
         C_COVER: [CallbackQueryHandler(cc_cover_skip_cb, pattern=r"^cccover:skip$"),
                   MessageHandler(filters.PHOTO, cc_cover_media),
                   MessageHandler(filters.TEXT & ~filters.COMMAND, cc_cover_text)],
         C_CONFIRM: [CallbackQueryHandler(cc_finish_cb, pattern=r"^ccfin:(?:save|draft)$"),
                     MessageHandler(filters.TEXT & ~filters.COMMAND, cc_confirm_text)]},
        persist,
        extra_fallbacks=[CallbackQueryHandler(cc_cancel_cb, pattern=r"^cccancel$")]))
    convs.append(_conv("lesson_add",
        [MessageHandler(filters.Regex(r"^➕ إضافة درس$"), la_start),
         MessageHandler(filters.Regex(r"^➕ درس آخر لنفس الدورة$"), la_again_start),
         CallbackQueryHandler(la_start_module_cb, pattern=r"^laquick:\d+:\d+$")],
        {L_COURSE: [CallbackQueryHandler(la_course_pick_cb, pattern=r"^la:course:\d+$"),
                    MessageHandler(filters.TEXT & ~filters.COMMAND, la_course)],
         L_MODULE: [CallbackQueryHandler(la_module_pick_cb, pattern=r"^la:module:(?:\d+|new|none)$"),
                    MessageHandler(filters.TEXT & ~filters.COMMAND, la_module)],
         L_MODULE_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, la_module_title)],
         L_TITLE: [CallbackQueryHandler(la_title_auto_cb, pattern=r"^la:title:auto$"),
                   CallbackQueryHandler(la_batch_titles_cb, pattern=r"^la:batch:start$"),
                   MessageHandler(filters.TEXT & ~filters.COMMAND, la_title)],
         L_BATCH_TITLES: [MessageHandler(filters.TEXT & ~filters.COMMAND, la_batch_titles)],
         L_TYPE: [CallbackQueryHandler(la_type_pick_cb, pattern=r"^la:type:(?:video|audio|photo|pdf|text)$")],
         L_CONTENT: [CallbackQueryHandler(la_add_type_cb, pattern=r"^la:addtype$"),
                     MessageHandler(filters.PHOTO | filters.VIDEO | filters.AUDIO |
                                    filters.VOICE | filters.Document.ALL, la_content_media),
                     MessageHandler(filters.TEXT & ~filters.COMMAND, la_content_text)]},
        persist))
    convs.append(_conv("exam_create",
        [MessageHandler(filters.Regex(r"^✨ إنشاء اختبار$|^(?:➕ Create Exam)$"), ec_start)],
        {E_COURSE: [CallbackQueryHandler(ec_course_pick_cb, pattern=r"^ec:course:\d+$"),
                    MessageHandler(filters.TEXT & ~filters.COMMAND, ec_course)],
         E_TITLE: [CallbackQueryHandler(ec_title_preset_cb, pattern=r"^ec:title:(?:short|final)$"),
                   MessageHandler(filters.TEXT & ~filters.COMMAND, ec_title)],
         E_DURATION: [CallbackQueryHandler(ec_settings_choice_cb, pattern=r"^ec:settings:(?:default|custom)$"),
                      CallbackQueryHandler(ec_duration_pick_cb, pattern=r"^ec:duration:0$"),
                      MessageHandler(filters.TEXT & ~filters.COMMAND, ec_duration)],
         E_PASS: [CallbackQueryHandler(ec_pass_pick_cb, pattern=r"^ec:pass:\d+$"),
                  MessageHandler(filters.TEXT & ~filters.COMMAND, ec_pass)],
         E_ATTEMPTS: [CallbackQueryHandler(ec_attempts_pick_cb, pattern=r"^ec:attempts:\d+$"),
                      MessageHandler(filters.TEXT & ~filters.COMMAND, ec_attempts)],
         E_FINAL: [CallbackQueryHandler(ec_final_pick_cb, pattern=r"^ec:final:[01]$"),
                   MessageHandler(filters.TEXT & ~filters.COMMAND, ec_final)],
         E_QTYPE: [MessageHandler(filters.TEXT & ~filters.COMMAND, ec_qtype)],
         E_QTEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, ec_qtext)],
         E_QOPTS: [MessageHandler(filters.TEXT & ~filters.COMMAND, ec_qopts)],
         E_QCORRECT: [CallbackQueryHandler(ec_correct_pick_cb, pattern=r"^ec:correct:[0-3]$"),
                      MessageHandler(filters.TEXT & ~filters.COMMAND, ec_qcorrect)],
         E_MOREQ: [MessageHandler(filters.TEXT & ~filters.COMMAND, ec_moreq)]},
        persist))
    convs.append(_conv("broadcast",
        [MessageHandler(filters.Regex(r"^📢 إرسال إعلان$|^(?:📢 Broadcast)$"), broadcast_start)],
        {BROADCAST: [MessageHandler(filters.TEXT & ~filters.COMMAND, broadcast_finish)]},
        persist))
    convs.append(_conv("paymethod_add",
        [MessageHandler(filters.Regex(r"^➕ إضافة وسيلة دفع$|^(?:➕ Add Payment Method)$"), pm_add_start)],
        {PM_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, pm_add_name)],
         PM_DETAILS: [MessageHandler(filters.TEXT & ~filters.COMMAND, pm_add_details)],
         PM_CURRENCIES: [MessageHandler(filters.TEXT & ~filters.COMMAND, pm_add_curr)],
         PM_FEE: [MessageHandler(filters.TEXT & ~filters.COMMAND, pm_add_fee)]},
        persist))
    convs.append(_conv("ai_chat",
        [MessageHandler(filters.Regex(btn_re("ai")), ai_start)],
        {AI_CHAT: [CallbackQueryHandler(ai_end_cb, pattern=r"^aiend$"),
                   CallbackQueryHandler(ai_home_cb, pattern=r"^aihome$"),
                   MessageHandler(filters.TEXT & ~filters.COMMAND, ai_chat_step)]},
        persist))
    # V13.9.3: كانت هاتان المحادثتان معرفتين بلا تسجيل — زر «➕ فصل مباشر» كان ميتاً تماماً
    convs.append(_conv("live_create",
        [MessageHandler(filters.Regex(r"^➕ فصل مباشر$|^(?:➕ Add Live Class)$"), lc_start)],
        {LIVE_COURSE: [MessageHandler(filters.TEXT & ~filters.COMMAND, lc_course)],
         LIVE_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, lc_title)],
         LIVE_LINK: [MessageHandler(filters.TEXT & ~filters.COMMAND, lc_link)],
         LIVE_TIME: [MessageHandler(filters.TEXT & ~filters.COMMAND, lc_time)]},
        persist))
    convs.append(_conv("assignment_create",
        [MessageHandler(filters.Regex(r"^➕ واجب جديد$|^(?:➕ New Assignment)$"), asg_start)],
        {ASG_COURSE: [CallbackQueryHandler(asg_course_cb, pattern=r"^asgc:"),
                      CallbackQueryHandler(asg_cancel_cb, pattern=r"^asgcancel$"),
                      MessageHandler(filters.TEXT & ~filters.COMMAND, asg_course)],
         ASG_TITLE: [CallbackQueryHandler(asg_cancel_cb, pattern=r"^asgcancel$"),
                     MessageHandler(filters.TEXT & ~filters.COMMAND, asg_title)],
         ASG_INSTR: [CallbackQueryHandler(asg_cancel_cb, pattern=r"^asgcancel$"),
                     MessageHandler(filters.TEXT & ~filters.COMMAND, asg_instr)],
         ASG_DUE: [CallbackQueryHandler(asg_cancel_cb, pattern=r"^asgcancel$"),
                   MessageHandler(filters.TEXT & ~filters.COMMAND, asg_due)]},
        persist))
    return convs

# ------------------------- حالات شبه المحادثة (تُطلق من أزرار شفافة) -------------------------
def _ps_payload_valid(payload):
    """حارس صحة حالة شبه المحادثة: يجب أن تكون قاموساً بمرحلة رقمية.
    يشفى حالات عالقة من نسخ قديمة (شكل مختلف) كانت تبتلع كل النصوص بعدها."""
    return isinstance(payload, dict) and isinstance(payload.get("stage"), int)


def _ps_expect(payload, *keys):
    """V15.0.0 — حارس حقول: الحالة قاموس يحوي المفاتيح المطلوبة، وإلا تُشال بأمان
    بدل انفجار KeyError صامت في معالجات لم يكن يغطيها الحارس القديم."""
    return isinstance(payload, dict) and all(k in payload for k in keys)


async def ps_lib_add(update, context, payload):
    """إضافة مادة مكتبة — كل المراحل هنا بلا استثناء (V14.6.1).

    الإصلاح الجذري: المرحلة الثالثة (المحتوى النصي/الملف) كانت تُعالج في
    media_handler الذي لا يستقبل النصوص أصلاً — فكانت رسالة المحتوى النصي
    تُبتلع صمتاً ولن يرد البوت بشيء (سبب «لا يمكنني اضافة مكتبة»).
    الآن: النص يعالج هنا، والملف في media_handler، والحالة العالقة تشفى ذاتياً."""
    msg = update.message
    # شفاء ذاتي: حالة قديمة تالفة من نسخة سابقة — تُشال برسالة واضحة بلا صمت
    if not _ps_payload_valid(payload):
        context.user_data.pop("ps:lib_add", None)
        await msg.reply_text("↩️ أُلغيت عملية قديمة معلّقة من جلسة سابقة.\n"
                             "ابدأ من جديد من زر «➕ إضافة مادة جديدة».")
        return
    if payload["stage"] == 1:
        t = (msg.text or "").strip()
        if len(t) < 2:
            await msg.reply_text("عنوان قصير، أعد الكتابة:")
            return
        context.user_data["ps:lib_add"] = {"stage": 2, "title": t[:150]}
        await msg.reply_text("اكتب وصفاً موجزاً للمادة (أو «-»):")
        return
    if payload["stage"] == 2:
        t = (msg.text or "").strip()
        context.user_data["ps:lib_add"] = {"stage": 3, "title": payload["title"],
                                           "description": "" if t == "-" else t[:1000]}
        await msg.reply_text("📎 أرفق الآن الملف (مستند PDF/Word، صورة، فيديو أو صوت) —\n"
                             "أو أرسل المحتوى نصاً مباشرة ليصبح كتاباً مصغراً يُقرأ داخل الأكاديمية\n"
                             "(الإلغاء: اكتب «إلغاء»).")
        return
    # المرحلة 3 عبر النص: المحتوى النصي يصبح كتاباً مصغراً يُقرأ داخل الأكاديمية.
    # الملفات (مستند/صورة/فيديو/صوت) تُعالج في media_handler كما هي.
    text_body = (msg.text or "").strip()
    if text_body and text_body not in CANCEL_WORDS:
        if len(text_body) < 60:
            await msg.reply_text("المحتوى النصي قصير جداً لكتاب مصغر — أرسل محتوى "
                                 "أطول (60 حرفاً على الأقل)، أو ملفاً، أو «إلغاء».")
            return
        context.user_data.pop("ps:lib_add", None)
        q("""INSERT INTO library_items(title,description,content,file_id,
            file_type,added_by,created_at) VALUES(?,?,?,?,?,?,?)""",
          (payload["title"], payload.get("description", ""), text_body,
           "", "text", update.effective_user.id, now()))
        await msg.reply_text("✅ أُضيفت المادة ككتاب مصغر يُقرأ داخل الأكاديمية "
                             "مباشرة — أصبحت متاحة لكل الطلاب الآن.", reply_markup=ADMIN_KB)
        return
    context.user_data.pop("ps:lib_add", None)
    await msg.reply_text("أُلغيت إضافة المادة. يمكنك البدء من جديد من زر «➕ إضافة مادة جديدة».",
                         reply_markup=ADMIN_KB)


PSEUDO = {
    "att_code": ps_att_code, "wd": ps_wd, "tkt_new": ps_tkt_new, "tkt_reply": ps_tkt_reply,
    "rev_comment": ps_rev_comment, "asub": ps_asub, "instr_apply": ps_instr_apply,
    "stu_search": ps_stu_search, "reject": ps_reject, "grade": ps_grade,
    "price_edit": ps_price_edit, "plan_edit": ps_plan_edit, "set_key": ps_set_key,
    "sub_extend": ps_sub_extend, "certm": ps_certm, "rate": ps_rate,
    "pm_details": ps_pm_details, "pm_currencies": ps_pm_currencies, "pm_fee": ps_pm_fee,
    "pm_name": ps_pm_name,
    "crej": ps_crej, "path_new": ps_path_new, "path_add": ps_path_add,
    "lib_add": ps_lib_add,
    # --- إضافات V5.1 ---
    "ban": ps_ban, "ins_add": ps_ins_add, "ins_rate": ps_ins_rate, "search": ps_search,
    "cedit": ps_cedit, "seats": ps_seats, "regw": ps_regw,
    "coupon": ps_coupon, "coupon_new": ps_coupon_new, "refund": ps_refund,
    "cert_code": ps_cert_code, "cert_revoke": ps_cert_revoke,
    "exq": ps_exq, "exq_edit": ps_exq_edit, "sup_add": ps_sup_add, "faq_new": ps_faq_new, "comp_new": ps_comp_new,
    "asub_file": ps_asub_file, "tkt_file": ps_tkt_file,
    "lesson_note": ps_lesson_note, "v12cert_reject": ps_v12cert_reject,
    "v12payout": ps_v12payout, "v12wd": ps_v12wd,
    "refpayout": ps_refpayout, "academy_chat": ps_academy_chat,
    "admin_chat_reply": ps_admin_chat_reply,
    "retake_fee": ps_retake_fee, "retake_refnum": ps_retake_refnum,
    # --- V15.1.0: نظام وسائل الدفع الملكي ---
    "pmadd": ps_pmadd, "pm_field": ps_pm_field, "payphone": ps_payphone,
}


# =====================================================================
#  V15.1.1 — إعدادات التحكم الملكية: مفتاح حماية لقطة الشاشة
#  إضافة معزولة تماماً: لا تلمس أي خدمة أو ميزة أو إجراء سابق لأي سبب كان.
#  * الحالة تُخزن في جدول academy_settings الموجود أصلاً — بلا أي جدول جديد.
#  * التطبيق فوري دون إعادة تشغيل: المكتبة تقرأ خريطة api_defaults الحية
#    عند كل إرسال (ExtBot._insert_defaults) — فنحدّثها فقط لا غير.
#  * كل إعفاء صريح معتمد سابقاً (قيمة الإيقاف الصريحة أو None) يبقى على
#    سلوكه الحالي كما هو، بلا أي تغيير إطلاقاً.
# =====================================================================
_SCREENSHOT_GUARD_KEY = "screenshot_guard"
_SCREENSHOT_GUARD = {"enabled": True}   # مصدر الحقيقة الحي — الافتراضي نفس سلوك الإصدارات السابقة


def _apply_screenshot_guard(bot, enabled: bool):
    """تطبيق الحالة على كائن Defaults الوحيد للبوت — تسري فوراً على كل الرسائل القادمة.
    (خاصية protect_content الرسمية ترفض التعديل بعد البناء، بينما خريطة api_defaults
    العامة تُقرأ حية في كل إرسال — فهي نقطة التطبيق الوحيدة الصحيحة.)"""
    d = getattr(bot, "defaults", None)
    if d is None:
        return
    try:
        d.api_defaults["protect_content"] = bool(enabled)
    except Exception as exc:
        log.warning("تعذر تطبيق حالة حماية لقطة الشاشة على Defaults: %s", exc)


def screenshot_guard_enabled() -> bool:
    """الحالة الحية الحالية للحماية."""
    return bool(_SCREENSHOT_GUARD["enabled"])


def guard_load_state(bot=None) -> bool:
    """استرجاع الحالة المحفوظة من قاعدة الأكاديمية (افتراضياً: مفعّلة كما في السابق).
    تُستدعى عند الإقلاع قبل أي إرسال حتى يبقى الإعداد ثابتاً بعد إعادة التشغيل."""
    try:
        enabled = (get_setting(_SCREENSHOT_GUARD_KEY, "1") != "0")
    except Exception:
        enabled = True
    _SCREENSHOT_GUARD["enabled"] = enabled
    if bot is not None:
        _apply_screenshot_guard(bot, enabled)
    return enabled


def _guard_card(enabled: bool):
    """البطاقة الملكية لشاشة إعدادات التحكم."""
    return elite_card(
        "إعدادات التحكم — حماية لقطة الشاشة",
        "المفتاح الملكي الوحيد للتحكم بحماية محتوى الأكاديمية بالكامل",
        [elite_stat("الحالة الآن",
                    "🔒 مفعّلة — لا يمكن التقاط الشاشة أو حفظ المحتوى" if enabled
                    else "🔓 متوقفة — يمكن التقاط الشاشة وحفظ المحتوى وإعادة الإرسال", "🛡️"),
         elite_stat("نطاق التأثير", "كل الرسائل الجديدة فوراً — دون إعادة تشغيل", "⚡"),
         elite_stat("الثبات", "الإعداد محفوظ ويبقى ثابتاً بعد إعادة تشغيل الأكاديمية", "💾")],
        ["✦ «إغلاق لقطة الشاشة» تمنع الحفظ والالتقاط وإعادة الإرسال لكل المحتوى المحمي.",
         "✦ «فتح لقطة الشاشة» تسمح بها مؤقتاً — ثم تُغلق من نفس هذه الشاشة متى شئت.",
         "✦ كل سياسة مشاركة معتمدة سابقاً تبقى كما هي — لا تتأثر بهذا المفتاح."],
        "أكاديمية لمحة التعليمية • إعدادات التحكم", icon="🎛")


def _guard_kb(enabled: bool):
    """أزرار التحكم الفاخرة — الخيار الحالي مُعلَّم بصرياً بلونه الملكي."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔒 إغلاق لقطة الشاشة" + ("  ✓ الحالية" if enabled else ""),
                              style="success" if enabled else "primary", callback_data="pcs:on")],
        [InlineKeyboardButton("🔓 فتح لقطة الشاشة" + ("  ✓ الحالية" if not enabled else ""),
                              style="danger" if not enabled else "primary", callback_data="pcs:off")],
        [InlineKeyboardButton("🔄 تحديث الحالة", style="primary", callback_data="pcs")],
    ])


async def admin_screenshot_guard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """فتح شاشة إعدادات التحكم من زر قسم النظام والأمان."""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ للإدارة فقط.", reply_markup=ADMIN_KB)
        return
    enabled = screenshot_guard_enabled()
    await lux_screen(update, _guard_card(enabled), kb=_guard_kb(enabled))


async def pcs_view_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """عرض/تحديث شاشة إعدادات التحكم من أزرارها."""
    qry = update.callback_query
    try:
        await qry.answer()
    except Exception:
        pass
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    enabled = screenshot_guard_enabled()
    await swap(qry, _guard_card(enabled), _guard_kb(enabled))


async def pcs_set_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تنفيذ الفتح/الإغلاق: حفظ فوري + تطبيق حي + تسجيل في سجل العمليات."""
    qry = update.callback_query
    try:
        await qry.answer()
    except Exception:
        pass
    if not is_admin(qry.from_user.id):
        await qry.answer("للإدارة فقط", show_alert=True)
        return
    enable = qry.data.endswith(":on")
    set_setting(_SCREENSHOT_GUARD_KEY, "1" if enable else "0")
    _SCREENSHOT_GUARD["enabled"] = enable
    _apply_screenshot_guard(context.bot, enable)
    alog(qry.from_user.id, "screenshot_guard", "protect_content",
         "enabled=1" if enable else "enabled=0")
    try:
        await qry.answer("🔒 أُغلقت لقطة الشاشة — الحماية سارية على كل الرسائل الجديدة الآن"
                         if enable else
                         "🔓 فُتحت لقطة الشاشة — يمكن الحفظ والالتقاط الآن", show_alert=True)
    except Exception:
        pass
    await swap(qry, _guard_card(enable), _guard_kb(enable))


# ------------------------- تنظيم لوحة الإدارة إلى مساحات عمل -------------------------
ADMIN_SECTION_BUTTONS = {
    "👥 إدارة المستخدمين": ("إدارة المستخدمين", ("students", "instructors", "supervisors"), [
        [KeyboardButton("👥 المستخدمون", style="primary"), KeyboardButton("👥 الطلاب", style="primary")], [KeyboardButton("🎓 المدربون", style="primary"), KeyboardButton("🛡 المشرفون", style="primary")], [KeyboardButton("🚫 المحظورون", style="primary")], [KeyboardButton("🔙 لوحة الإدارة", style="primary")]]),
    "🎓 الأكاديمية والدورات": ("الأكاديمية والدورات", ("courses", "exams"), [
        [KeyboardButton("📚 إدارة الدورات", style="primary"), KeyboardButton("✅ اعتماد الدورات", style="success")], [KeyboardButton("✨ إضافة دورة", style="primary"), KeyboardButton("➕ إضافة درس", style="primary")],
        [KeyboardButton("🧠 قاعة الاختبارات", style="primary"), KeyboardButton("✨ إنشاء اختبار", style="primary")], [KeyboardButton("📖 المكتبة الرقمية", style="primary"), KeyboardButton("🛤 المسارات التعليمية", style="primary")],
        [KeyboardButton("🔙 لوحة الإدارة", style="primary")]]),
    "💰 المالية والمدفوعات": ("المالية والمدفوعات", "payments", [
        [KeyboardButton("💳 المدفوعات", style="primary"), KeyboardButton("⚙️ إعدادات الدفع", style="primary")], [KeyboardButton("➕ إضافة وسيلة دفع", style="primary"), KeyboardButton("💼 الاشتراكات", style="primary")],
        [KeyboardButton("🎁 الإحالات والسحب", style="primary"), KeyboardButton("🎟️ الكوبونات", style="primary")], [KeyboardButton("🔙 لوحة الإدارة", style="primary")]]),
    "📣 التواصل والدعم": ("التواصل والدعم", ("tickets", "faq"), [
        [KeyboardButton("📢 إرسال إعلان", style="primary"), KeyboardButton("🎫 الدعم الفني", style="primary")], [KeyboardButton("❓ الأسئلة الشائعة", style="primary")], [KeyboardButton("🔙 لوحة الإدارة", style="primary")]]),
    "🏆 الشهادات والتقارير": ("الشهادات والتقارير", ("reports", "certs", "competitions"), [
        [KeyboardButton("🏆 الشهادات", style="primary"), KeyboardButton("🏁 المسابقات", style="primary")], [KeyboardButton("📊 التقارير", style="primary"), KeyboardButton("🧾 سجل العمليات", style="primary")], [KeyboardButton("🔙 لوحة الإدارة", style="primary")]]),
    "⚙️ النظام والأمان": ("النظام والأمان", "system", [
        [KeyboardButton("🛡️ النسخ الاحتياطي والاستعادة", style="primary")],
        [KeyboardButton("🛠️ أدوات النظام", style="primary"), KeyboardButton("🖥 مركز تشغيل الأكاديمية", style="primary")], [KeyboardButton("🧾 سجل العمليات", style="primary"), KeyboardButton("🛡 المشرفون", style="primary")], [KeyboardButton("🎛 إعدادات التحكم", style="primary")], [KeyboardButton("🔙 لوحة الإدارة", style="primary")]]),
    "🛡️ النسخ الاحتياطي والاستعادة": ("خزنة النسخ الاحتياطي", "system", [
        [KeyboardButton("🔓 فتح خزنة النسخ الاحتياطي", style="primary")], [KeyboardButton("🔙 لوحة الإدارة", style="primary")]]),
}

async def admin_section_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid=update.effective_user.id
    label=(update.message.text or "").strip()
    title, permission, rows=ADMIN_SECTION_BUTTONS[label]
    allowed = any(can(uid, key) for key in permission) if isinstance(permission, tuple) else can(uid, permission)
    if not is_admin(uid) and not allowed:
        await update.message.reply_text("⛔ لا تملك صلاحية هذه المساحة.", reply_markup=ADMIN_KB)
        return
    await lux_screen(
        update,
        elite_card(title, "مساحة عمل منظمة ضمن مركز القيادة", [],
                   ["✦ اختر الخدمة المطلوبة من القائمة أدناه.", "✦ جميع الأقسام تحتفظ بصلاحياتها وسجلاتها الحالية."],
                   "أكاديمية لمحة التعليمية • مساحة العمل الإدارية", icon="👑"),
        kb=ReplyKeyboardMarkup(rows, resize_keyboard=True,
                               input_field_placeholder=f"اختر قسماً من {title}"))


# ------------------------- القائمة النصية (آخر معالج — الأدنى أولوية) -------------------------
STUDENT_ACTIONS = {
    "resume": resume_action,
    "courses": student_courses_list, "my_courses": my_courses, "quizzes": student_exams,
    "certs": my_certificates, "wallet": wallet_view, "refer": referral_view,
    "subs": subs_view,
    "library": library_view, "paths": paths_view,
    "attend": attend_entry, "account": account_view, "support": support_view,
    "faq": faq_student_view, "comp": comp_student_view, "tops": tops_view,
    "chat": academy_chat_start,
    "search": search_view,
}

ADMIN_ACTIONS = {
    "👥 المستخدمون": admin_users, "👥 الطلاب": admin_students, "🎓 المدربون": admin_instructors,
    "📚 إدارة الدورات": admin_courses, "✅ اعتماد الدورات": admin_pending_courses,
    "📖 المكتبة الرقمية": admin_library, "🛤 المسارات التعليمية": admin_paths,
    "🧠 قاعة الاختبارات": admin_exams, "💳 المدفوعات": admin_payments,
    "⚙️ إعدادات الدفع": admin_pay_settings, "💼 الاشتراكات": admin_subs,
    "🎁 الإحالات والسحب": admin_referrals, "🏆 الشهادات": admin_certs,
    "📊 التقارير": admin_reports,
    "💬 محادثات الأعضاء": admin_chat_inbox,
    "🎫 الدعم الفني": admin_tickets, "🛠️ أدوات النظام": admin_system,
    "🎛 إعدادات التحكم": admin_screenshot_guard,
    "🚫 المحظورون": banned_list_view, "🛡 المشرفون": admin_supervisors,
    "🧾 سجل العمليات": admin_auditlog, "🎟️ الكوبونات": admin_coupons,
    "❓ الأسئلة الشائعة": admin_faq, "🏁 المسابقات": admin_competitions,
    "🔓 فتح خزنة النسخ الاحتياطي": backup_panel_view,
    # أسماء إنجليزية (اختيارية) لنفس الأقسام
    "👥 Students": admin_students, "🎓 Instructors": admin_instructors,
    "📚 Courses": admin_courses, "✅ Approvals": admin_pending_courses,
    "📝 Exams": admin_exams, "💳 Payments": admin_payments,
    "⚙️ Pay Settings": admin_pay_settings, "💼 Memberships": admin_subs,
    "🎁 Referrals": admin_referrals, "🏆 Certificates": admin_certs,
    "📊 Reports": admin_reports,
    "🎫 Support": admin_tickets, "🛠 System Tools": admin_system,
}

# خريطة صلاحيات أقسام لوحة الإدارة (المدير الكامل يملك الجميع؛ المشرف حسب مفتاحه)
PERM_SECTIONS = {
    "👥 المستخدمون": "students", "👥 الطلاب": "students", "🚫 المحظورون": "students", "🔍": "students",
    "🎓 المدربون": "instructors", "📚 إدارة الدورات": "courses", "✅ اعتماد الدورات": "courses",
    "🧠 قاعة الاختبارات": "exams", "💳 المدفوعات": "payments", "⚙️ إعدادات الدفع": "payments",
    "💼 الاشتراكات": "payments", "🎁 الإحالات والسحب": "payments", "🏆 الشهادات": "certs",
    "📊 التقارير": "reports", "📖 المكتبة الرقمية": "library", "🛤 المسارات التعليمية": "library",
    "🎫 الدعم الفني": "tickets",
    "🧾 سجل العمليات": "audit", "🎟️ الكوبونات": "coupons", "❓ الأسئلة الشائعة": "faq",
    "🏁 المسابقات": "competitions", "🛡 المشرفون": "supervisors", "🛠️ أدوات النظام": "system",
    "🎛 إعدادات التحكم": "system",
    "🛡️ النسخ الاحتياطي والاستعادة": "system", "🔓 فتح خزنة النسخ الاحتياطي": "system",
    "👥 Students": "students", "🎓 Instructors": "instructors", "📚 Courses": "courses",
    "✅ Approvals": "courses", "📝 Exams": "exams", "💳 Payments": "payments",
    "⚙️ Pay Settings": "payments", "💼 Memberships": "payments", "🎁 Referrals": "payments",
    "🏆 Certificates": "certs", "📊 Reports": "reports", "📚 Library": "library",
    "🎫 Support": "tickets", "🛠 System Tools": "system",
}

INSTRUCTOR_ACTIONS = {
    "📚 دوراتي": ins_courses, "📝 اختباراتي": ins_exams, "📋 واجباتي": ins_assignments,
    "🎥 الفصول المباشرة": ins_lives, "🗓 افتتاح حضور": ins_attend_open,
    "👥 طلابي": ins_students, "💰 مستحقاتي": wallet_view, "💳 بيانات السحب": ins_payout_info, "⭐ تقييماتي": ins_ratings,
    "📚 My Courses": ins_courses, "📝 My Exams": ins_exams, "📋 My Assignments": ins_assignments,
    "🎥 Live Classes": ins_lives, "🗓 Open Attendance": ins_attend_open,
    "👥 My Students": ins_students, "💰 My Dues": wallet_view, "💳 Payout Method": ins_payout_info, "⭐ My Ratings": ins_ratings,
}

TEXT_TO_BTN = {}
for _k, _pair in BTNS.items():
    TEXT_TO_BTN[_pair[0]] = _k
    TEXT_TO_BTN[_pair[1]] = _k


def _menu_keyboard_for(uid, s):
    r = role_of(uid)
    lang = (s["lang"] if s else "ar") or "ar"
    if r == "admin":
        return ADMIN_KB_EN if lang == "en" else ADMIN_KB
    if r == "instructor":
        return INSTRUCTOR_KB_EN if lang == "en" else INSTRUCTOR_KB
    if r == "supervisor":
        rows = []
        for label, (_title, permission, _buttons) in ADMIN_SECTION_BUTTONS.items():
            allowed = any(can(uid, key) for key in permission) if isinstance(permission, tuple) else can(uid, permission)
            if allowed:
                rows.append([KeyboardButton(label, style="primary")])
        if not rows:
            rows = [[KeyboardButton("☎️ التواصل مع الإدارة", style="primary")]]
        return ReplyKeyboardMarkup(rows, resize_keyboard=True)
    if r == "student" or r == "pending_instructor":
        return student_kb(lang, "student")
    return REGISTER_KB


# كل نصوص أزرار التنقل المعروفة — تُحذف ضغطة الزر بها فوراً لانتقال نظيف وفاخر
LUX_MENU_PRESS_TEXTS = set()
for _pair in BTNS.values():
    LUX_MENU_PRESS_TEXTS.update({_pair[0], _pair[1]})
LUX_MENU_PRESS_TEXTS.update(ADMIN_ACTIONS.keys())
LUX_MENU_PRESS_TEXTS.update(ADMIN_SECTION_BUTTONS.keys())
LUX_MENU_PRESS_TEXTS.update(INSTRUCTOR_ACTIONS.keys())
LUX_MENU_PRESS_TEXTS.update({ADMIN_HOME, INSTRUCTOR_HOME, STUDENT_HOME,
                             "🔙 لوحة الإدارة", "🏁 إنهاء إضافة الدروس",
                             "☎️ التواصل مع الإدارة", "🔐 الخزنة السيادية",
                             "📥 تراخيص التنزيل"})


def bot_for_update(update):
    try:
        return update.get_bot()
    except Exception:
        try:
            return update.effective_message.get_bot()
        except Exception:
            return None


async def _delete_message_quiet(bot, chat_id, message_id):
    """حذف رسالة بهدوء تام في الخلفية — يستخدم لتنظيف ضغطات الأزرار بلا تأخير."""
    try:
        if bot:
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        pass


async def menu_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    text = (msg.text or '').strip()
    uid = update.effective_user.id
    ud = context.user_data
    # الانتقال الفاخر: ضغطة الزر تختفي في الخلفية فوراً (V14.4.0 — بسرعة البرق:
    # الحذف لم يعد ينتظر في الطريق الحرج — المعالج يبدأ عمله في نفس اللحظة)
    if text in LUX_MENU_PRESS_TEXTS:
        asyncio.create_task(_delete_message_quiet(bot_for_update(update), msg.chat_id, msg.message_id))
    # حالات الخزنة السيادية وطلبات تراخيص التنزيل
    if ud.get("vault_wait_password"):
        await vault_password_input(update, context); return
    if ud.get("vault_wait_new_password"):
        await vault_set_password_input(update, context); return
    if ud.get("dl_wait_reference"):
        await download_reference_input(update, context); return
    s = None if is_admin(uid) else get_student(uid)
    if s and is_banned(uid):
        await msg.reply_text("⛔ حسابك موقوف. تواصل مع الدعم الفني.")
        return
    # حد الاستخدام (حماية من الإغراق) — مع رد لطيف بدل الصمت التام (V14.8.0)
    if not rate_ok(uid):
        await rate_nudge(update)
        return
    if text == "🔐 الخزنة السيادية" and is_admin(uid):
        await vault_entry(update, context); return
    if text == "📥 تراخيص التنزيل" and is_admin(uid):
        rows=q("SELECT r.id,s.full_name,c.title FROM course_download_requests r JOIN students s ON s.id=r.student_id JOIN courses c ON c.id=r.course_id WHERE r.status='pending' ORDER BY r.id DESC LIMIT 30",fetch="all")
        kb=[[InlineKeyboardButton(f"#{r['id']} · {r['full_name'][:14]} · {r['title'][:18]}", style="primary",callback_data=f"dladmin:{r['id']}")] for r in rows]
        kb.insert(0,[InlineKeyboardButton("⚙️ تهيئة الترخيص من صفحة الدورة", style="primary",callback_data="noop")])
        await lux_screen(update, "📥 مركز تراخيص التنزيل\nاختر طلباً لمراجعته أو افتح الدورة من إدارة الدورات لضبط السعر والمدة والحد.", InlineKeyboardMarkup(kb) if kb else None); return
    if ud.get("dl_policy_edit_field") and is_admin(uid):
        field = ud.get("dl_policy_edit_field")
        cid = int(ud.get("dl_policy_draft_course") or 0)
        raw = (text or "").strip().replace(",", "").replace("٬", "")
        draft = ud.get("dl_policy_draft") or {}
        try:
            if not course_by_id(cid):
                raise ValueError("course")
            if field == "price":
                value = float(raw)
                if not math.isfinite(value) or value < 0 or value > 100000000:
                    raise ValueError("price")
                draft["price"] = value
            elif field == "days":
                value = int(raw)
                if not 1 <= value <= 3650:
                    raise ValueError("days")
                draft["duration_days"] = value
            elif field == "limit":
                value = int(raw)
                if not 1 <= value <= 100:
                    raise ValueError("limit")
                draft["download_limit"] = value
            else:
                raise ValueError("field")
            ud["dl_policy_draft"] = draft
            ud.pop("dl_policy_edit_field", None)
            await _show_policy_editor(msg, cid, context)
        except Exception:
            labels = {"price": "الرسوم", "days": "مدة الصلاحية", "limit": "عدد التنزيلات"}
            guidance = {"price": "أدخل رقماً موجباً، ويمكن استخدام الكسور. مثال: 1500",
                        "days": "أدخل عدداً صحيحاً من 1 إلى 3650 يوماً.",
                        "limit": "أدخل عدداً صحيحاً من 1 إلى 100 تنزيل."}
            await msg.reply_text(elite_card("القيمة غير صالحة", f"لم يتم تغيير {labels.get(field, 'الإعداد')}.",
                [elite_stat("الدورة", course_by_id(cid)["title"][:40] if course_by_id(cid) else "غير متاحة", "📚")],
                [guidance.get(field, "أعد المحاولة."), "لم يتم حفظ أي تغيير بعد."], "أكاديمية لمحة التعليمية  •  التحقق من المدخلات"), parse_mode=ParseMode.HTML)
        return
    if text == "🔙 لوحة الإدارة" and is_admin(uid):
        await admin_panel_msg(update, context)
        return
    if text == "🔙 لوحة الإدارة" and role_of(uid) == "supervisor":
        await msg.reply_text("🛡 مساحة المشرف", reply_markup=_menu_keyboard_for(uid, s))
        return
    if text == "🏁 إنهاء إضافة الدروس" and (is_admin(uid) or can_teach(uid)):
        await msg.reply_text("تم إنهاء إضافة الدروس. يمكنك متابعة إدارة الأكاديمية من القائمة.",
                             reply_markup=_menu_keyboard_for(uid, s))
        return
    if text in ADMIN_SECTION_BUTTONS and (is_admin(uid) or role_of(uid) == "supervisor"):
        await admin_section_menu(update, context)
        return
    # 1) إلغاء شامل
    if text in CANCEL_WORDS:
        clear_pseudo(context)
        ud.pop("payment_course", None)
        ud.pop("payment_plan", None)
        ud.pop("coupon", None)
        ud.pop("lamhah_content_edit", None)
        await msg.reply_text("تم الإلغاء. كيف أخدمك؟", reply_markup=_menu_keyboard_for(uid, s))
        return
    # 2) تعديل بيانات الدورة/الوحدة/الدرس — مع إعادة فحص ملكية الدورة عند الحفظ.
    if ud.get("lamhah_content_edit"):
        if await _content_edit_text(update, context):
            return
    # 3) حالات شبه المحادثة النشطة (تُلتقط قبل أي شيء آخر)
    for key in list(ud.keys()):
        if isinstance(key, str) and key.startswith("ps:"):
            fn = PSEUDO.get(key[3:])
            if fn:
                await fn(update, context, ud[key])
                return
    # 3) انتظار إثبات دفع
    if ud.get("payment_course") or ud.get("payment_plan"):
        await msg.reply_text("📤 في انتظار إثبات الدفع: أرسل صورة الإيصال أو ملف PDF هنا، أو اكتب «إلغاء».")
        return
    # 4) رمز شهادة مُرسل وحده بدون أمر (LMHA-XXXXXXX)
    if re.match(r"^LMHA-[A-Z0-9]{5,12}$", text.upper()):
        await _verify_and_reply(update, text)
        return
    r = role_of(uid)
    is_supervisor = bool(s and s["role"] == "supervisor")
    if text in ("🖥 مركز تشغيل الأكاديمية", "🖥 System Control") and r == "admin":
        await ops_command(update, context)
        return
    # 5) أزرار لوحة الإدارة (للمدير والمشرف فقط — الطالب يمر للأزرار الطلابية)
    if text in ADMIN_ACTIONS and (r == "admin" or is_supervisor):
        fn = ADMIN_ACTIONS[text]
        if fn is None:
            await msg.reply_text("هذا القسم يُدار من خلال محادثة — استخدم الأمر المخصص له في القائمة.")
            return
        key = PERM_SECTIONS.get(text, "")
        if r != "admin" and not can(uid, key):
            await msg.reply_text("⛔ لا تملك صلاحية هذا القسم.")
            return
        await fn(update, context)
        return
    if text in (ADMIN_HOME, "👑 Admin Panel") and r == "admin":
        await admin_panel_msg(update, context)
        return
    if r == "admin":
        await msg.reply_text(
            "👑 هذا حساب الإدارة — لا حاجة لأي كتابة حرة هنا إطلاقاً.\n"
            "✨ كل العمليات تُنفَّذ من أزرار لوحة الإدارة بالأسفل، ومنها:\n"
            "📖 المكتبة الرقمية ← زر «➕ إضافة مادة جديدة».\n"
            "🛤 المسارات التعليمية ← زر «➕ إنشاء مسار جديد».\n"
            "💡 اضغط الزر المناسب وسيوجّهك البوت خطوة بخطوة فوراً.",
            reply_markup=ADMIN_KB)
        return
    # 6) أزرار المدرب
    if can_teach(uid) and text in INSTRUCTOR_ACTIONS:
        await INSTRUCTOR_ACTIONS[text](update, context)
        return
    if text in (INSTRUCTOR_HOME, "🧑‍🏫 Instructor Panel") and can_teach(uid):
        await ins_panel(update, context)
        return
    if text in (STUDENT_HOME, "🔙 Student Mode") and r == "admin":
        await msg.reply_text("⛔ حساب الإدارة لا يفتح واجهة الطالب.", reply_markup=ADMIN_KB)
        return
    if text in (STUDENT_HOME, "🔙 Student Mode") and r == "instructor":
        await msg.reply_text("واجهة الطالب 👇",
                             reply_markup=student_kb((s["lang"] if s else "ar") or "ar", r))
        return
    # 7) أزرار الطالب حصرية لحساب الطالب؛ لا تُعرض ولا تُنفذ للأدوار المحولة.
    if r == "supervisor":
        if text in ADMIN_SECTION_BUTTONS:
            await admin_section_menu(update, context)
            return
        if text == "☎️ التواصل مع الإدارة":
            await support_view(update, context)
            return
        await msg.reply_text("🛡 هذا حساب مشرف. استخدم الأقسام المتاحة في قائمتك فقط.",
                             reply_markup=_menu_keyboard_for(uid, s))
        return
    if r == "instructor":
        await msg.reply_text("🧑‍🏫 هذا حساب مدرب. استخدم أدوات لوحة المدرب فقط.",
                             reply_markup=INSTRUCTOR_KB)
        return
    if r == "student" or r == "pending_instructor":
        if s:
            key = TEXT_TO_BTN.get(text)
            if key:
                fn = STUDENT_ACTIONS.get(key)
                if fn:
                    await fn(update, context)
                    return
            await msg.reply_text("لم أفهم الطلب 🤔\nاختر قسماً من القائمة بالأسفل 👇",
                                 reply_markup=student_kb(s["lang"] or "ar", r))
            return
    # 8) زائر غير مسجل
    name = get_setting("bot_name", DEFAULT_BOT_NAME)
    await msg.reply_text(
        f"🎓 أهلاً بك في {name}!\nللانضمام اضغط «✍️ التسجيل والانضمام» 👇",
        reply_markup=REGISTER_KB)

# ------------------------- موجّه الأزرار الشفافة -------------------------
async def noop_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()


async def subsback_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    plans = q("SELECT * FROM sub_plans WHERE enabled=1 ORDER BY tier", fetch="all")
    kb = [[InlineKeyboardButton(f"✦ {p['name']} — {money(p['price']) if p['price'] else 'مجانية'}", callback_data=f"subspreview:{p['id']}")]
          for p in plans]
    await swap(qry, elite_card("مركز العضويات الفاخرة", "اختر خطة من الأزرار أدناه",
                               [], ["✦ كل عضوية تفتح دوراتها المشمولة تلقائياً طوال مدة الاشتراك."],
                               "أكاديمية لمحة التعليمية • العضويات", icon="👑"),
               InlineKeyboardMarkup(kb) if kb else None)


async def admstu_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    await qry.answer()
    await admin_students(update, context)


# =====================================================================
# V12.3 — الخزنة السيادية + تراخيص تنزيل الدورات
# =====================================================================
import hashlib as _hashlib, hmac as _hmac, secrets as _secrets

_RESET_RUNNING = False  # قفل تنفيذ التصفير: لا تصفيران متوازيان ولا ضغطة مزدوجة


_COUNTERS_CACHE = {}          # name -> (expire_ts, value)
_COUNTERS_TTL = 20            # ثوانٍ — عدادات اللوحات تُحسب من جديد كل فتح بلا داعٍ


def cached_counter(name, fn):
    """قيمة عداد مخزنة مؤقتاً بعمر قصير — تُقص الرحلات المتكررة للقاعدة."""
    now_ts = time.time()
    hit = _COUNTERS_CACHE.get(name)
    if hit and hit[0] > now_ts:
        return hit[1]
    value = fn()
    _COUNTERS_CACHE[name] = (now_ts + _COUNTERS_TTL, value)
    return value


def _vault_hash(password, salt=None):
    salt = salt or _secrets.token_hex(16)
    digest = _hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 310000).hex()
    return salt + "$" + digest

def _vault_verify(password):
    stored = get_setting("vault_password_hash", "")
    if not stored or "$" not in stored: return False
    salt, digest = stored.split("$", 1)
    return _hmac.compare_digest(_vault_hash(password, salt).split("$",1)[1], digest)

def _vault_log(uid, action, target_type="", target_id=0, details=""):
    q("INSERT INTO vault_audit(admin_telegram_id,action,target_type,target_id,details,created_at) VALUES(?,?,?,?,?,?)",
      (uid, action, target_type, int(target_id or 0), str(details)[:500], now()))

async def vault_entry(update, context):
    uid=update.effective_user.id
    if not is_admin(uid):
        await update.effective_message.reply_text("⛔ هذه المنطقة محجوبة عن غير المدير الرئيسي."); return
    lock_until=context.user_data.get("vault_lock_until",0)
    if lock_until>time.time():
        await update.effective_message.reply_text(f"🔒 تم إيقاف المحاولة مؤقتاً. حاول بعد {int(lock_until-time.time())} ثانية."); return
    configured=bool(get_setting("vault_password_hash",""))
    if not configured:
        context.user_data["vault_wait_new_password"]=True
        await update.effective_message.reply_text("🔐 الخزنة السيادية\n\nلم تُنشأ كلمة مرور مستقلة بعد. أرسل كلمة مرور قوية من 12 حرفاً على الأقل. لا تستخدم كلمة مرور حساب تيليجرام.")
        return
    context.user_data["vault_wait_password"]=True
    await update.effective_message.reply_text("🔒 منطقة محظورة\nأدخل كلمة مرور الخزنة المستقلة للمتابعة:", reply_markup=ReplyKeyboardMarkup([[KeyboardButton("إلغاء", style="danger")]],resize_keyboard=True,one_time_keyboard=True))

async def vault_password_input(update, context):
    uid=update.effective_user.id; password=(update.message.text or "").strip()
    try: await update.message.delete()
    except Exception: pass
    context.user_data.pop("vault_wait_password",None)
    if password in CANCEL_WORDS:
        await update.message.reply_text("تم إلغاء الدخول إلى الخزنة.",reply_markup=ADMIN_KB); return
    if not is_admin(uid) or not await asyncio.to_thread(_vault_verify, password):
        attempts=int(context.user_data.get("vault_failed_attempts",0))+1
        context.user_data["vault_failed_attempts"]=attempts
        if attempts>=5:
            context.user_data["vault_lock_until"]=time.time()+600
            context.user_data["vault_failed_attempts"]=0
            await update.message.reply_text("⛔ تجاوزت عدد المحاولات. تم قفل الخزنة لمدة 10 دقائق.",reply_markup=ADMIN_KB)
        else:
            await update.message.reply_text(f"⛔ كلمة المرور غير صحيحة. المحاولات المتبقية: {5-attempts}.",reply_markup=ADMIN_KB)
        return
    context.user_data.pop("vault_failed_attempts",None)
    context.user_data["vault_unlocked_until"]=time.time()+300
    _vault_log(uid,"vault_unlocked")
    await vault_dashboard(update,context)

async def vault_set_password_input(update, context):
    uid=update.effective_user.id; password=(update.message.text or "").strip()
    try: await update.message.delete()
    except Exception: pass
    context.user_data.pop("vault_wait_new_password",None)
    if not is_admin(uid): return
    if len(password)<12 or len(password)>128:
        await update.message.reply_text("كلمة المرور يجب أن تكون بين 12 و128 حرفاً. أعد المحاولة.")
        context.user_data["vault_wait_new_password"]=True; return
    set_setting("vault_password_hash", await asyncio.to_thread(_vault_hash, password))
    _vault_log(uid,"vault_password_created")
    context.user_data["vault_unlocked_until"]=time.time()+300
    await update.message.reply_text("✅ تم إنشاء كلمة مرور الخزنة وتخزين بصمتها الآمنة. لا يمكن استرجاع النص الأصلي.")
    await vault_dashboard(update,context)

async def vault_dashboard(update, context):
    uid=update.effective_user.id
    if not is_admin(uid) or context.user_data.get("vault_unlocked_until",0)<time.time():
        await update.effective_message.reply_text("🔒 انتهت جلسة الخزنة. أعد المصادقة."); return
    kb=InlineKeyboardMarkup([
      [InlineKeyboardButton("🗑 حذف دورة محددة", style="danger",callback_data="vault:courses")],
      [InlineKeyboardButton("🏅 حذف شهادة محددة", style="danger",callback_data="vault:certs")],
      [InlineKeyboardButton("👤 حذف مستخدم محدد", style="danger",callback_data="vault:users")],
      [InlineKeyboardButton("⚡ تصفير الأكاديمية بالكامل", style="danger",callback_data="vault:reset")],
      [InlineKeyboardButton("🔐 قفل الخزنة الآن", style="primary",callback_data="vault:lock")]])
    await update.effective_message.reply_text(elite_card("الخزنة السيادية","منطقة عمليات حساسة — جلسة مصادقة مؤقتة",[],[
      "✦ حذف انتقائي للدورات والشهادات والمستخدمين.",
      "✦ تصفير شامل للبيانات التعليمية مع الاحتفاظ بالمدير والإعدادات ووسائل الدفع وكلمة مرور الخزنة.",
      "✦ نسخة احتياطية إلزامية، وتأكيدان قبل العمليات النهائية.",
      "✦ تنتهي الجلسة تلقائياً بعد خمس دقائق."],"أكاديمية لمحة التعليمية • منطقة العمليات الحساسة", icon="🔐"),reply_markup=kb,parse_mode=ParseMode.HTML)

async def vault_cb(update, context):
    qy=update.callback_query; uid=qy.from_user.id; data=qy.data.split(":",1)[1] if ":" in qy.data else ""
    if not is_admin(uid) or context.user_data.get("vault_unlocked_until",0)<time.time():
        await qy.answer("الخزنة مغلقة أو انتهت الجلسة",show_alert=True); return
    await qy.answer()
    if data=="lock":
        context.user_data.pop("vault_unlocked_until",None); await qy.message.reply_text("🔒 تم قفل الخزنة.",reply_markup=ADMIN_KB); return
    if data in ("courses","certs","users"):
        table={"courses":"courses","certs":"certificates","users":"students"}[data]
        cols={"courses":"id,title","certs":"id,code","users":"id,full_name"}[data]
        where=" WHERE COALESCE(role,'')!='admin'" if data=="users" else ""
        rows=q(f"SELECT {cols} FROM {table}{where} ORDER BY id DESC LIMIT 30",fetch="all")
        if not rows: await qy.message.reply_text("لا توجد سجلات للحذف."); return
        buttons=[]
        buttons.append([InlineKeyboardButton("🧨 حذف جميع السجلات في هذا القسم", style="danger",callback_data=f"vault:deleteall:{data}")])
        for r in rows:
            label=(r[1] or "")[:32]
            buttons.append([InlineKeyboardButton(f"#{r[0]} · {label}",callback_data=f"vault:pick:{data}:{r[0]}")])
        await qy.message.reply_text("اختر السجل المطلوب حذفه:",reply_markup=InlineKeyboardMarkup(buttons)); return
    if data.startswith("deleteall:"):
        kind=data.split(":",1)[1]
        kb=InlineKeyboardMarkup([[InlineKeyboardButton("🧨 أؤكد حذف الجميع", style="danger",callback_data=f"vault:confirmall:{kind}")],[InlineKeyboardButton("إلغاء", style="danger",callback_data="vault:back")]])
        await qy.message.reply_text("⚠️ هذا سيحذف جميع السجلات من القسم المحدد نهائياً بعد إنشاء نسخة احتياطية. هل تؤكد؟",reply_markup=kb); return
    if data.startswith("confirmall:"):
        kind=data.split(":",1)[1]
        backup=backup_db("vault_before_bulk_delete")
        if not backup: await qy.message.reply_text("تعذر إنشاء نسخة احتياطية" + (f" (السبب: {BACKUP_LAST_ERROR})" if BACKUP_LAST_ERROR else "") + "؛ أُلغي الحذف."); return
        try:
            if kind=="courses":
                ids=[r[0] for r in q("SELECT id FROM courses",fetch="all")]
                for ident in ids: _delete_course_safely(ident, make_backup=False)
            elif kind=="users":
                ids=[r[0] for r in q("SELECT id FROM students WHERE telegram_id!=? AND COALESCE(role,'')!='admin'",(ADMIN_ID,),"all")]
                for ident in ids: _delete_student_safely(ident, make_backup=False)
            elif kind=="certs":
                con=sqlite3.connect(DB,timeout=60); con.row_factory=sqlite3.Row; con.execute("PRAGMA foreign_keys=ON"); con.execute("BEGIN IMMEDIATE")
                for t in [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]:
                    for fk in con.execute(f'PRAGMA foreign_key_list("{t}")'):
                        if fk["table"]=="certificates": con.execute(f'DELETE FROM "{t}" WHERE "{fk["from"]}" IN (SELECT id FROM certificates)')
                con.execute("DELETE FROM certificates"); con.commit(); con.close()
            _vault_log(uid,"bulk_delete_"+kind,kind,0,"backup="+os.path.basename(backup))
            await qy.message.reply_text("✅ اكتمل الحذف الجماعي بنجاح.")
        except Exception as exc:
            log.exception("Vault bulk delete failed")
            await qy.message.reply_text("❌ لم تكتمل العملية: "+str(exc)[:220])
        return
    if data.startswith("pick:"):
        _,kind,sid=data.split(":")
        labels={"courses":"الدورة ومحتواها التعليمي","certs":"الشهادة المحددة","users":"حساب المستخدم وبياناته المرتبطة"}
        kb=InlineKeyboardMarkup([[InlineKeyboardButton("⚠️ تأكيد العملية", style="danger",callback_data=f"vault:confirm:{kind}:{sid}")],[InlineKeyboardButton("إلغاء", style="danger",callback_data="vault:back")]])
        await qy.message.reply_text(f"تأكيد نهائي: هل تريد حذف {labels[kind]} رقم #{sid}؟ سيتم إنشاء نسخة احتياطية أولاً.",reply_markup=kb); return
    if data.startswith("confirm:"):
        _,kind,sid=data.split(":"); sid=int(sid)
        backup=backup_db("vault_before_delete")
        if not backup: await qy.message.reply_text("تعذر إنشاء نسخة احتياطية" + (f" (السبب: {BACKUP_LAST_ERROR})" if BACKUP_LAST_ERROR else "") + "؛ أُلغيت العملية."); return
        try:
            if kind=="courses": _delete_course_safely(sid)
            elif kind=="users": _delete_student_safely(sid)
            elif kind=="certs":
                con=sqlite3.connect(DB,timeout=60); con.row_factory=sqlite3.Row; con.execute("PRAGMA foreign_keys=ON"); con.execute("BEGIN IMMEDIATE")
                for t in [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]:
                    for fk in con.execute(f'PRAGMA foreign_key_list("{t}")'):
                        if fk["table"]=="certificates": con.execute(f'DELETE FROM "{t}" WHERE "{fk["from"]}"=?',(sid,))
                con.execute("DELETE FROM certificates WHERE id=?",(sid,)); con.commit(); con.close()
            else: raise ValueError("نوع غير مدعوم")
            _vault_log(uid,"delete_"+kind,kind,sid,"backup="+os.path.basename(backup))
            await qy.message.reply_text("✅ اكتملت العملية بنجاح بعد النسخ الاحتياطي.")
        except Exception as exc:
            log.exception("Vault delete failed")
            await qy.message.reply_text("❌ لم تُعتمد العملية وتم التراجع عنها: "+str(exc)[:250])
        return
    if data=="reset":
        kb=InlineKeyboardMarkup([[InlineKeyboardButton("أؤكد التصفير الشامل", style="danger",callback_data="vault:reset_confirm")],[InlineKeyboardButton("إلغاء", style="danger",callback_data="vault:back")]])
        await qy.message.reply_text("⚠️ تصفير شامل: حذف كل الطلاب والمدربين والدورات والدروس والوحدات والاختبارات والنتائج والشهادات والاشتراكات والمحافظ والحضور والطلبات والسجلات التعليمية. سيبقى المدير الرئيسي وإعدادات البوت ووسائل الدفع وكلمة مرور الخزنة، ويعاد بذر المحتوى الحقيقي للمكتبة الرقمية والمسارات التعليمية تلقائياً. لا يمكن التراجع إلا باستعادة النسخة الاحتياطية. هل تؤكد؟",reply_markup=kb); return
    if data=="reset_confirm":
        # ─── قفل تنفيذ: لا تصفير مزدوج مهما كان الضغط أو تعدد المديرين ───
        global _RESET_RUNNING
        if _RESET_RUNNING:
            await qy.answer("تصفير قيد التنفيذ فعلاً — انتظر اكتماله أولاً", show_alert=True)
            return
        _RESET_RUNNING=True
        context.user_data.pop("vault_unlocked_until",None)
        try:
            await qy.message.reply_text(elite_card("جارٍ التصفير الشامل الآن", "عملية مؤمَّنة على ثلاث مراحل",
                [elite_stat("المرحلة","نسخة احتياطية إلزامية ثم حذف داخل معاملة واحدة ثم فحص اتساق","◆")],
                ["لن يتغير أي شيء إلا بعد اكتمال المعاملة اعتماداً كاملاً.",
                 "التصفير يجري في خيط عمل مستقل — البوت يستجيب طوال العملية."],
                "أكاديمية لمحة التعليمية • التصفير المؤمَّن"), parse_mode=ParseMode.HTML)
            # المرحلة 1: النسخة الاحتياطية خارج حلقة الأحداث (لا تجميد للبوت)
            # backup_db يعيد المحاولة داخلياً 4 مرات (2 عبر Pool + 2 اتصال مباشر).
            backup = await asyncio.to_thread(backup_db, "vault_before_full_academy_reset")
            if not backup:
                await asyncio.sleep(2.0)
                backup = await asyncio.to_thread(backup_db, "vault_before_full_academy_reset")
            if not backup:
                await qy.message.reply_text("أُلغي التصفير: تعذر إنشاء نسخة احتياطية سليمة قبل البدء"
                    + (f" (السبب: {BACKUP_LAST_ERROR})" if BACKUP_LAST_ERROR else "")
                    + ". لم تُمس قاعدة البيانات بشيء. أعد المحاولة؛ وإن تكرر راجع سجلات النسخ الاحتياطي.")
                return
            # المرحلة 2: الحذف داخل معاملة واحدة ذرّية في خيط عامل
            step_box=["النسخة الاحتياطية"]; tables_count=0
            for attempt in (1, 2):
                try:
                    tables_count=await asyncio.to_thread(_run_reset_tx, step_box)
                    break
                except (sqlite3.OperationalError, sqlite3.IntegrityError) as exc:
                    # أخطاء التشغيل وتضارب الكتابة المتزامنة كلاهما يعاد — التصفير لا يفشل بضغطة حية
                    log.warning("محاولة تصفير %d فشلت بخطأ قابل لإعادة المحاولة: %s", attempt, exc)
                    if attempt==1:
                        await asyncio.sleep(1.5)  # انتظار غير متزامن: لا تجميد للحلقة
                        continue
                    await qy.message.reply_text("فشل التصفير عند خطوة «"+step_box[0]+"» وتم التراجع عن كل التغييرات — القاعدة كما كانت تماماً."
                        "\nالسبب التقني: "+str(exc)[:200]
                        +"\nالنسخة الاحتياطية قبل التصفير محفوظة: "+os.path.basename(backup)
                        +"\nأعد المحاولة؛ وإن تكرر أرسل لقطة من هذه الرسالة للدعم الفني.")
                    return
                except Exception as exc:
                    log.exception("Full academy reset failed")
                    await qy.message.reply_text("فشل التصفير عند خطوة «"+step_box[0]+"» وتم التراجع عن كل التغييرات — القاعدة كما كانت تماماً."
                        "\nالسبب التقني: "+str(exc)[:200]
                        +"\nالنسخة الاحتياطية قبل التصفير محفوظة: "+os.path.basename(backup)
                        +"\nجرب مرة أخرى؛ وإن تكرر أرسل لقطة من هذه الرسالة للدعم الفني.")
                    return
            # المرحلة 3: ما بعد الاعتماد — خارج المعاملة: أي خطأ هنا لا يلغي التصفير الناجح
            try: _vault_log(uid,"full_academy_reset","academy",0,f"backup={os.path.basename(backup)};tables={tables_count}")
            except Exception: log.exception("تسجيل عملية التصفير في سجل الخزنة فشل (بعد نجاح التصفير)")
            # إعادة بذر المحتوى الحقيقي فوراً بعد التصفير (V14.6.1): لا مكتبة فارغة ولا
            # مسارات فارغة بعد العودة لنقطة البداية — المحتوى الملكي جاهز خلال ثوانٍ.
            _nlib = _npaths = 0
            _seed_note = ""
            try:
                _nlib, _npaths = lseed.seed_real_content(q, now)
            except Exception as _sexc:
                log.exception("إعادة بذر المحتوى بعد التصفير فشلت (التصفير نفسه مكتمل)")
                _seed_note = ("⚠️ تعذر البذر التلقائي للمحتوى الآن (السبب: "
                              + str(_sexc)[:140] + ").\n"
                              "أعد تشغيل البوت وسيُبذر تلقائياً — أو أضف موادك مباشرة من "
                              "«📖 المكتبة الرقمية» و«🛤 المسارات التعليمية» بالأزرار.")
            if not _seed_note and (_nlib or _npaths):
                _seed_note = (f"📖 أُعيد بذر المحتوى الحقيقي تلقائياً: {_nlib} مادة في المكتبة "
                              f"الرقمية و{_npaths} مسارات تعليمية — جاهزة الآن.")
            elif not _seed_note:
                _seed_note = ("📖 محتوى المكتبة والمسارات جاهز — وأزرار الإضافة فعّالة "
                              "دائماً من «📖 المكتبة الرقمية» و«🛤 المسارات التعليمية».")
            try:
                await qy.message.reply_text(elite_card("تمت إعادة الأكاديمية إلى نقطة البداية", "التصفير الشامل اكتمل بنجاح",
                    [elite_stat("الجداول المعالجة", tables_count, "▤"),
                     elite_stat("النسخة الاحتياطية", os.path.basename(backup), "◆")],
                    ["حُفظ المدير الرئيسي والإعدادات ووسائل الدفع وكلمة مرور الخزنة وسجلات التدقيق.",
                     _seed_note,
                     "أُغلقت الخزنة تلقائياً — عدادات المعرفات بدأت من جديد في الوضعين."],
                    "أكاديمية لمحة التعليمية • التصفير المؤمَّن", icon="⚡"), reply_markup=ADMIN_KB, parse_mode=ParseMode.HTML)
            except Exception:
                # النجاح حقيقي وسبق الإشعار — فشل إرسال الرسالة لا يجعل العملية «فاشلة»
                log.exception("تعذر إرسال رسالة نجاح التصفير (التصفير نفسه مكتمل)")
        finally:
            _RESET_RUNNING=False
        return
    if data=="back": await vault_dashboard(update,context)

async def download_request_cb(update, context):
    qy=update.callback_query; await qy.answer()
    uid=qy.from_user.id; st=get_student(uid)
    if not st: await qy.message.reply_text("سجل الدخول أولاً."); return
    try: cid=int(qy.data.split(":")[1])
    except: return
    course=course_by_id(cid)
    if not course or course["approval"]!="approved" or not course["is_published"]:
        await qy.message.reply_text("الدورة غير متاحة للتنزيل حالياً."); return
    enrolled=q("SELECT 1 FROM enrollments WHERE student_id=? AND course_id=? AND status='active'",(st["id"],cid),"one")
    if not enrolled:
        await qy.message.reply_text("يلزم الالتحاق بالدورة أولاً قبل طلب ترخيص تنزيلها."); return
    policy=q("SELECT * FROM course_download_policies WHERE course_id=? AND enabled=1",(cid,),"one")
    if not policy:
        await qy.message.reply_text("📥 التنزيل لهذه الدورة غير مفعّل حالياً. تواصل مع الإدارة."); return
    lic=q("SELECT * FROM course_download_licenses WHERE student_id=? AND course_id=? AND active=1 AND expires_at>?",(st["id"],cid,now()),"one")
    if lic:
        kb=InlineKeyboardMarkup([[InlineKeyboardButton(f"📥 تنزيل الدورة · متبقي {max(0,lic['download_limit']-lic['downloads_used'])}", style="primary",callback_data=f"dldl:{cid}")]])
        await qy.message.reply_text(f"✅ لديك ترخيص فعال حتى {lic['expires_at']}.",reply_markup=kb); return
    if q("SELECT 1 FROM course_download_requests WHERE student_id=? AND course_id=? AND status='pending'",(st["id"],cid),"one"):
        await qy.message.reply_text("⏳ لديك طلب قيد المراجعة لهذه الدورة بالفعل."); return
    methods=q("SELECT * FROM payment_methods WHERE enabled=1 ORDER BY id",fetch="all") if float(policy["price"])>0 else []
    if float(policy["price"])>0 and not methods:
        await qy.message.reply_text("⚠️ لا توجد وسيلة دفع مفعّلة حالياً. يرجى التواصل مع الإدارة."); return
    q("INSERT INTO course_download_requests(student_id,telegram_id,course_id,amount,currency,duration_days,download_limit,created_at) VALUES(?,?,?,?,?,?,?,?)",
      (st["id"],uid,cid,policy["price"],policy["currency"],policy["duration_days"],policy["download_limit"],now()))
    req=q("SELECT id FROM course_download_requests WHERE student_id=? AND course_id=? ORDER BY id DESC LIMIT 1",(st["id"],cid),"one")
    if float(policy["price"])<=0:
        starts=now(); expires=(datetime.now()+timedelta(days=int(policy["duration_days"]))).strftime(TS_FMT)
        with tx() as con:
            con.execute("UPDATE course_download_requests SET status='approved',reviewed_at=?,reviewed_by=0 WHERE id=?",(starts,req["id"]))
            con.execute("INSERT INTO course_download_licenses(student_id,telegram_id,course_id,starts_at,expires_at,download_limit,downloads_used,active,request_id,created_at) VALUES(?,?,?,?,?,?,0,1,?,?) ON CONFLICT(student_id,course_id) DO UPDATE SET starts_at=excluded.starts_at,expires_at=excluded.expires_at,download_limit=excluded.download_limit,downloads_used=0,active=1,request_id=excluded.request_id",(st["id"],uid,cid,starts,expires,policy["download_limit"],req["id"],starts))
        await qy.message.reply_text(f"🎁 تم تفعيل ترخيص التنزيل المجاني حتى {expires}. ارجع إلى صفحة الدورة لبدء التنزيل.")
        return
    lines=[f"📘 الدورة: {course['title']}",f"💳 رسوم الترخيص: {fmt_amt(policy['price'])} {policy['currency']}",f"⏳ المدة: {policy['duration_days']} يوم",f"📥 عدد مرات التنزيل: {policy['download_limit']}","","وسائل الدفع المعتمدة:"]
    # V15.1.0 — عرض بيانات الوسائل بالبنية الفاخرة الجديدة (صاحب الحساب/الرقم/الشبكة)
    kb_copy=[]
    for m in methods:
        lines.append(f"• {method_badge(m)}:")
        lines.extend("  " + x for x in method_transfer_lines(m))
        if m["account_number"] or m["account_holder"]:
            kb_copy.append([InlineKeyboardButton(f"📋 نسخ بيانات {m['method_name'][:18]}", style="primary", callback_data=f"pmcopy:{m['id']}")])
    lines += ["","بعد التحويل أرسل صورة الإيصال أو ملف PDF، أو اكتب رقم العملية/مرجع التحويل هنا لإكمال الطلب."]
    context.user_data["dl_wait_reference"]=req["id"]
    await qy.message.reply_text(elite_card("اتفاقية ترخيص التنزيل","مراجعة مالية قبل فتح التنزيل",[],lines,"أكاديمية لمحة التعليمية • ترخيص التنزيل"), parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb_copy) if kb_copy else None)

async def download_reference_input(update,context):
    rid=context.user_data.pop("dl_wait_reference",None); ref=(update.message.text or "").strip()
    if not rid or len(ref)<3 or len(ref)>180:
        await update.message.reply_text("مرجع التحويل غير صالح. أعد طلب الترخيص."); return
    q("UPDATE course_download_requests SET payment_reference=? WHERE id=? AND status='pending' AND telegram_id=?",(ref,rid,update.effective_user.id))
    await update.message.reply_text("✅ تم استلام مرجع التحويل وإرسال طلبك للإدارة للمراجعة. سيُفعّل الترخيص بعد اعتماد الدفع.")
    await notify_admins(context.bot,f"📥 طلب ترخيص تنزيل جديد #{rid}\nمرجع التحويل: {ref}",InlineKeyboardMarkup([[InlineKeyboardButton("مراجعة الطلب", style="primary",callback_data=f"dladmin:{rid}")]]))

async def download_admin_cb(update,context):
    qy=update.callback_query; await qy.answer()
    if not is_admin(qy.from_user.id): return
    if qy.data=="dladmin":
        rows=q("SELECT r.*,s.full_name,c.title FROM course_download_requests r JOIN students s ON s.id=r.student_id JOIN courses c ON c.id=r.course_id WHERE r.status='pending' ORDER BY r.id DESC LIMIT 30",fetch="all")
        kb=[[InlineKeyboardButton(f"#{r['id']} · {r['full_name'][:14]} · {r['title'][:18]}", style="primary",callback_data=f"dladmin:{r['id']}")] for r in rows]
        await qy.message.reply_text("📥 طلبات تراخيص التنزيل المعلقة:",reply_markup=InlineKeyboardMarkup(kb) if kb else None); return
    rid=int(qy.data.split(":")[1]); r=q("SELECT r.*,s.full_name,c.title FROM course_download_requests r JOIN students s ON s.id=r.student_id JOIN courses c ON c.id=r.course_id WHERE r.id=?",(rid,),"one")
    if not r: return
    kb=InlineKeyboardMarkup([[InlineKeyboardButton("✅ اعتماد وتفعيل الترخيص", style="success",callback_data=f"dlreview:{rid}:ok"),InlineKeyboardButton("❌ رفض", style="danger",callback_data=f"dlreview:{rid}:no")]])
    await qy.message.reply_text(f"طلب #{rid}\nالطالب: {r['full_name']}\nالدورة: {r['title']}\nالمبلغ: {r['amount']} {r['currency']}\nالمرجع: {r['payment_reference'] or 'لم يرسل'}\nالمدة: {r['duration_days']} يوم\nالتنزيلات: {r['download_limit']}",reply_markup=kb)
    proof=q("SELECT payment_proof_file_id,payment_proof_type FROM course_download_requests WHERE id=?",(rid,),"one")
    if proof and proof['payment_proof_file_id']:
        if proof['payment_proof_type']=='photo': await context.bot.send_photo(qy.from_user.id,proof['payment_proof_file_id'],caption=f"إثبات الدفع للطلب #{rid}")
        else: await context.bot.send_document(qy.from_user.id,proof['payment_proof_file_id'],caption=f"إثبات الدفع للطلب #{rid}")

async def download_review_cb(update,context):
    qy=update.callback_query; await qy.answer()
    if not is_admin(qy.from_user.id): return
    _,rid,decision=qy.data.split(":"); rid=int(rid)
    r=q("SELECT * FROM course_download_requests WHERE id=? AND status='pending'",(rid,),"one")
    if not r: await qy.answer("تمت مراجعة الطلب مسبقاً",show_alert=True); return
    if decision=="no":
        q("UPDATE course_download_requests SET status='rejected',reviewed_at=?,reviewed_by=? WHERE id=?",(now(),qy.from_user.id,rid))
        await notify(context.bot,r["telegram_id"],f"❌ رُفض طلب ترخيص التنزيل #{rid}. تواصل مع الإدارة عند الحاجة.")
        await qy.message.reply_text("تم رفض الطلب."); return
    starts=now(); expires=(datetime.now()+timedelta(days=int(r["duration_days"]))).strftime(TS_FMT)
    with tx() as con:
        cur=con.execute("UPDATE course_download_requests SET status='approved',reviewed_at=?,reviewed_by=? WHERE id=? AND status='pending'",(starts,qy.from_user.id,rid))
        approved = cur.rowcount == 1
        if approved:
            con.execute("INSERT INTO course_download_licenses(student_id,telegram_id,course_id,starts_at,expires_at,download_limit,downloads_used,active,request_id,created_at) VALUES(?,?,?,?,?,?,0,1,?,?) ON CONFLICT(student_id,course_id) DO UPDATE SET starts_at=excluded.starts_at,expires_at=excluded.expires_at,download_limit=excluded.download_limit,downloads_used=0,active=1,request_id=excluded.request_id",
          (r["student_id"],r["telegram_id"],r["course_id"],starts,expires,r["download_limit"],rid,starts))
    if not approved:
        await qy.answer("تمت مراجعة الطلب من مسؤول آخر",show_alert=True); return
    await notify(context.bot,r["telegram_id"],f"✅ تم اعتماد ترخيص تنزيل الدورة. صالح حتى {expires}. افتح صفحة الدورة واضغط طلب التنزيل لبدء التنزيل.")
    await qy.message.reply_text("✅ تم اعتماد الدفع وتفعيل الترخيص.")

async def download_deliver_cb(update,context):
    qy=update.callback_query; await qy.answer()
    uid=qy.from_user.id; st=get_student(uid)
    if not st: return
    cid=int(qy.data.split(":")[1]); lic=q("SELECT * FROM course_download_licenses WHERE student_id=? AND course_id=? AND active=1 AND expires_at>?",(st["id"],cid,now()),"one")
    if not lic: await qy.message.reply_text("لا يوجد ترخيص تنزيل ساري."); return
    remaining=int(lic["download_limit"])-int(lic["downloads_used"])
    if remaining<=0: await qy.message.reply_text("استهلكت عدد مرات التنزيل المسموح."); return
    lessons=lessons_ordered(cid)
    if not lessons: await qy.message.reply_text("لا يوجد محتوى قابل للتنزيل في هذه الدورة بعد."); return
    # Atomic consume before delivery prevents concurrent clicks exceeding the license limit.
    with tx() as con:
        cur=con.execute("UPDATE course_download_licenses SET downloads_used=downloads_used+1 WHERE id=? AND downloads_used<download_limit AND active=1 AND expires_at>?",(lic["id"],now()))
        changed=cur.rowcount
    if changed==0: await qy.message.reply_text("تعذر حجز محاولة تنزيل؛ حاول مجدداً."); return
    await qy.message.reply_text("📦 بدأ تجهيز ملفات الدورة المرخصة. الروابط/الملفات محمية خارج مدة الترخيص.")
    sent=0
    for lesson in lessons:
        live=q("SELECT 1 FROM course_download_licenses WHERE id=? AND active=1 AND expires_at>?",(lic["id"],now()),"one")
        if not live: break
        try:
            lesson_text=(lesson["content"] or "").strip()
            if lesson_text:
                payload=io.BytesIO((f"{lesson['title']}\n\n"+lesson_text).encode("utf-8"))
                payload.name=(re.sub(r"[^A-Za-z0-9_-]+","_",lesson["title"][:45]) or f"lesson_{lesson['id']}")+".txt"
                await context.bot.send_document(uid,payload,caption=f"📄 محتوى الدرس: {lesson['title']}\nترخيص صالح حتى {lic['expires_at']}",protect_content=False)
                sent+=1
        except Exception: log.exception("licensed lesson text delivery failed")
        for a in lesson_assets_of(lesson["id"]):
            live=q("SELECT 1 FROM course_download_licenses WHERE id=? AND active=1 AND expires_at>?",(lic["id"],now()),"one")
            if not live: break
            try:
                cap=f"أكاديمية لمحة التعليمية · تنزيل مرخص · {lesson['title']}\nالصلاحية حتى {lic['expires_at']}"
                if a["media_type"]=="video": await context.bot.send_video(uid,a["file_id"],caption=cap,protect_content=False)
                elif a["media_type"] in ("audio","voice"):
                    if a["media_type"]=="voice": await context.bot.send_voice(uid,a["file_id"],caption=cap,protect_content=False)
                    else: await context.bot.send_audio(uid,a["file_id"],caption=cap,protect_content=False)
                elif a["media_type"]=="photo": await context.bot.send_photo(uid,a["file_id"],caption=cap,protect_content=False)
                else: await context.bot.send_document(uid,a["file_id"],caption=cap,protect_content=False)
                sent+=1
            except Exception: log.exception("licensed course asset delivery failed")
    if sent == 0:
        q("UPDATE course_download_licenses SET downloads_used=MAX(downloads_used-1,0) WHERE id=?",(lic["id"],))
        await qy.message.reply_text("⚠️ تعذر إرسال أي ملف؛ أُعيدت محاولة التنزيل إلى رصيدك. أبلغ الإدارة إذا تكرر الخطأ.")
        return
    _vault_log(uid,"licensed_course_download","course",cid,f"license={lic['id']};sent={sent}")
    await qy.message.reply_text(f"✅ انتهى الإرسال. الملفات المرسلة: {sent}. المتبقي بعد هذه العملية: {remaining-1}.")

def _download_policy_view(course_id):
    course = course_by_id(course_id)
    policy = q("SELECT * FROM course_download_policies WHERE course_id=?", (course_id,), "one")
    if not course:
        return None, None, None
    enabled = bool(policy and policy["enabled"])
    price = float(policy["price"]) if policy else 0
    currency = policy["currency"] if policy else "YER"
    days = int(policy["duration_days"]) if policy else 7
    limit = int(policy["download_limit"]) if policy else 1
    status = "🟢 مفعّلة" if enabled else "🔴 متوقفة"
    mode = "مجانية" if price == 0 else "مدفوعة"
    facts = [
        elite_stat("الدورة", course["title"][:45], "📚"),
        elite_stat("حالة الترخيص", status, "◈"),
        elite_stat("نظام الرسوم", mode, "💳"),
        elite_stat("الرسوم", f"{price:g} {currency}", "💰"),
        elite_stat("مدة الصلاحية", f"{days} يوم", "⏳"),
        elite_stat("عدد التنزيلات", f"{limit} مرة لكل طالب", "📥"),
    ]
    body = [
        "تتحكم هذه السياسة في تنزيل هذه الدورة وحدها.",
        "لا تمنح الطالب حق تنزيل أي دورة أخرى.",
        "يُراجع طلب الدفع قبل إصدار الترخيص المدفوع.",
    ]
    card = elite_card("مركز ترخيص تنزيل الدورة", "إعدادات الوصول إلى المحتوى خارج المشاهدة", facts, body,
                      "أكاديمية لمحة التعليمية  •  التحكم بالتنزيلات")
    return course, policy, card


async def _show_download_policy(qy, cid):
    course, policy, card = _download_policy_view(cid)
    if not course:
        await qy.answer("الدورة غير موجودة", show_alert=True)
        return
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✦ تعديل الرسوم والمدة والعدد", style="primary", callback_data=f"dlpolcfg:{cid}")],
        [InlineKeyboardButton("🎁 تفعيل تنزيل مجاني", style="success", callback_data=f"dlpolfree:{cid}"),
         InlineKeyboardButton("⏸ إيقاف الترخيص", style="danger", callback_data=f"dlpoloff:{cid}")],
        [InlineKeyboardButton("🔙 العودة إلى الدورة", style="primary", callback_data=f"acrs:{cid}")],
    ])
    await swap(qy, card, kb)


async def download_policy_cb(update, context):
    qy = update.callback_query
    await qy.answer()
    if not is_admin(qy.from_user.id):
        await qy.answer("هذه الإعدادات متاحة للإدارة فقط", show_alert=True)
        return
    try:
        cid = int(qy.data.split(":")[1])
    except (ValueError, IndexError):
        return
    await _show_download_policy(qy, cid)


async def _show_policy_editor(target, cid, context):
    course = course_by_id(cid)
    if not course:
        if hasattr(target, "answer"):
            await target.answer("الدورة غير موجودة", show_alert=True)
        return
    draft = context.user_data.get("dl_policy_draft") or {"price": 0.0, "currency": "YER", "duration_days": 7, "download_limit": 1}
    context.user_data["dl_policy_draft_course"] = cid
    facts = [
        elite_stat("الدورة", course["title"][:42], "📚"),
        elite_stat("رسوم الترخيص", f"{float(draft.get('price', 0)):g} {draft.get('currency', 'YER')}", "💳"),
        elite_stat("مدة الصلاحية", f"{int(draft.get('duration_days', 7))} يوم", "⏳"),
        elite_stat("حد التنزيل", f"{int(draft.get('download_limit', 1))} مرة لكل طالب", "📥"),
    ]
    card = elite_card("استوديو سياسة التنزيل", "اضبط كل خيار بصورة مستقلة ثم احفظ التغييرات", facts,
        ["✦ هذه السياسة تخص الدورة المحددة فقط.", "✦ لن تُفعّل التغييرات قبل الضغط على حفظ السياسة.", "✦ يمكن تعديل الرسوم والمدة والعدد في أي وقت."],
        "أكاديمية لمحة التعليمية  •  استوديو سياسة التراخيص")
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("💰 تعديل الرسوم", style="primary", callback_data=f"dlpfield:price:{cid}"), InlineKeyboardButton("🌍 العملة", style="primary", callback_data=f"dlpcurrency:{cid}")],
        [InlineKeyboardButton("⏳ مدة الترخيص", style="primary", callback_data=f"dlpfield:days:{cid}"), InlineKeyboardButton("📥 عدد التنزيلات", style="primary", callback_data=f"dlpfield:limit:{cid}")],
        [InlineKeyboardButton("💎 حفظ السياسة", style="success", callback_data=f"dlpsave:{cid}")],
        [InlineKeyboardButton("↩️ إلغاء والعودة", style="danger", callback_data=f"dlpcancel:{cid}")],
    ])
    if hasattr(target, "edit_message_text"):
        await swap(target, card, kb)
    else:
        await elite_reply(target, card, reply_markup=kb)


async def download_policy_config_cb(update, context):
    qy = update.callback_query
    await qy.answer()
    if not is_admin(qy.from_user.id):
        await qy.answer("للإدارة فقط", show_alert=True)
        return
    try:
        cid = int(qy.data.split(":")[1])
    except (ValueError, IndexError):
        return
    course = course_by_id(cid)
    if not course:
        await qy.answer("الدورة غير موجودة", show_alert=True)
        return
    policy = q("SELECT * FROM course_download_policies WHERE course_id=?", (cid,), "one")
    context.user_data["dl_policy_draft_course"] = cid
    context.user_data["dl_policy_draft"] = ({"price": float(policy["price"]), "currency": policy["currency"],
        "duration_days": int(policy["duration_days"]), "download_limit": int(policy["download_limit"])} if policy else
        {"price": 0.0, "currency": "YER", "duration_days": 7, "download_limit": 1})
    await _show_policy_editor(qy, cid, context)


async def download_policy_field_cb(update, context):
    qy = update.callback_query
    await qy.answer()
    if not is_admin(qy.from_user.id):
        await qy.answer("للإدارة فقط", show_alert=True)
        return
    try:
        _, field, cid_s = qy.data.split(":")
        cid = int(cid_s)
        if field not in {"price", "days", "limit"} or not course_by_id(cid):
            raise ValueError
    except Exception:
        await qy.answer("تعذر فتح هذا الخيار", show_alert=True)
        return
    context.user_data["dl_policy_draft_course"] = cid
    context.user_data["dl_policy_edit_field"] = field
    labels = {"price": ("تحديد رسوم الترخيص", "أرسل قيمة الرسوم كرقم فقط. مثال: 1500", "💰"),
              "days": ("تحديد مدة الترخيص", "أرسل عدد الأيام من 1 إلى 3650.", "⏳"),
              "limit": ("تحديد عدد التنزيلات", "أرسل عدد مرات التنزيل من 1 إلى 100.", "📥")}
    title, help_text, icon = labels[field]
    card = elite_card(title, "تعديل مستقل ضمن سياسة الدورة", [elite_stat("الدورة", course_by_id(cid)["title"][:42], "📚")],
        [help_text, "سيتم تحديث مسودة الإعدادات فقط؛ اضغط حفظ السياسة لاعتمادها."], "أكاديمية لمحة التعليمية  •  محرر الحقول")
    await swap(qy, card, InlineKeyboardMarkup([[InlineKeyboardButton("↩️ رجوع دون تغيير", style="primary", callback_data=f"dlpolcfg:{cid}")]]))


async def download_policy_currency_cb(update, context):
    qy = update.callback_query
    await qy.answer()
    if not is_admin(qy.from_user.id):
        await qy.answer("للإدارة فقط", show_alert=True)
        return
    try:
        cid = int(qy.data.split(":")[1])
        if not course_by_id(cid): raise ValueError
    except Exception:
        await qy.answer("الدورة غير موجودة", show_alert=True); return
    context.user_data["dl_policy_draft_course"] = cid
    rows = []
    items = list(CURRENCIES.items())
    for i in range(0, len(items), 2):
        row = [InlineKeyboardButton(f"{code} · {name}", callback_data=f"dlpcurr:{cid}:{code}") for code, name in items[i:i+2]]
        rows.append(row)
    rows.append([InlineKeyboardButton("↩️ رجوع", style="primary", callback_data=f"dlpolcfg:{cid}")])
    card = elite_card("اختيار عملة الترخيص", "اختر العملة التي ستظهر للطالب في اتفاقية الدفع",
        [elite_stat("الدورة", course_by_id(cid)["title"][:42], "📚")],
        ["تُحفظ العملة ضمن مسودة السياسة حتى اعتمادها."], "أكاديمية لمحة التعليمية  •  العملة")
    await swap(qy, card, InlineKeyboardMarkup(rows))


async def download_policy_currency_set_cb(update, context):
    qy = update.callback_query
    await qy.answer()
    if not is_admin(qy.from_user.id):
        await qy.answer("للإدارة فقط", show_alert=True); return
    try:
        _, cid_s, code = qy.data.split(":")
        cid = int(cid_s)
        if code not in CURRENCIES or not course_by_id(cid): raise ValueError
        draft = context.user_data.get("dl_policy_draft") or {"price": 0.0, "currency": "YER", "duration_days": 7, "download_limit": 1}
        draft["currency"] = code
        context.user_data["dl_policy_draft"] = draft
        await _show_policy_editor(qy, cid, context)
    except Exception:
        await qy.answer("تعذر تغيير العملة", show_alert=True)


async def download_policy_save_cb(update, context):
    qy = update.callback_query
    await qy.answer()
    if not is_admin(qy.from_user.id):
        await qy.answer("للإدارة فقط", show_alert=True); return
    try:
        cid = int(qy.data.split(":")[1])
        course = course_by_id(cid)
        draft = context.user_data.get("dl_policy_draft") or {}
        price = float(draft.get("price", 0)); currency = str(draft.get("currency", "YER"))
        days = int(draft.get("duration_days", 7)); limit = int(draft.get("download_limit", 1))
        if not course or not math.isfinite(price) or not 0 <= price <= 100000000 or currency not in CURRENCIES or not 1 <= days <= 3650 or not 1 <= limit <= 100:
            raise ValueError("validation")
        q("INSERT INTO course_download_policies(course_id,enabled,price,currency,duration_days,download_limit,updated_at) VALUES(?,1,?,?,?,?,?) ON CONFLICT(course_id) DO UPDATE SET enabled=1,price=excluded.price,currency=excluded.currency,duration_days=excluded.duration_days,download_limit=excluded.download_limit,updated_at=excluded.updated_at",
          (cid, price, currency, days, limit, now()))
        context.user_data.pop("dl_policy_draft", None)
        context.user_data.pop("dl_policy_draft_course", None)
        context.user_data.pop("dl_policy_edit_field", None)
        await _show_download_policy(qy, cid)
    except Exception as exc:
        log.exception("download policy save failed for admin=%s", qy.from_user.id)
        await qy.answer("تعذر حفظ السياسة. لم تُعتمد التغييرات؛ راجع القيم وحاول مجدداً.", show_alert=True)


async def download_policy_cancel_cb(update, context):
    qy = update.callback_query
    await qy.answer()
    if not is_admin(qy.from_user.id):
        await qy.answer("للإدارة فقط", show_alert=True); return
    try: cid = int(qy.data.split(":")[1])
    except Exception: return
    context.user_data.pop("dl_policy_draft", None)
    context.user_data.pop("dl_policy_draft_course", None)
    context.user_data.pop("dl_policy_edit_field", None)
    await _show_download_policy(qy, cid)


async def download_policy_free_cb(update, context):
    qy = update.callback_query
    await qy.answer()
    if not is_admin(qy.from_user.id):
        await qy.answer("للإدارة فقط", show_alert=True)
        return
    try:
        cid = int(qy.data.split(":")[1])
        if not course_by_id(cid):
            raise ValueError
        q("INSERT INTO course_download_policies(course_id,enabled,price,currency,duration_days,download_limit,updated_at) VALUES(?,1,0,'YER',7,1,?) ON CONFLICT(course_id) DO UPDATE SET enabled=1,price=0,currency='YER',updated_at=excluded.updated_at", (cid, now()))
    except (ValueError, TypeError):
        await qy.answer("تعذر العثور على الدورة", show_alert=True)
        return
    await _show_download_policy(qy, cid)


async def download_policy_off_cb(update, context):
    qy = update.callback_query
    await qy.answer()
    if not is_admin(qy.from_user.id):
        await qy.answer("للإدارة فقط", show_alert=True)
        return
    try:
        cid = int(qy.data.split(":")[1])
        q("UPDATE course_download_policies SET enabled=0,updated_at=? WHERE course_id=?", (now(), cid))
    except (ValueError, IndexError):
        return
    await _show_download_policy(qy, cid)

ROUTES = [
    # (بادئة الأطول أولاً — يُعاد ترتيبها تلقائياً)
    # --- إضافات V5.1 ---
    ("bkr2:", bkr2_cb), ("bkr:", bkr_cb), ("bkv:", bkv_one_cb), ("bkall", bkall_cb), ("bklist", bklist_cb),
    ("ntlog", ntlog_cb), ("auditmore", audit_more_cb),
    ("unban:", unban_cb), ("binfo:", binfo_cb), ("banlist", banned_list_cb),
    ("sreview:", sreview_cb), ("stupay:", stupay_cb),
    ("insagree:", insagree_cb), ("insok:", insok_cb), ("insadd", insadd_cb),
    ("insrate:", insrate_cb), ("insdown:", insdown_cb),
    ("cedit:", cedit_cb), ("cseats:", cseats_cb), ("cregw:", cregw_cb), ("carch:", carch_cb),
    ("acert:", acert_cb), ("exsh:", exsh_cb), ("exsa:", exsa_cb), ("exaq:", exaq_cb),
    ("coupon:", coupon_start_cb), ("coupons", coupons_cb), ("cpnew", coupon_new_cb),
    ("cptog:", coupon_toggle_cb), ("cpdel:", coupon_del_cb), ("cpdel2:", coupon_del2_cb),
    ("refundlist", refunds_cb), ("refstart:", refund_start_cb), ("refok:", refund_ok_cb), ("refno:", refund_no_cb),
    ("certadminhome", certadmin_home_cb), ("certadmin:", certadmin_list_cb),
    ("certdetail:", certdetail_cb), ("certstatus:", certstatus_cb), ("certexport:", certexport_cb),
    ("certmg", certmg_cb), ("certfind", certfind_cb), ("certrev:", certrev_cb),
    ("v12certlist", v12_certificate_requests_cb), ("v12cert:", v12_certificate_review_cb),
    ("v12certautotoggle", v12_certificate_auto_toggle_cb),
    ("v12payout", v12_payout_start_cb), ("v12wdstart", v12_withdraw_start_cb),
    ("chatendyes:", academy_chat_end_cb), ("chatend:", academy_chat_end_confirm_cb),
    ("aiend", ai_end_cb), ("aihome", ai_home_cb), ("chatback:", academy_chat_back_cb), ("rpprov:", refpayout_provider_cb), ("refpayout", refpayout_start_cb), ("adchat:", admin_chat_open_cb),
    ("attlive:", attlive_cb),
    ("insauto:", insauto_cb),
    ("certreissue:", certreissue_cb), ("certsend:", certsend_cb),
    ("tktf:", tktf_cb), ("tktasg:", tktasg_cb), ("tktclose2:", tktclose2_cb), ("tktopen2:", tktopen2_cb),
    ("tkreopen:", tkreopen_cb),
    ("repf:", repf_cb), ("insperf", insperf_cb), ("repcsv", repcsv_cb),
    ("repcsvx:", repcsvx_cb), ("cmpa:", comp_entry_cb), ("noop2", noop_cb),
    ("supadd", supadd_cb), ("supperm:", supperm_cb), ("supdel:", supdel_cb), ("suppreset:", suppreset_cb),
    ("libopen", libopen_cb), ("topsrefresh", topsrefresh_cb), ("cshare:", cshare_cb),
    ("faqnew", faq_new_cb), ("fq:", faq_view_cb), ("fqdel:", faq_del_cb), ("fqdel2:", faq_del2_cb), ("fqtog:", faq_toggle_cb),
    ("cmpnew", comp_new_cb), ("cmpx:", comp_close_cb), ("cmpreveal:", comp_reveal_cb),
    ("cmp:", comp_answer_cb),
    # --- المسارات الأصلية V5 ---
    ("payms:", paym_cb), ("paycs:", payc_cb), ("paym:", paym_cb), ("payc:", payc_cb),
    ("pcancel:", pcancel_cb),
    ("curset:", curset_cb), ("cur:", cur_cb), ("rateset:", rateset_cb), ("rates:", rates_cb),
    ("setkx:", setkx_cb), ("setk", setk_cb),
    ("pmx2:", pmx2_cb), ("pmx:", pmx_cb), ("pmt:", pmt_cb), ("pmd:", pmd_cb),
    ("pmc:", pmc_cb), ("pmf:", pmf_cb), ("pmn:", pmn_cb),
    # --- V15.1.0: نظام وسائل الدفع الملكي ---
    ("pmcat:", pmcat_cb), ("pmpick:", pmpick_cb), ("pmnetadd:", pmnetadd_cb),
    ("pmcopy:", pmcopy_cb), ("pmcopyh:", pmcopyh_cb),
    ("pmh:", pmfield_cb), ("pmnum:", pmfield_cb), ("pmnet:", pmfield_cb),
    ("pm:", pm_cb), ("pmadd", pmadd_cb),
    ("ldel2:", ldel2_cb), ("ldel:", ldel_cb), ("lview:", lview_cb),
    ("exd2:", exd2_cb), ("exd:", exd_cb), ("exatt:", exatt_cb), ("exadm", exadm_cb),
    ("exql:", exql_cb), ("exqview:", exqview_cb), ("exqdel2:", exqdel2_cb),
    ("exqdel:", exqdel_cb), ("exqedit:", exqedit_cb),
    ("exv:", exv_cb), ("exi:", exi_cb), ("exs:", exs_cb), ("exa:", exam_answer_cb),
    ("exrq:", exrq_cb), ("exrr:", exrr_cb), ("expay:", expay_cb),
    ("exrlist", exrlist_cb), ("exrfee", exrfee_cb),
    ("exf:", exam_finish_cb), ("exfc:", exam_finish_confirm_cb), ("excont:", exam_continue_cb), ("exl:", exam_lb_cb), ("exback", exback_cb),
    ("cdel2:", cdel2_cb), ("cdel:", cdel_cb),
    ("tktclose:", tktclose_cb), ("tkta:", tkta_cb), ("tktr:", tktr_cb),
    ("tkreply:", tkreply_cb), ("tkv:", tkv_cb), ("tkclose:", tkclose_cb),
    ("tktcat:", tktcat_cb), ("tktcreate", tktcreate_cb), ("tktcancel", tktcancel_cb), ("tktnew", tktnew_cb),
    ("cappr:", cappr_cb), ("cprice:", cprice_cb), ("ccov:", ccov_cb),
    ("ctier:", ctier_cb), ("cpub:", cpub_cb), ("cnotif:", cnotif_cb),
    ("acrback", acrback_cb), ("acrs:", acrs_cb), ("ales:", ales_cb), ("amod:", amod_cb),
    ("icedit:", icedit_cb), ("medit:", module_edit_cb), ("mnew:", module_new_cb),
    ("mdel2:", module_delete_confirm_cb), ("mdel:", module_delete_cb),
    ("ledittitle:", lesson_edit_cb), ("leditcontent:", lesson_edit_cb),
    # --- استوديو المحتوى: ترتيب + إخفاء + نقل + معاينة (V13.6) ---
    ("lord:", lord_cb), ("lvis:", lvis_cb), ("lmvto:", lmvto_cb), ("lmv:", lmv_cb),
    ("mord:", mord_cb), ("cprev:", cprev_cb),
    ("pappr:", pappr_cb), ("prej:", prej_cb), ("pview:", pview_cb),
    ("planf:", planf_cb), ("planc:", planc_cb), ("planview:", planview_cb),
    ("plannew", plannew_cb), ("subsadmin", subsadmin_cb), ("subpay", subpay_cb), ("subspreview:", subspreview_cb), ("subsplan:", subsplan_cb),
    ("subext:", subext_cb), ("subx:", subx_cb), ("subv:", subv_cb), ("subsu", subsu_cb),
    ("wdstart", wdstart_cb), ("wdlist", wdlist_cb), ("wd:", wd_cb),
    ("certreq:", certificate_request_student_cb), ("certlist", my_certificates_cb), ("certdl:", certdl_cb), ("certm", certm_cb), ("certv", certv_cb),
    ("insap:", insap_cb), ("insrev:", insrev_cb), ("icrs:", icrs_cb), ("crstu:", crstu_cb),
    ("gostart", gostart_cb),
    ("attrep:", attrep_cb), ("attc:", attc_cb),
    ("stusearch", stusearch_cb), ("admstu:refresh", admstu_cb),
    ("studel2:", studel2_cb), ("studel:", studel_cb),
    ("stu:", stu_cb), ("ban:", ban_cb),
    ("lnote:", lesson_note_cb), ("lnedit:", lesson_note_edit_cb), ("lndel:", lesson_note_delete_cb),
    ("acctfav", acctfav_cb), ("acctref", acctref_cb), ("langsw", langsw_cb),
    ("applyins", applyins_cb),
    ("lesdone:", lesson_complete_cb), ("mods:", mods_cb), ("modl:", modl_cb), ("les:", les_cb), ("fav:", fav_cb),
    ("revs:", revs_cb), ("rev:", rev_cb),
    ("liv:", liv_cb), ("enr:", enroll_cb), ("crs:", course_card_cb),
    ("libi:", libi_cb), ("pthv:", pthv_cb), ("cat:", catalog_page_cb),
    ("fqcat:", faq_category_cb), ("fqback", faq_back_cb),
    ("sharec:", sharec_cb),
    # بوابة الإعادة الملكية: مهمة السفير + إعدادات شروط الإعادة (V14.4.0)
    ("exrefopen:", exrefopen_cb), ("exref:", exref_cb),
    ("exrreftoggle", exrreftoggle_cb), ("exrrefnum", exrrefnum_cb), ("exrref", exrref_cb),
    # إدارة المكتبة الرقمية والمسارات — تدفق كامل بالأزرار (V14.4.0)
    ("libadd", libadd_cb), ("libx2:", libx2_cb), ("libx:", libx_cb), ("libback", libback_cb), ("librefresh", librefresh_cb),
    ("pthnew", pthnew_cb), ("pthadd", pthadd_cb), ("pthx:", pthx_cb), ("pthx2:", pthx2_cb),
    ("pthpick:", pthpick_cb), ("pthc:", pthc_cb), ("pthbackadm", pthbackadm_cb),
    ("pthrefresh", pthrefresh_cb), ("pthback", pthback_cb),
    # الواجبات من طرف إلى طرف — كانت معالجاتها مكتوبة بلا تسجيل (أزرار ميتة)
    ("asgl:", asgl_cb), ("asgv:", asgv_cb), ("asub:", asub_cb),
    ("asgg:", asgg_cb), ("asgs:", asgs_cb), ("asgrade:", asgrade_cb),
    ("bkup", bkup_cb), ("errlog", errlog_cb), ("sysinfo", sysinfo_cb), ("vac", vac_cb),
    # --- خزنة النسخ الاحتياطي والاستعادة (V13.6) ---
    ("bksys", bksys_cb), ("bkfull", bkfull_cb), ("bkdb", bkdb_cb), ("bklst", bklist2_cb),
    ("bkdl:", bkdl_cb), ("bkinfo:", bkinfo_cb), ("bkchk:", bkchk_cb),
    ("bkrstjson:", bkrstjson_cb), ("bkrtest:", bkrtest_cb), ("bkrdo:", bkrdo_cb),
    ("bkupl", bkupl_cb), ("bkrst:", bkrst_cb), ("bkuplc", bkupl_cancel_cb),
    ("payset", payset_cb), ("noop", noop_cb), ("subsback", subsback_cb),
    ("vault:", vault_cb), ("dlreq:", download_request_cb),
    ("dldl:", download_deliver_cb), ("dladmin", download_admin_cb), ("dlreview:", download_review_cb),
    ("dlpcurrency:", download_policy_currency_cb), ("dlpcurr:", download_policy_currency_set_cb),
    ("dlpfield:", download_policy_field_cb), ("dlpsave:", download_policy_save_cb),
    ("dlpcancel:", download_policy_cancel_cb), ("dlpolcfg:", download_policy_config_cb),
    ("dlpolfree:", download_policy_free_cb), ("dlpoloff:", download_policy_off_cb), ("dlpolicy:", download_policy_cb),
    # --- V15.1.1: إعدادات التحكم — مفتاح حماية لقطة الشاشة ---
    ("pcs:", pcs_set_cb), ("pcs", pcs_view_cb),
]
ROUTES.sort(key=lambda x: -len(x[0]))

# صلاحيات الزرّات الحساسة للمشرفين (المدير يمر دائماً)
ROUTE_PERM = {
    "vault:": "", "dladmin": "", "dlreview:": "",
    "pappr:": "payments", "prej:": "payments", "refund": "payments", "wd:": "payments", "wdlist": "payments",
    "stu:": "students", "studel:": "students", "studel2:": "students", "ban:": "students", "unban:": "students", "sreview:": "students", "stupay:": "students",
    "banlist": "students", "stusearch": "students", "admstu:": "students", "binfo:": "students",
    "cert": "certs", "acert:": "certs", "v12cert": "certs", "v12certlist": "certs",
    "v12certautotoggle": "certs",
    "exv:": "exams", "exsh:": "exams", "exsa:": "exams", "exaq:": "exams", "exd": "exams", "exatt:": "exams",
    "exql:": "exams", "exqview:": "exams", "exqdel:": "exams", "exqdel2:": "exams", "exqedit:": "exams",
    "exrr:": "exams", "exrlist": "exams", "exrfee": "exams",
    "cedit:": "courses", "cseats:": "courses", "cregw:": "courses", "carch:": "courses", "cdel": "courses",
    "lord:": "courses", "lvis:": "courses", "lmv": "courses", "mord:": "courses", "cprev:": "courses",
    "cprice:": "courses", "ccov:": "courses", "ctier:": "courses", "cpub:": "courses", "cappr:": "courses",
    "cnotif:": "courses",  # V15.0.0: البث الإعلاني للدورة محصّن بمفتاح الدورات أيضاً على مستوى الموجّه
    "cpb": "courses", "acrs:": "courses",
    "tkt": "tickets", "tkta:": "tickets", "tktr:": "tickets",
    # V15.0.0 — أُزيل "tkreply:" من الحارس: كان مسار رد الطالب على تذكرته محجوباً
    # بالخطأ بصلاحية tickets (فلا يستطيع الطالب الرد أصلاً) — الملكية تُفحص داخل المعالج.
    "coupon": "coupons", "cp": "coupons",
    "rep": "reports", "insperf": "reports",
    "faq": "faq", "fq": "faq", "cmpx": "competitions", "cmpreveal": "competitions", "cmpnew": "competitions",
    "insap:": "instructors", "insadd": "instructors", "insrate:": "instructors", "insdown:": "instructors",
    "insagree:": "instructors", "insok:": "instructors",
    "sup": "supervisors", "bk": "system", "vac": "system", "errlog": "system", "sysinfo": "system",
    "bksys": "system", "bkfull": "system", "bkdb": "system", "bklist": "system",
    "bkdl:": "system", "bkinfo:": "system", "bkchk:": "system", "bkrstjson:": "system",
    "bkrtest:": "system", "bkrdo:": "system", "bkupl": "system", "bkrst:": "system",
    "ntlog": "system", "setk": "system", "cur": "payments", "rate": "payments", "pm": "payments",
    "exrreftoggle": "exams", "exrrefnum": "exams", "exrref": "exams",
    "libadd": "library", "libx2:": "library", "libx:": "library", "libback": "library", "librefresh": "",
    "pthnew": "library", "pthadd": "library", "pthx:": "library", "pthx2:": "library",
    "pthpick:": "library", "pthc:": "library", "pthbackadm": "library",
    "pthrefresh": "", "pthback": "",
    # V15.1.1 — إعدادات التحكم: مفتاح حماية لقطة الشاشة (صلاحية النظام — المدير يمر دائماً)
    "pcs": "system", "pcs:": "system",
}


async def cb_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    qry = update.callback_query
    data = qry.data or ""
    if not rate_ok(qry.from_user.id):
        try:
            await qry.answer("تباطؤ قليلاً 🙏 حاول بعد ثوانٍ", show_alert=False)
        except Exception:
            pass
        return
    # V15.0.0 — بوابة الحظر الملكية: المحظور لا يصل إلى أي زر إطلاقاً — كان
    # يمنع نصوصه فقط فاستمر يقرأ الدروس ويفتح الاختبارات وينزل الملفات بأزرار قديمة.
    if is_banned(qry.from_user.id):
        try:
            await qry.answer("⛔ حسابك موقوف — تواصل مع الدعم الفني.", show_alert=True)
        except Exception:
            pass
        return
    # أزرار قديمة من لوحة الطالب لا تظل صالحة بعد تحويل الحساب إلى دور موظف
    # (V14.8.0: المتقدم ليصبح مدرباً يبقى طالباً كاملاً حتى الاعتماد).
    student_only_prefixes = ("certlist", "certdl:", "certreq:", "crs:", "mods:", "modl:",
                             "les:", "lesdone:", "fav:", "revs:", "rev:", "enr:", "sharec:")
    if data.startswith(student_only_prefixes) and role_of(qry.from_user.id) not in ("student", "pending_instructor"):
        await qry.answer("هذا الإجراء متاح لحساب الطالب فقط. افتح لوحة دورك الحالي.", show_alert=True)
        return
    # إلغاء محادثة إنشاء الدورة من أزرارها الداخلية (متاح في كل الخطوات)
    if data == "cccancel":
        await cc_cancel_cb(update, context)
        return
    if data.startswith("ops:"):
        await ops_callback(update, context)
        return
    for prefix, fn in ROUTES:
        if data.startswith(prefix):
            key = ROUTE_PERM.get(prefix, "")
            if key and not is_admin(qry.from_user.id) and not can(qry.from_user.id, key):
                try:
                    await qry.answer("للإدارة فقط", show_alert=True)
                except Exception:
                    pass
                return
            try:
                await fn(update, context)
            except Exception as exc:
                log.exception("خطأ في معالجة الزر %s", data)
                # سياسة الأكاديمية (توجيه المالك): لا كود برمجي في أي رسالة أبداً —
                # السبب التقني في السجل فقط، والتنبيه نظيف فاخر دائماً.
                msg = "⚠️ تعذر تنفيذ العملية الآن\nأعد المحاولة بعد لحظات، وإن تكرر فتواصل مع الدعم الفني."
                try:
                    await qry.answer(msg, show_alert=True)
                except Exception:
                    try:
                        await qry.message.reply_text(msg)
                    except Exception:
                        pass
            return
    try:
        await qry.answer()
    except Exception:
        pass

async def _global_error_handler(update, context):
    """آخر خط دفاع: أي استثناء من أي معالج يُسجَّل ويعرض سببه الحقيقي للمدير فوراً
    بدل الصمت التام — فلا توجد عملية «لا تستجيب» دون سبب معروض.
    أخطاء الشبكة المؤقتة تُسجل فقط دون إزعاج (نفس منطق error_handler السابق)."""
    import telegram.error as _tg_errors
    err0 = context.error if context else None
    if isinstance(err0, (_tg_errors.NetworkError, _tg_errors.TimedOut, _tg_errors.Conflict)):
        log.warning("مشكلة اتصال مؤقتة مع Telegram: %s: %s", type(err0).__name__, str(err0)[:300])
        return
    # V15.0.0 — حظر الإغراق في المسار العام: يُنتظر المدة المطلوبة ولا يُبلع صمتاً
    if isinstance(err0, _tg_errors.RetryAfter):
        try:
            await asyncio.sleep(min(float(getattr(err0, "retry_after", 3) or 3) + 0.5, 35.0))
        except Exception:
            pass
        return
    try:
        log.exception("استثناء غير معالج", exc_info=context.error)
    except Exception:
        pass
    uid = 0
    try:
        if update and update.effective_user:
            uid = update.effective_user.id
    except Exception:
        pass
    if not uid or not is_admin(uid):
        return
    err = context.error if context else None
    # السبب التقني في السجل حصراً — التنبيه نظيف بلا أي كود برمجي (سياسة الأكاديمية)
    detail = f"{type(err).__name__}: {err}"[:300] if err else "غير معروف"
    log.warning("خطأ عالمي للمدير %s: %s", uid, detail)
    msg = "⚠️ تعذر تنفيذ العملية الآن\nأعد المحاولة بعد لحظات، وإن تكرر فتواصل مع الدعم الفني."
    try:
        target = None
        if update:
            target = update.effective_message or (
                update.callback_query.message if update.callback_query else None)
        if target:
            await target.reply_text(msg)
        elif update and update.callback_query:
            await update.callback_query.answer("⚠️ تعذر تنفيذ العملية الآن — أعد المحاولة", show_alert=True)
    except Exception:
        pass


# ------------------------- المهام الدورية -------------------------
async def maintenance_job(context: ContextTypes.DEFAULT_TYPE):
    """تُنفذ كل 6 ساعات: نسخ احتياطي، انتهاء/تذكير الاشتراكات، ترقية المكافآت، انتهاء الإيقاف المؤقت."""
    try:
        bpath = await asyncio.to_thread(backup_db, "auto")
        if not bpath and (BACKUP_LAST_ERROR or "").strip():
            # V14.8.0 — لا فشل نسخة احتياطية صامتاً أبداً: تنبيه فوري للمدير
            # (بمُخفّض يومي حتى لا يتحول إلى إزعاج متكرر في انقطاع طويل).
            try:
                if get_setting("last_backup_fail_alert_day", "") != today():
                    set_setting("last_backup_fail_alert_day", today())
                    await notify_admins(context.bot, elite_card(
                        "⛔ فشل النسخ الاحتياطي الآلي", "آخر نسخة آلية لم تكتمل",
                        [elite_stat("السبب التقني", BACKUP_LAST_ERROR[:180], "🧯"),
                         elite_stat("التاريخ", today(), "🗓")],
                        ["✦ أعد المحاولة من أمر /backup فوراً.",
                         "✦ إن تكرر الفشل فافحص اتصال قاعدة البيانات — حماية بياناتك أولوية."],
                        "أكاديمية لمحة التعليمية • النسخ الاحتياطي", icon="🛡"))
            except Exception:
                log.exception("تعذر تنبيه الإدارة بفشل النسخة الآلية")
        # انتهاء مدة الإيقاف المؤقت (إعادة تفعيل تلقائية مع إشعار وسجل)
        rows = q("""SELECT * FROM students WHERE account_state='suspended' AND ban_until!=''
                 AND ban_until<=?""", (now(),), "all")
        for s in rows:
            q("""UPDATE students SET account_state='active', is_banned=0, ban_until='', ban_reason=''
                WHERE id=?""", (s["id"],))
            alog(ADMIN_ID, "auto_unsuspend", f"student:{s['id']}", s["full_name"])
            await notify(context.bot, s["telegram_id"],
                         "✅ انتهت مدة إيقاف حسابك المؤقت وأُعيد تفعيله تلقائياً. أهلاً بعودتك!")
        # انتهاء الاشتراكات
        rows = q("SELECT * FROM subscriptions WHERE status='active' AND expires_at<=?", (now(),), "all")
        for sub in rows:
            q("UPDATE subscriptions SET status='expired' WHERE id=?", (sub["id"],))
            expire_subscription_enrollments(sub["student_id"])
            st = student_by_id(sub["student_id"])
            if st:
                await notify(context.bot, st["telegram_id"],
                       "ℹ️ انتهت صلاحية اشتراكك وأُوقفت مزاياه.\nللمتابعة جدّد من «👑 العضويات الفاخرة».")
        # تذكير قبل الانتهاء بثلاثة أيام
        limit = (datetime.now() + timedelta(days=3)).strftime(TS_FMT)
        rows = q("""SELECT * FROM subscriptions WHERE status='active' AND reminded=0
                 AND expires_at>? AND expires_at<=?""", (now(), limit), "all")
        for sub in rows:
            st = student_by_id(sub["student_id"])
            if st:
                await notify(context.bot, st["telegram_id"],
                       f"🔔 اشتراكك ينتهي قريباً ({sub['expires_at'][:16]}).\n"
                       "جدّد الآن من «👑 العضويات الفاخرة» لعدم انقطاع مزاياك.")
            q("UPDATE subscriptions SET reminded=1 WHERE id=?", (sub["id"],))
        # ترقية المكافآت بعد مدة التأمين
        try:
            hold = int(float(get_setting("reward_hold_days", "3")))
        except ValueError:
            hold = 3
        cutoff = (datetime.now() - timedelta(days=hold)).strftime(TS_FMT)
        rows = q("""SELECT * FROM wallet_tx WHERE kind='reward' AND status='pending'
                 AND created_at<=?""", (cutoff,), "all")
        for w in rows:
            q("UPDATE wallet_tx SET status='available', updated_at=? WHERE id=?", (now(), w["id"]))
            st = student_by_id(w["student_id"])
            if st:
                await notify(context.bot, st["telegram_id"],
                       f"💰 أصبحت مكافأتك ({fmt_amt(w['amount'])} {w['currency']}) متاحة للسحب من «💎 محفظتي».")
        if rows:
            log.info("رُقّيت %d مكافأة إلى الحالة المتاحة", len(rows))
        # ---------- دورة احتفاظ السجلات: أرشفة إلى ملف ثم تقليم (م33) ----------
        # V15.0.0 — كل الأرشفة والكتابات الثقيلة خارج حلقة الأحداث: كانت تجمد
        # البوت كله كل 6 ساعات بملفات JSONL وحذف جماعي على الحلقة.
        try:
            archived = await asyncio.to_thread(_maintenance_archive)
            if archived:
                log.info("دورة الاحتفاظ: %s", archived)
        except Exception:
            log.exception("فشلت دورة احتفاظ السجلات")
        # ---------- إغلاق المحاولات المهجورة (م19): بلا تسليم متعلق للأبد ----------
        try:
            closed = await asyncio.to_thread(_close_stale_attempts)
            if closed:
                log.info("أُغلقت %d محاولة اختبار مهجورة تلقائياً", closed)
        except Exception:
            log.exception("تعذر إغلاق المحاولات المهجورة")
        # ---------- تقليم النسخ الكاملة المقسمة (م15): كانت تنمو إلى الأبد ----------
        try:
            pruned = await asyncio.to_thread(_prune_full_backup_files)
            if pruned:
                log.info("قُلّمت %d ملف نسخة كاملة/جزء قديم", pruned)
        except Exception:
            log.exception("تعذر تقليم النسخ الكاملة")
        # ---------- صحة الذاكرة: تقليم كاشات المستخدمين الخاملين بدل تصفير عدّاد اليوم ----------
        try:
            now_t = time.time()
            for cache, max_age in ((_STU_CACHE, 600.0), (_ROLE_CACHE, 600.0)):
                for k in list(cache.keys()):
                    try:
                        if now_t - cache[k][-1] > max_age:
                            cache.pop(k, None)
                    except (TypeError, KeyError, IndexError):
                        cache.pop(k, None)
            for k in list(_RATE_NUDGED.keys()):
                if now_t - _RATE_NUDGED[k] > 3600:
                    _RATE_NUDGED.pop(k, None)
            # حد الذكاء الاصطناعي يومي بالتاريخ: تُحذف أمسيات فقط — كان التصفير
            # الكامل كل 6 ساعات يجدد حصة اليوم 4 مرات/يوم.
            _tday = today()
            for k in list(_AI_DAILY.keys()):
                if _AI_DAILY[k][0] != _tday:
                    _AI_DAILY.pop(k, None)
            _RATE.clear()
            log.info("نُظفت كاشات الذاكرة الخاملة (بدون المساس بحصص اليوم)")
        except Exception:
            pass
        # ---------- فحص سلامة آخر نسخة احتياطية شهرياً (م34) ----------
        try:
            if datetime.now().day <= 2 and get_setting("last_backup_verify_day", "") != today():
                files = sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith("lamhah_")) if os.path.isdir(BACKUP_DIR) else []
                if files:
                    latest = os.path.join(BACKUP_DIR, files[-1])
                    ok, msg = await asyncio.to_thread(backup_integrity, latest)
                    set_setting("last_backup_verify_day", today())
                    state = "سليمة وموثقة" if ok else "فشل الفحص — أنشئ نسخة جديدة فوراً"
                    await notify_admins(context.bot,
                        f"فحص النسخ الاحتياطي الشهري\n"
                        f"النسخة: {files[-1]}\nالنتيجة: {state}\nالتفاصيل: {msg}")
                    log.info("فحص النسخ الاحتياطي الشهري: %s (%s)", files[-1], msg)
        except Exception:
            log.exception("فشل فحص النسخ الاحتياطي الشهري")
    except Exception:
        log.exception("فشل في مهمة الصيانة الدورية")


def _maintenance_archive():
    """V15.0.0 — أرشفة + تقليم سجلات أقدم من 180 يوماً — دالة متزامنة تعمل في خيط عامل."""
    keep_days = 180
    cutoff = ts_minus(days=keep_days)
    done = []
    for table, col in (("admin_log", "created_at"), ("v12_audit_events", "created_at"),
                       ("notifications", "created_at")):
        try:
            old_rows = q(f"SELECT * FROM {table} WHERE {col}!='' AND {col}<? ORDER BY id LIMIT 2000",
                         (cutoff,), "all")
            if old_rows:
                os.makedirs(_DATA_ROOT, exist_ok=True)
                arch = os.path.join(_DATA_ROOT, f"archive_{table}_{today()}.jsonl")
                with open(arch, "a", encoding="utf-8") as fh:
                    for row in old_rows:
                        fh.write(json.dumps(dict(row), ensure_ascii=False, default=str) + "\n")
                q(f"DELETE FROM {table} WHERE {col}!='' AND {col}<?", (cutoff,))
                done.append(f"{table}: {len(old_rows)}")
        except Exception:
            log.exception("تعذر أرشفة %s", table)
    return done


def _close_stale_attempts():
    """V15.0.0 — إغلاق محاولات الاختبار المهجورة: مفتوحة أطول من المدة+24 ساعة
    تُسلّم متأخرة (غير ناجحة) بدل بقاءها مفتوحة تحجز البدء إلى الأبد."""
    cutoff = (datetime.now() - timedelta(hours=24)).strftime(TS_FMT)
    rows = q("""SELECT a.id, e.duration_minutes FROM exam_attempts a
             JOIN exams e ON e.id=a.exam_id
             WHERE a.finished_at IS NULL AND a.started_at!='' AND a.started_at<=?""",
             (cutoff,), "all")
    closed = 0
    for r in rows:
        grace_min = max(30, int(r["duration_minutes"] or 0) + 30)
        started = parse_ts(q("SELECT started_at FROM exam_attempts WHERE id=?", (r["id"],), "one")["started_at"])
        if started and (datetime.now() - started).total_seconds() > grace_min * 60 + 24 * 3600:
            q("UPDATE exam_attempts SET finished_at=?, timed_out=1 WHERE id=? AND finished_at IS NULL",
              (now(), r["id"]))
            closed += 1
    return closed


def _prune_full_backup_files():
    """V15.0.0 — تقليم ملفات النسخ الكاملة المقسمة: كانت بلا أي حذف تنمو إلى الأبد
    (LAMHAH_FULL_BACKUP_*.zip وأجزاء .part وملفات الإعادة) — نحفظ الأحدث فقط."""
    if not os.path.isdir(BACKUP_DIR):
        return 0
    groups = {"LAMHAH_FULL_BACKUP_": 3, "LAMHAH_REJOIN_": 3, "LAMHAH_FULL_BACKUP_.part": 0}
    removed = 0
    files = sorted(os.listdir(BACKUP_DIR))
    now_t = time.time()
    for prefix, keep in (("LAMHAH_FULL_BACKUP_", 3), ("LAMHAH_REJOIN_", 3)):
        matched = [f for f in files if f.startswith(prefix)]
        # الأجزاء تُحذف عند اكتمال عمرها فوق 3 أيام (اكتمل استهلاكها أو فات)
        for f in matched:
            fp = os.path.join(BACKUP_DIR, f)
            try:
                if now_t - os.path.getmtime(fp) > 3 * 86400:
                    os.remove(fp)
                    removed += 1
            except OSError:
                pass
    return removed

# ------------------------- معالج الأخطاء -------------------------
async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """معالج أخطاء آمن: يسجل التفاصيل ويمنع تسريب Stack Trace."""
    import telegram.error as telegram_errors

    err = context.error
    if err is None:
        return

    # أخطاء الاتصال المؤقتة: تسجل دون إرسال رسائل متكررة.
    network_types = (
        telegram_errors.NetworkError,
        telegram_errors.TimedOut,
        telegram_errors.Conflict,
    )

    if isinstance(err, network_types):
        log.warning(
            "مشكلة اتصال مؤقتة مع Telegram: %s: %s",
            type(err).__name__,
            str(err)[:500]
        )
        return

    # بقية الأخطاء: التفاصيل في السجل، وتنبيه مختصر للمشرف.
    log.error(
        "استثناء أثناء معالجة تحديث: %s",
        type(err).__name__,
        exc_info=(type(err), err, err.__traceback__)
    )

    try:
        last = context.application.bot_data.get("_last_err_notify", 0)
        if time.time() - last >= 300:
            context.application.bot_data["_last_err_notify"] = time.time()
            await notify_admins(
                context.bot,
                "⚠️ حدث خطأ داخلي في أكاديمية لمحة. "
                "تم تسجيل التفاصيل في سجل التشغيل."
            )
    except telegram_errors.NetworkError as notify_error:
        log.warning(
            "تعذر إرسال تنبيه الخطأ بسبب الاتصال: %s",
            type(notify_error).__name__
        )
    except Exception:
        log.exception("تعذر إرسال تنبيه الخطأ للمشرفين")

# ------------------------- التهيئة والتشغيل -------------------------
async def post_init(app: Application):
    try:
        me = await app.bot.get_me()
        app.bot_data["bot_username"] = me.username
        set_setting("bot_username", me.username)
        log.info("البوت يعمل باسم @%s", me.username)
    except Exception as exc:
        log.warning("تعذر جلب معرف البوت عند الإقلاع: %s", exc)
    # V15.1.1 — إعدادات التحكم: استرجاع حالة حماية لقطة الشاشة المحفوظة قبل أي إرسال
    try:
        guard_load_state(app.bot)
        log.info("إعدادات التحكم — حماية لقطة الشاشة: %s",
                 "مفعّلة 🔒" if screenshot_guard_enabled() else "متوقفة 🔓")
    except Exception as exc:
        log.warning("تعذر استرجاع حالة حماية لقطة الشاشة (يبقى الافتراضي سارياً): %s", exc)
    # V14.8.0 — بطاقة «ما الجديد في الأكاديمية» بعد كل تحديث: تُبث مرة واحدة
    # لكل الإصدار الجديد (بمفتاح whatsnew_last_version) لجميع الأعضاء بعد 8 ثوانٍ.
    try:
        if get_setting("whatsnew_last_version", "") != VERSION:
            app.job_queue.run_once(whatsnew_job, when=8, name="whatsnew")
            log.info("بطاقة «ما الجديد» مجدولة للإصدار %s", VERSION)
    except Exception as exc:
        log.warning("تعذر جدولة بطاقة ما الجديد: %s", exc)
    await notify_admins(app.bot,
        f"👑 أكاديمية لمحة التعليمية — الإصدار V{VERSION} يعمل الآن.\n\n"
        "⚡ بسرعة البرق: معالجة متوازية + قاعدة بيانات أسرع + لوحات أسرع.\n"
        "🛡 حصانة كاملة: لا رموز برمجية في أي شاشة مهما كانت المدخلات — حارس إرسال شامل.\n"
        "🧠 الإجابة الصحيحة مخفية تماماً عند الخطأ — لا تسريب أبداً.\n\n"
        "أكاديمية لمحة التعليمية — الطبعة الملكية")


async def whatsnew_job(context: ContextTypes.DEFAULT_TYPE):
    """بطاقة «✨ ما الجديد في الأكاديمية» — تُبث تلقائياً مرة واحدة بعد كل تحديث
    لجميع أعضاء الأكاديمية بلا استثناء (إعلان رسمي من الإدارة، وليس إشعار دورة،
    فلا يمس قاعدة العزل الذهبية للإشعارات التعليمية إطلاقاً)."""
    try:
        if get_setting("whatsnew_last_version", "") == VERSION:
            return
        card = EliteHTML(
            ELITE_BRAND + "\n"
            "✨ <b>ما الجديد في الأكاديمية؟</b>\n"
            "<i>تحديث ملكي جديد وصل أكاديمية لمحة التعليمية</i>\n"
            + ELITE_RULE + "\n\n"
            + "<blockquote expandable>"
            + "⚡ سرعة أعلى: استجابة فورية للجميع حتى في ذروة النشاط.\n"
            "▶️ زر «أكمل من حيث توقفت» أعلى واجهة الطالب.\n"
            "🔗 زر «شاركها مع صديق» في كل بطاقة دورة برابط إحالتك.\n"
            "❓ الأسئلة الشائعة تفاعلية بأقسام أنيقة.\n"
            "📝 إدارة أسئلة الاختبارات كاملة: عرض وتعديل وحذف بأمان.\n"
            "🏆 لوحة المدرب تعرض أثرك: حضّرت أكثر من X طالباً.\n"
            "🛡 حماية أقوى للنسخ والاستعادة وإنذار فوري عند أي خلل."
            + "</blockquote>\n\n"
            + ELITE_THIN_RULE + "\n"
            + "👑 <b>إدارة أكاديمية لمحة التعليمية</b>")
        # V15.0.0 — العلم أولاً: انهيار أثناء البث لا يعيد البث المزدوج عند الإقلاع التالي
        set_setting("whatsnew_last_version", VERSION)
        sent, failed = await broadcast_all(context.bot, card, audience="all")
        try:
            alog(ADMIN_ID, "whatsnew_broadcast", f"version:{VERSION}", f"sent={sent};failed={failed}")
        except Exception:
            pass
        log.info("بطاقة ما الجديد (V%s): وصلت %d وتعذر %d", VERSION, sent, failed)
        # V15.0.0 — أثر دائم للبث في سجل الإشعارات (كان عابراً في admin_log فقط)
        try:
            q("""INSERT INTO notifications(telegram_id,kind,text,status,error,created_at)
                VALUES(0,'broadcast',?, 'sent', '', ?)""",
              (f"بطاقة ما الجديد V{VERSION}: وصلت {sent} / فشل {failed}", now()))
        except Exception:
            pass
    except Exception:
        log.exception("تعذر بث بطاقة ما الجديد")


def register_handlers(app: Application, persist=False):
    # 1) المحادثات أولاً — تلتقط أزرار الإدخال وحالاتها قبل أي قائمة
    _conv_count = 0
    for conv in build_conversations(persist):
        app.add_handler(conv)
        _conv_count += 1
    # 2) الأوامر (خارج المحادثات تعمل عاديًا، وداخلها عبر fallbacks)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(CommandHandler("ops", ops_command))
    app.add_handler(CommandHandler("verify", cmd_verify))
    app.add_handler(CommandHandler("lang", cmd_lang))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("myid", cmd_myid))
    app.add_handler(CommandHandler("backup", cmd_backup))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    # 3) الوسائط (بعد المحادثات: دروس المكتبة تلتقط ملفاتها قبل هذا)
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.ALL |
                                   filters.VIDEO | filters.AUDIO | filters.VOICE,
                                   media_handler))
    # 4) الأزرار الشفافة
    app.add_handler(CallbackQueryHandler(cb_router))
    # 5) القائمة النصية — الأخيرة دائماً، فلا تعمل أبداً فوق محادثة نشطة
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, menu_handler))
    # مُبلّغ الأخطاء العالمي: لا صمت بعد اليوم — المدير يرى سبب أي خلل فوراً
    app.add_error_handler(_global_error_handler)
    log.info("سُجلت معالجات لمحة: %d محادثة + أوامر + وسائط + أزرار + قائمة", _conv_count)


def _pg_runtime_columns():
    """ترحيل أعمدة التشغيل وفهارس الأداء لوضع PostgreSQL (Idempotent — إضافي فقط ولا يمس البيانات).

    V14.6.0: شفاء جهازي شامل — القواعد المجهزة بنسخ أقدم كان يفقد الأعمدة المضافة
    لاحقاً إلى جداول موجودة (لأن CREATE IF NOT EXISTS لا يعدل جدولاً قائماً)،
    فتفشل الاستعلامات بخطأ قاعدة يظهر للمدير كـ«تعذر تنفيذ العملية».
    الآن: كل عمود يعلنه المخطط الرسمي يُضاف تلقائياً إن نقص، بقيم افتراضية آمنة —
    إضافي حصراً ولا يمس أي صف بيانات."""
    import psycopg
    _PG_INDEXES = [
        "CREATE INDEX IF NOT EXISTS idx_enroll_course_status ON enrollments(course_id,status)",
        "CREATE INDEX IF NOT EXISTS idx_enroll_student_course ON enrollments(student_id,course_id)",
        "CREATE INDEX IF NOT EXISTS idx_certs_tg_course ON certificates(telegram_id,course_id,status)",
        "CREATE INDEX IF NOT EXISTS idx_payreq_tg_status ON payment_requests(telegram_id,status)",
        "CREATE INDEX IF NOT EXISTS idx_payreq_refund ON payment_requests(refund_status)",
        "CREATE INDEX IF NOT EXISTS idx_attempts_student ON exam_attempts(student_id,exam_id)",
        "CREATE INDEX IF NOT EXISTS idx_students_refcode ON students(ref_code)",
        "CREATE INDEX IF NOT EXISTS idx_students_role ON students(role)",
        "CREATE INDEX IF NOT EXISTS idx_wallet_status_kind ON wallet_tx(status,kind)",
        "CREATE INDEX IF NOT EXISTS idx_tickets_tg ON tickets(telegram_id,status)",
        "CREATE INDEX IF NOT EXISTS idx_attendance_session ON attendance(session_id)",
        "CREATE INDEX IF NOT EXISTS idx_modules_course ON course_modules(course_id)",
        "CREATE INDEX IF NOT EXISTS idx_courses_pub ON courses(is_published,approval)",
        "CREATE INDEX IF NOT EXISTS idx_assignments_course ON assignments(course_id)",
        "CREATE INDEX IF NOT EXISTS idx_asub_assignment ON assignment_subs(assignment_id,student_id)",
        "CREATE INDEX IF NOT EXISTS idx_finance_created ON finance_log(created_at)",
        "CREATE INDEX IF NOT EXISTS idx_reviews_course ON reviews(course_id)",
        # V15.0.0 — الفهارس الناقصة المكتشفة في التدقيق الملكي
        "CREATE INDEX IF NOT EXISTS idx_examq_exam ON exam_questions(exam_id,position)",
        "CREATE INDEX IF NOT EXISTS idx_referrals_referrer ON referrals(referrer_id,status)",
        "CREATE INDEX IF NOT EXISTS idx_subs_student ON subscriptions(student_id,status)",
        "CREATE INDEX IF NOT EXISTS idx_notifications_created ON notifications(created_at)",
        "CREATE INDEX IF NOT EXISTS idx_v12audit_created ON v12_audit_events(created_at)",
        "CREATE INDEX IF NOT EXISTS idx_atts_sessions_course ON attendance_sessions(course_id,active)",
        "CREATE INDEX IF NOT EXISTS idx_chat_threads_student ON academy_chat_threads(student_id)",
        "CREATE INDEX IF NOT EXISTS idx_tickets_student ON tickets(student_id,status)",
        "CREATE INDEX IF NOT EXISTS idx_certs_created ON certificates(created_at)",
        # حزام أمان البدء الذري (فهرس جزئي: محاولة مفتوحة وحيدة لكل طالب/اختبار)
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_attempts_open ON exam_attempts(exam_id,student_id) WHERE finished_at IS NULL",
    ]
    with psycopg.connect(os.getenv("DATABASE_URL"), sslmode=_PG_SSLMODE, autocommit=True) as con:
        with con.cursor() as cur:
            cur.execute("ALTER TABLE lessons ADD COLUMN IF NOT EXISTS is_published BIGINT NOT NULL DEFAULT 1")
            # شفاء جهازي شامل: كل عمود في المخطط الرسمي يُضاف إن نقص من أي جدول قديم
            try:
                _pg_heal_columns()
            except Exception as exc:
                log.warning("شفاء الأعمدة الشامل تعذر (%s) — نكمل بالفهارس والفحص الصارم", exc)
            for stmt in _PG_INDEXES:
                try:
                    cur.execute(stmt)
                except Exception as exc:
                    log.warning("تعذر إنشاء فهرس أداء في PostgreSQL: %s (%s)", stmt[:60], exc)


def _validate_persistent_runtime_storage():
    """Fail closed: validate the configured durable SQLite file or PostgreSQL schema."""
    if POSTGRES_MODE:
        # إصلاح ذاتي آمن أولاً: مخطط SQL إضافي Idempotent يشفي القواعد المجهزة
        # بنسخ أقدم (سجل ترحيلات ناقص أو جداول مفقودة) بلا أي فقدان بيانات.
        _pg_ensure_schema()
        # ثم فحص صارم fail closed — إن فشل بعد الإصلاح فالمشكلة حقيقية ونتوقف لحماية البيانات.
        _pg_validate_schema()
        # ترحيل أعمدة التشغيل الإضافية (Idempotent).
        _pg_runtime_columns()
        # ضمان صف حساب الإدارة (بدون لمس أي صف موجود ولا تخزين أسرار).
        _pg_ensure_admin()
        return
    if os.getenv("LAMHAH_REQUIRE_PERSISTENT_DB", "1").strip() != "1":
        os.makedirs(os.path.dirname(DB) or ".", exist_ok=True)
        return
    if not _CONFIGURED_DB:
        raise RuntimeError("LAMHAH_DB غير مضبوط. اربط قاعدة SQLite بمجلد تخزين دائم في إعدادات الاستضافة.")
    if not os.path.isabs(DB):
        raise RuntimeError("LAMHAH_DB يجب أن يكون مساراً مطلقاً داخل وحدة التخزين الدائمة.")
    app_root = os.path.realpath(APP_ROOT)
    db_real = os.path.realpath(DB)
    if db_real == app_root or db_real.startswith(app_root + os.sep):
        raise RuntimeError("مسار قاعدة البيانات داخل مجلد ملفات النشر؛ هذا المسار قد يُستبدل عند كل Deploy. استخدم مسار Volume دائم خارج المشروع.")
    parent = os.path.dirname(DB)
    os.makedirs(parent, exist_ok=True)
    if not os.path.isfile(DB) or os.path.getsize(DB) == 0:
        if os.getenv("LAMHAH_ALLOW_EMPTY_DB", "0").strip() != "1":
            raise RuntimeError("قاعدة البيانات الدائمة غير موجودة أو فارغة. أوقفنا التشغيل منعاً لإنشاء أكاديمية فارغة وفقدان البيانات الظاهرة للطلاب.")
    else:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=20)
        try:
            integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"students", "courses", "enrollments", "certificates", "academy_settings"}
            missing = required - tables
            if integrity != "ok" or missing:
                raise RuntimeError(f"قاعدة البيانات الدائمة غير سليمة: integrity={integrity}; missing={sorted(missing)}")
        finally:
            con.close()


def main():
    _validate_persistent_runtime_storage()
    # البذر الملكي (V14.6.0): محتوى حقيقي للمكتبة والمسارات عند الجدول الفارغ حصراً —
    # إضافي ولا يمس أي محتوى أضافته الإدارة بنفسها.
    try:
        nlib, npaths = lseed.seed_real_content(q, now)
        if nlib or npaths:
            log.info("البذر الملكي: %d مادة مكتبة + %d مسارات", nlib, npaths)
    except Exception as exc:
        log.warning("تعذر البذر الملكي للمحتوى الحقيقي: %s", exc)
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN غير مضبوط. أدخل الرمز في متغير البيئة أولاً:\n"
                           "export BOT_TOKEN=\"رقم التوكن\" ثم python lamhah_academy.py")
    lock_acquired = False
    try:
        # PostgreSQL schema is provisioned once by scripts/pg_provision.py.
        # Never run the SQLite DDL/migrations through the PostgreSQL adapter at runtime.
        if POSTGRES_MODE:
            info = _pg_info()
            log.info("وضع PostgreSQL فعّال: القاعدة=%s، الخادم=%s، الجداول=%s، Pool=%s",
                     info["database"], info["server"], info["tables"], info["pool_size"])
            # منع تشغيل نسختين من البوت على نفس القاعدة.
            lock_acquired = _pg_acquire_lock()
            if not lock_acquired:
                raise RuntimeError("يوجد تشغيل آخر للبوت على نفس قاعدة PostgreSQL. أوقفه أولاً (رفض التشغيل المزدوج).")
        else:
            setup_database()
            from lamhah_v12_migrations import apply_migrations
            apply_migrations(DB)
            backup_db("startup")
        start_web_verify()
        persist = None
        try:
            persist = PicklePersistence(filepath=PERSIST_FILE, update_interval=30)
            log.info("استمرارية الجلسات مفعلة (كتابة كل 30 ثانية بدل كل تحديث): %s", PERSIST_FILE)
        except Exception as exc:
            log.warning("تعذر تفعيل استمرارية الجلسات: %s", exc)
        builder = Application.builder().token(TOKEN).defaults(Defaults(protect_content=True))
        # V14.8.0 — معالجة متوازية: بطء مستخدم واحد (تصدير/PDF/شبكة) لم يعد
        # يجمد الأكاديمية كلها؛ كل مستخدم يعزل عن الآخر (أعلى عائد أداء في النظام).
        builder = builder.concurrent_updates(32)
        if persist:
            builder = builder.persistence(persist)
        builder = builder.post_init(post_init)
        app = builder.build()
        register_handlers(app, persist=bool(persist))
        # مُبلِّغ واحد فقط: _global_error_handler يغطي كل شيء (ز4)
        try:
            app.job_queue.run_repeating(maintenance_job, interval=21600, first=90, name="maintenance")
            log.info("مهمة الصيانة الدورية (كل 6 ساعات) مفعلة")
        except Exception as exc:
            # فشل صريح: النسخ التلقائي وإسكات الاشتراكات وإفراد المكافآت لا تعمل بلا جدولة
            raise RuntimeError(
                "جدولة المهام غير متاحة — ثبّت الحزمة الكاملة: python-telegram-bot[job-queue]. "
                "بدونها لا تعمل النسخ الاحتياطية التلقائية ولا صيانة الاشتراكات. "
                f"السبب: {exc}")
        log.info("LAMHAH ACADEMY %s BUILD IS RUNNING", VERSION)
        # V14.8.0: إسقاط تحديثات قديمة متراكمة أثناء الانقطاع — الأزرار العالقة
        # من جلسة سابقة لا تُعاد معالجتها فجأة بعد العودة.
        app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)
    finally:
        if lock_acquired:
            _pg_release_lock()
        log.info("انتهى تشغيل البوت بأمان")


if __name__ == "__main__":
    main()
