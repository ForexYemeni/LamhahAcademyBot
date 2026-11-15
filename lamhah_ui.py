# -*- coding: utf-8 -*-
"""lamhah_ui — نظام الهوية البصرية الفاخرة لأكاديمية لمحة (Telegram HTML).

مبادئ النظام:
  * Telegram لا يسمح بتلوين خلفيات رسائل النص؛ لذلك نستخدم ما يدعمه فعلاً:
    HTML (عناوين غامقة، blockquote بصندوق أنيق، فواصل، رموز تعبيرية مدروسة).
  * كل نص قادم من المستخدمين أو قاعدة البيانات يمر عبر esc() إلزامياً.
  * لكل نوع بطاقة هوية لونية مميزة عبر رموز الشارات، ولكل مستوى دورة لون خاص.
  * قوالب موحدة قابلة لإعادة الاستخدام في كل أقسام البوت.
"""
from __future__ import annotations

from html import escape as _esc


def esc(value) -> str:
    """تهريب نص للعرض في HTML — إلزامي لأي محتوى من مستخدم/قاعدة بيانات."""
    return _esc(str(value if value is not None else ""), quote=False)


def bar(pct, width=10, fill="▰", empty="▱") -> str:
    """شريط تقدم تعليمي."""
    try:
        pct = max(0, min(100, int(pct or 0)))
    except (TypeError, ValueError):
        pct = 0
    filled = round(width * pct / 100)
    return fill * filled + empty * (width - filled)


# ---------------------------------------------------------------------
# الهوية اللونية: شارة + اسم اللون لكل سياق
# ---------------------------------------------------------------------
LEVEL_BADGE = {
    "beginner": ("🟦", "الأزرق الملكي"),
    "intermediate": ("🟪", "البنفسجي الملكي"),
    "advanced": ("🟨", "الذهبي الفاخر"),
}
LEVEL_LABEL = {"beginner": "مبتدئ", "intermediate": "متوسط", "advanced": "متقدم"}

BADGE = {
    "course": "🟦", "lesson": "🔵", "module": "📘", "achievement": "🟩",
    "exam": "🟪", "instructor": "⚫", "certificate": "🟡", "admin": "🛡",
    "subscription": "🔹", "alert": "🟠", "danger": "🟥", "success": "🟩",
    "wallet": "🟢", "backup": "🟦", "info": "🔹", "gold": "🟨",
}

DIV = "┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈"
DIV_THICK = "━━━━━━━━━━━━━━━━━━━━"
BRAND = "✦ L A M H A H  E L I T E ✦"


def _facts_block(facts):
    """صندوق الحقائق الفاخر (blockquote = إطار بصري أنيق في تيليجرام)."""
    if not facts:
        return ""
    rows = [f for f in facts if f]
    if not rows:
        return ""
    inner = "\n".join(rows)
    return f"<blockquote>{inner}</blockquote>"


def _section(title, lines):
    """قسم بعنوان غامق ومحتوى."""
    clean = [l for l in (lines or []) if l]
    if not clean:
        return ""
    return f"<b>{title}</b>\n" + "\n".join(clean)


def card(accent, title, subtitle="", facts=None, sections=None, footer=""):
    """قالب البطاقة الموحد: شارة لونية + عنوان + صندوق حقائق + أقسام + تذييل."""
    parts = [f"{accent} <b>{esc(title)}</b>"]
    if subtitle:
        parts.append(f"<i>{esc(subtitle)}</i>")
    fb = _facts_block(facts)
    if fb:
        parts.append(fb)
    for stitle, slines in (sections or []):
        sb = _section(stitle, slines)
        if sb:
            parts.append(sb)
    if footer:
        parts.append(f"{DIV_THICK}\n<i>{esc(footer)}</i>")
    return "\n\n".join(p for p in parts if p)


# ---------------------------------------------------------------------
# بطاقات الدورات
# ---------------------------------------------------------------------
def _course_accent(course):
    badge, _ = LEVEL_BADGE.get((course["level"] or "beginner"), ("🟦", ""))
    return badge


def courses_catalog_html(count) -> str:
    """رأس كتالوج الدورات."""
    return card(
        BADGE["course"],
        f"كتالوج البرامج التعليمية",
        f"{count} برنامج متاح — اختر ما يليق بطموحك",
        ["🎓 برامج معتمدة من أكاديمية لمحة",
         "🧭 اضغط أي برنامج لعرض ملفه الكامل"],
        footer="اختر • تعلم • تخرّج بتميز")


def course_card_html(course, ctx, progress_html="") -> str:
    """بطاقة تفاصيل الدورة الكاملة (صفحة الدورة للطالب).

    ctx مفاتيح اختيارية (تُحسب من قاعدة البيانات في المتصل):
      lessons_n, duration, instructor, price, students, seats, reg_state,
      rating, tier, modules_n, instructor_bio
    """
    accent = _course_accent(course)
    badge, color_name = LEVEL_BADGE.get(course["level"] or "beginner", ("🟦", ""))
    facts = [
        f"🎨 الهوية: {badge} <b>{esc(color_name)}</b>",
        f"🧑‍🏫 المدرب: <b>{esc(ctx.get('instructor', '—'))}</b>",
        f"🏷 التصنيف: {esc(LEVEL_LABEL.get(course['level'] or 'beginner', 'مبتدئ'))}",
        f"▤ المحتوى: <b>{esc(ctx.get('modules_n', 0))}</b> وحدة · <b>{esc(ctx.get('lessons_n', 0))}</b> درس",
    ]
    if ctx.get("duration"):
        facts.append(f"◷ المدة: {esc(ctx['duration'])}")
    if ctx.get("price"):
        facts.append(f"◇ الاستثمار: <b>{esc(ctx['price'])}</b>")
    if ctx.get("students"):
        facts.append(f"♧ المتعلمون: {esc(ctx['students'])}")
    if ctx.get("seats"):
        facts.append(f"◈ المقاعد: {esc(ctx['seats'])}")
    if ctx.get("reg_state"):
        facts.append(f"◷ التسجيل: {esc(ctx['reg_state'])}")
    if ctx.get("rating"):
        facts.append(f"⭐ التقييم: <b>{esc(ctx['rating'])}</b>")
    if ctx.get("tier"):
        facts.append(f"✧ العضوية: {esc(ctx['tier'])}")

    sections = []
    desc = (course["description"] or "").strip()
    if desc:
        sections.append(("✦ نبذة البرنامج", [esc(desc[:600])]))
    goals = [f"✓ {esc(g.strip())}" for g in (course["goals"] or "").splitlines() if g.strip()]
    if goals:
        sections.append(("🎯 ماذا ستتعلم؟", goals[:6]))
    if ctx.get("instructor_bio"):
        sections.append(("🧑‍🏫 عن المدرب", [esc(ctx["instructor_bio"][:250])]))
    if progress_html:
        sections.append(("📊 رحلتك في البرنامج", [progress_html]))

    status = "🟢 منشورة" if int(course["is_published"] or 0) else "🟡 مسودة"
    return card(accent, course["title"], f"برنامج تعليمي احترافي · {status}",
                facts, sections, "تعلم بتميز • اصنع مستقبلك مع لمحة")


def course_progress_html(done, total, pct) -> str:
    """سطر التقدم التعليمي داخل بطاقة الدورة."""
    return f"{bar(pct)} <b>{pct}%</b> — أكملت <b>{done}</b> من <b>{total}</b> درساً"


# ---------------------------------------------------------------------
# مركز التعلم: الوحدات والدروس
# ---------------------------------------------------------------------
def learning_center_html(course, ctx) -> str:
    """صفحة مركز التعلم (الوحدات + الإنجاز الفعلي)."""
    return card(
        BADGE["module"],
        "مركز التعلم",
        course["title"],
        [f"📊 إنجازك: {bar(ctx.get('pct', 0))} <b>{ctx.get('pct', 0)}%</b>",
         f"✓ الدروس المكتملة: <b>{ctx.get('done', 0)}</b> من <b>{ctx.get('total', 0)}</b>",
         f"▤ الوحدات التعليمية: <b>{ctx.get('modules_n', 0)}</b>"],
        [("🧭 كيف تتعلم هنا؟",
          ["• اختر الوحدة لعرض دروسها بالترتيب.",
           "• علامة ✓ تعني درساً أكملته فعلياً.",
           "• «استئناف التعلم» يأخذك لأول درس لم تكمله."])],
        "LAMHAH ELITE • رحلتك التعليمية")


def module_lessons_html(course, module_title, lessons, ctx) -> str:
    """قائمة دروس وحدة مع حالة الإنجاز لكل درس (من البيانات الفعلية)."""
    lines = []
    for i, item in enumerate(lessons, 1):
        mark = "✅" if item["id"] in (ctx.get("viewed") or set()) else "▫️"
        title = esc(item["title"])
        extra = []
        if item.get("duration_min"):
            extra.append(f"{esc(item['duration_min'])} د")
        tlabel = {"video": "🎥", "audio": "🎧", "voice": "🎙", "photo": "🖼",
                  "pdf": "📄", "document": "📎", "text": "📖"}.get(item.get("media_type") or "text", "📖")
        suffix = f" · {' · '.join(extra)}" if extra else ""
        lines.append(f"{mark} <b>{i}.</b> {tlabel} {title}{suffix}")
    done_n = ctx.get("done", 0)
    total = ctx.get("total", len(lessons))
    pct = int(done_n * 100 / total) if total else 0
    return card(
        BADGE["lesson"],
        "محتوى الوحدة",
        f"{module_title} — {course['title']}",
        [f"📊 إنجاز الوحدة: {bar(pct)} <b>{pct}%</b> ({done_n}/{total})"],
        [("📚 الدروس بالترتيب", lines)] if lines else [],
        "اضغط أي درس لفتح قاعة التعلم")


def lesson_player_html(lesson, ctx) -> str:
    """بطاقة قاعة التعلم (مشغل الدرس)."""
    facts = [
        f"▣ البرنامج: <b>{esc(ctx.get('course_title', '—'))}</b>",
        f"▤ الوحدة: <b>{esc(ctx.get('module_title', 'محتوى عام'))}</b>",
        f"◷ التسلسل: <b>{esc(ctx.get('sequence', '—'))}</b>",
    ]
    if ctx.get("duration"):
        facts.append(f"⏱ مدة الدرس: {esc(ctx['duration'])}")
    if ctx.get("assets_label"):
        facts.append(f"◈ المرفقات: {esc(ctx['assets_label'])}")
    if ctx.get("pct") is not None:
        facts.append(f"📊 تقدمك في الدورة: {bar(ctx['pct'])} <b>{ctx['pct']}%</b>")
    sections = []
    desc = (ctx.get("description") or "").strip()
    if desc:
        sections.append(("✦ عن هذا الدرس", [esc(desc[:400])]))
    body = (lesson.get("content") if isinstance(lesson, dict) else None) or ""
    return card(BADGE["lesson"], "قاعة التعلم", lesson["title"], facts, sections,
                "اقرأ • شاهد • أكمل • انتقل للتالي")


# ---------------------------------------------------------------------
# بطاقات أخرى (إختبارات/شهادات/محفظة/اشتراكات/إدارة/تنبيهات)
# ---------------------------------------------------------------------
def exam_card_html(title, facts, sections=None, footer=""):
    return card(BADGE["exam"], "قاعة الاختبارات", title, facts, sections,
                footer or "LAMHAH ELITE • ASSESSMENT")


def certificate_card_html(title, facts, sections=None):
    return card(BADGE["certificate"], "أوسمة التميز", title, facts, sections,
                "شهادة معتمدة من أكاديمية لمحة")


def wallet_card_html(title, facts, sections=None):
    return card(BADGE["wallet"], "محفظة القيمة", title, facts, sections,
                "أرباحك تحت سيطرتك الكاملة")


def subscription_card_html(title, facts, sections=None):
    return card(BADGE["subscription"], "عضويات الالتقاء الفاخرة", title, facts, sections,
                "مزايا حصرية للأعضاء")


def achievement_card_html(title, facts, sections=None):
    return card(BADGE["achievement"], "لوحة الإنجاز", title, facts, sections,
                "كل درس تكمله يقربك من هدفك")


def admin_card_html(title, subtitle="", facts=None, sections=None):
    return card(BADGE["admin"], title, subtitle, facts, sections,
                "LAMHAH ELITE • مركز القيادة")


def alert_card_html(kind, title, facts=None, sections=None, footer=""):
    accent = {"warn": BADGE["alert"], "danger": BADGE["danger"], "ok": BADGE["success"],
              "info": BADGE["info"]}.get(kind, BADGE["info"])
    return card(accent, title, "", facts, sections, footer)


# ---------------------------------------------------------------------
# بطاقات النسخ الاحتياطي والاستعادة
# ---------------------------------------------------------------------
def backup_panel_html(stats) -> str:
    return card(
        BADGE["backup"],
        "النسخ الاحتياطي والاستعادة",
        "خزنة بيانات الأكاديمية السيادية",
        [f"🗃 نسخ جاهزة الآن: <b>{stats.get('count', 0)}</b>",
         f"📦 آخر نسخة: {esc(stats.get('latest', '—'))}",
         f"🗄 قاعدة البيانات: {esc(stats.get('db', 'PostgreSQL (Supabase)'))}"],
        [("🧭 دليل الأمان",
          ["• النسخة الكاملة = المشروع + القاعدة + الوسائط + التهيئة.",
           "• لا أسرار داخل النسخة (BOT_TOKEN/كلمات المرور مستثناة).",
           "• الاستعادة تنشئ نسخة أمان أولاً ولا تحذف شيئاً قبل التأكيد المزدوج."])],
        "احتفظ دائماً بنسخة خارج الاستضافة")


def backup_report_html(report) -> str:
    """تقرير ما بعد إنشاء النسخة."""
    ok = "🟩 سليم" if report.get("verified") else "🟥 فشل التحقق"
    facts = [
        f"📦 الملف: <code>{esc(report.get('name', ''))}</code>",
        f"⚖ الحجم: <b>{esc(report.get('size', '—'))}</b>",
        f"🕰 الإنشاء: {esc(report.get('created', '—'))}",
        f"🗄 قاعدة البيانات: {esc(report.get('db_status', '—'))}",
        f"🗂 ملفات المشروع: <b>{report.get('files', 0)}</b> ملفاً",
        f"🖼 الوسائط: {esc(report.get('media', '—'))}",
        f"🔐 التحقق: {ok} (ZIP + SHA256)",
    ]
    return card(BADGE["backup"], "تقرير النسخة الاحتياطية",
                "اكتملت العملية — النتيجة أدناه", facts,
                [("📌 ملاحظات", report.get("notes") or ["لا ملاحظات"])],
                "النسخة محفوظة على القرص وأُرسلت إليك إن أمكن")


def restore_report_html(report) -> str:
    facts = [
        f"🔎 الفحص: {esc(report.get('verify', '—'))}",
        f"🧪 استعادة تجريبية: {esc(report.get('dryrun', '—'))}",
        f"🛟 نسخة الأمان: <code>{esc(report.get('safety', '—'))}</code>",
        f"🗄 قاعدة البيانات: {esc(report.get('db', '—'))}",
        f"🗂 ملفات المشروع: {esc(report.get('files', '—'))}",
        f"✅ التحقق بعد الاستعادة: {esc(report.get('post', '—'))}",
    ]
    return card(BADGE["backup"], "تقرير الاستعادة", report.get("title", ""),
                facts, [("📌 ملاحظات", report.get("notes") or ["—"])],
                report.get("footer", "أعد تشغيل البوت لتفعيل أي ملفات محدثة"))


# =====================================================================
# لوحة القائمة الرئيسية الملونة — بلاطات كبيرة ملونة لكل قسم (PIL)
# تيليجرام لا يسمح لأي بوت بتلوين خلفيات الأزرار؛ لذلك نرسم لوحة قائمة
# كاملة الألوان كصورة فاخرة تظهر فوق أزرار التنقل الفعلية.
# =====================================================================
import os as _os

_DASH_FONT = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "fonts", "Amiri-Regular.ttf")

# أقسام كل دور بألوانها الخاصة — نفس مسميات أزرار القوائم الفعلية
MENU_SECTIONS = {
    "admin": [
        ("#2563EB", "إدارة المستخدمين"), ("#7C3AED", "الأكاديمية والدورات"),
        ("#059669", "المالية والمدفوعات"), ("#EA580C", "التواصل والدعم"),
        ("#D97706", "محادثات الأعضاء"), ("#CA8A04", "الشهادات والتقارير"),
        ("#DC2626", "النظام والأمان"), ("#991B1B", "الخزنة السيادية"),
        ("#0D9488", "تراخيص التنزيل"), ("#4F46E5", "الاختبارات"),
        ("#BE123C", "تشغيل الأكاديمية"),
    ],
    "instructor": [
        ("#7C3AED", "دوراتي"), ("#4F46E5", "اختباراتي"),
        ("#2563EB", "الفصول المباشرة"), ("#0D9488", "طلابي"),
        ("#059669", "مستحقاتي"), ("#CA8A04", "بيانات السحب"),
        ("#DB2777", "تقييماتي"),
    ],
    "student": [
        ("#7C3AED", "الدورات"), ("#2563EB", "دوراتي"),
        ("#4F46E5", "الاختبارات"), ("#CA8A04", "شهاداتي"),
        ("#059669", "المحفظة"), ("#0D9488", "الدعوات والإحالات"),
        ("#DB2777", "الاشتراكات"), ("#0891B2", "الحضور"),
        ("#475569", "الأسئلة الشائعة"), ("#C2410C", "المسابقات"),
        ("#65A30D", "المتصدرون"), ("#334155", "حسابي"),
        ("#EA580C", "الدعم الفني"), ("#D97706", "المحادثات"),
        ("#B45309", "مساعد لمحة الذكي"),
    ],
    "supervisor": [
        ("#4F46E5", "الأقسام المصرح بها"), ("#EA580C", "التواصل مع الإدارة"),
    ],
}


def _pil_ar(value: str) -> str:
    """تهيئة نص عربي للرسم في PIL (تشكيل + اتجاه من اليمين لليسار).
    تُستخدم فقط عندما لا يدعم Pillow محرك raqm؛ مع raqm يُرسم النص الخام مباشرة."""
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(str(value)))
    except Exception:
        return str(value)


def _has_raqm() -> bool:
    try:
        from PIL import features
        return bool(features.check("raqm"))
    except Exception:
        return False


_RAQM = None  # يُحسم مرة واحدة


def _ar_text(draw, xy, text, font, fill, anchor="mm"):
    """رسم نص عربي بشكل صحيح: مع raqm يُرسم الخام باتجاه rtl (تشكيل تلقائي)،
    وبدونه يُشكَّل يدوياً ثم يُرسم. يمنع التشويه المزدوج في كلا الحالين."""
    global _RAQM
    if _RAQM is None:
        _RAQM = _has_raqm()
    if _RAQM:
        draw.text(xy, str(text), font=font, fill=fill, anchor=anchor, direction="rtl")
    else:
        draw.text(xy, _pil_ar(text), font=font, fill=fill, anchor=anchor)


def _ar_width(draw, text, font) -> float:
    global _RAQM
    if _RAQM is None:
        _RAQM = _has_raqm()
    if _RAQM:
        return draw.textlength(str(text), font=font, direction="rtl")
    return draw.textlength(_pil_ar(text), font=font)


def render_menu_dashboard(role: str, force: bool = False):
    """رسم لوحة القائمة الرئيسية الملونة كصورة PNG وإرجاع مسارها (أو None عند أي فشل).
    تُخزن في data/menus ويُعاد استخدامها — إن فشل الرسم تعود الواجهة للشعار الرسمي."""
    sections = MENU_SECTIONS.get(role)
    if not sections:
        return None
    try:
        from PIL import Image, ImageDraw, ImageFont
        W, PAD, GAP, TILE_H, HEAD, FOOT = 1080, 44, 26, 168, 168, 84
        cols = 2
        rows = (len(sections) + cols - 1) // cols
        H = HEAD + rows * TILE_H + (rows - 1) * GAP + FOOT
        img = Image.new("RGB", (W, H), "#0B1220")
        draw = ImageDraw.Draw(img)
        # تدرج خلفية عمودي هادئ (كحلي داكن → أزرق ليلي)
        top, bot = (11, 18, 32), (22, 35, 61)
        for y in range(H):
            t = y / max(H - 1, 1)
            draw.line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)))
        font_big = ImageFont.truetype(_DASH_FONT, 74)
        font_mid = ImageFont.truetype(_DASH_FONT, 40)
        # الترويسة
        _ar_text(draw, (W // 2, 58), "أكاديمية لمحة", font_big, "#E5B567")
        draw.text((W // 2, 126), "L A M H A H   A C A D E M Y", font=font_mid, fill="#93A4C3", anchor="mm")
        draw.line([(PAD, 152), (W - PAD, 152)], fill="#E5B567", width=2)
        tile_w = (W - PAD * 2 - GAP * (cols - 1)) // cols
        f_badge = ImageFont.truetype(_DASH_FONT, 52)
        for i, (color, label) in enumerate(sections):
            r, c = divmod(i, cols)
            x0 = PAD + c * (tile_w + GAP)
            if len(sections) % cols == 1 and r == rows - 1:
                x0 = PAD + (tile_w + GAP) // 2  # آخر بلاطة مفردة في المنتصف
            y0 = HEAD + r * (TILE_H + GAP)
            x1, y1 = x0 + tile_w, y0 + TILE_H
            draw.rounded_rectangle((x0, y0, x1, y1), radius=26, fill=color)
            draw.rounded_rectangle((x0, y0, x1, y1), radius=26, outline="#FFFFFF", width=2)
            # شارة دائرية بيضاء بالحرف الأول على يمين البلاطة (RTL)
            bx, br = x1 - 64, 42
            cy = y0 + TILE_H // 2
            draw.ellipse((bx - br, cy - br, bx + br, cy + br), fill="#FFFFFF")
            _ar_text(draw, (bx, cy + 2), label[0], f_badge, color)
            # نص القسم: يتصغر تلقائياً حتى يدخل المساحة المتاحة
            max_w = tile_w - (br * 2 + 42) - 34
            size = 46
            while size > 26:
                f_label = ImageFont.truetype(_DASH_FONT, size)
                if _ar_width(draw, label, f_label) <= max_w:
                    break
                size -= 2
            _ar_text(draw, (x1 - br * 2 - 44, cy), label, f_label, "#FFFFFF", anchor="rm")
        draw.line([(PAD, H - 62), (W - PAD, H - 62)], fill="#2A3A5C", width=2)
        _ar_text(draw, (W // 2, H - 40), "اختر القسم من الأزرار أسفل هذه اللوحة",
                 font_mid, "#93A4C3")
        out_dir = _os.path.join(_os.getenv("LAMHAH_DATA_DIR")
                                or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "data"),
                                "menus")
        _os.makedirs(out_dir, exist_ok=True)
        path = _os.path.join(out_dir, f"dashboard_{role}.png")
        if force or not _os.path.isfile(path):
            img.save(path, "PNG")
        return path
    except Exception:
        return None
