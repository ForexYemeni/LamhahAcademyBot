# -*- coding: utf-8 -*-
"""اختبار شامل端-to-end لتدفق إضافة المكتبة والمسارات قبل/بعد التصفير — V14.6.1.

يقود دوال المعالجة الحقيقية (menu_handler و cb_router و ps_lib_add و ps_path_new
و media_handler و _run_reset_tx و seed_real_content) على PostgreSQL محلي حقيقي
بكائنات تيليجرام وهمية — بلا شبكة وبلا توكن.
"""
import os, sys, asyncio, traceback

# ── خادم PostgreSQL محلي داخل نفس العملية ──
import pgserver, shutil
DATA_DIR = "/tmp/lamhah_e2e_pgdata"
shutil.rmtree(DATA_DIR, ignore_errors=True)  # قاعدة نظيفة تماماً كل تشغيل
_srv = pgserver.get_server(DATA_DIR)
PG_URI = _srv.get_uri()

os.environ["DATABASE_URL"] = PG_URI
os.environ["LAMHAH_PG_SSLMODE"] = "disable"
os.environ["ADMIN_ID"] = "6195038575"
os.environ["LAMHAH_SKIP_DOTENV"] = "1"
os.environ["BOT_TOKEN"] = "TEST:TOKEN"  # لا اتصال فعلي — لا يُستدعى run_polling

sys.path.insert(0, "/home/z/my-project/work/lamha")

import lamhah_academy as A
import lamhah_seed as lseed

ADMIN_ID = A.ADMIN_ID

# ───────────────────────── كائنات وهمية ─────────────────────────
class FakeBot:
    async def send_chat_action(self, *a, **k): return True
    async def delete_message(self, *a, **k): return True
    async def send_message(self, *a, **k): return None

class FakeChat:
    id = ADMIN_ID

class FakeDoc:
    def __init__(self, fid): self.file_id = fid

class FakeMsg:
    def __init__(self, text=None, document=None):
        self.text = text
        self.document = document
        self.chat = FakeChat()
        self.chat_id = FakeChat().id
        self.message_id = 100
        self.replies = []
        self.markups = []
    async def reply_text(self, txt, reply_markup=None, parse_mode=None, **k):
        self.replies.append(str(txt))
        self.markups.append(reply_markup)
        return self

class FakeUser:
    def __init__(self, uid=ADMIN_ID):
        self.id = uid
        self.full_name = "الإدارة"
        self.first_name = "الإدارة"

class FakeQry:
    def __init__(self, data, msg=None):
        self.data = data
        self.from_user = FakeUser()
        self.message = msg or FakeMsg()
        self.answers = []
    async def answer(self, text=None, show_alert=False, **k):
        self.answers.append(str(text or ""))

class FakeUpdate:
    def __init__(self, msg=None, qry=None, uid=ADMIN_ID):
        self.message = msg
        self.callback_query = qry
        self.effective_user = FakeUser(uid)
        self.effective_message = msg or (qry.message if qry else None)
        self.effective_chat = FakeChat()
    def get_bot(self):
        return FakeBot()

class FakeCtx:
    def __init__(self):
        self.user_data = {}
        self.bot_data = {}
        self.bot = FakeBot()

PASS, FAIL = [], []

def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + (("  | " + extra) if extra and not cond else ""))

def last_reply(msg):
    return msg.replies[-1] if msg.replies else ""

# ───────────────────────── التهيئة ─────────────────────────
print("== التهيئة ==")
A._pg_ensure_schema()
A._pg_validate_schema()
A._pg_ensure_admin()
nlib, npaths = lseed.seed_real_content(A.q, A.now)
check("البذر الأول: 6 مواد و3 مسارات", (nlib, npaths) == (6, 3), f"got {nlib},{npaths}")

# ───────────────────────── تدفق المكتبة بالنص ─────────────────────────
print("== تدفق إضافة مادة مكتبة عبر النص (حتى المرحلة 3) ==")
async def lib_flow():
    ctx = FakeCtx()
    # 1) فتح قسم إدارة المكتبة من لوحة الإدارة
    u1 = FakeUpdate(msg=FakeMsg(text="📖 المكتبة الرقمية"))
    await A.menu_handler(u1, ctx)
    check("قسم المكتبة يفتح للإدارة", "إدارة المكتبة الرقمية" in last_reply(u1.message))
    # 2) زر إضافة مادة
    q1 = FakeQry("libadd")
    await A.cb_router(FakeUpdate(qry=q1), ctx)
    check("زر إضافة مادة يستجيب بمرحلة 1", "إضافة مادة للمكتبة" in last_reply(q1.message))
    check("الحالة سُجلت stage=1", ctx.user_data.get("ps:lib_add", {}).get("stage") == 1)
    # 3) العنوان
    u2 = FakeUpdate(msg=FakeMsg(text="دليل الاختبار الشامل للمكتبة"))
    await A.menu_handler(u2, ctx)
    check("المرحلة 2 تطلب الوصف", "اكتب وصفاً" in last_reply(u2.message))
    # 4) الوصف
    u3 = FakeUpdate(msg=FakeMsg(text="-"))
    await A.menu_handler(u3, ctx)
    check("المرحلة 3 تطلب الملف أو المحتوى", "أرفق الآن الملف" in last_reply(u3.message))
    # 5) المحتوى النصي (كتاب مصغر) — كانت تُبتلع صمتاً قبل الإصلاح
    content = "هذا محتوى تجريبي طويل بما يكفي ليصبح كتاباً مصغراً حقيقياً داخل الأكاديمية " * 2
    u4 = FakeUpdate(msg=FakeMsg(text=content))
    await A.menu_handler(u4, ctx)
    check("المحتوى النصي أُدرج كتاباً مصغراً", "أُضيفت المادة ككتاب مصغر" in last_reply(u4.message))
    check("الحالة أُغلقت بعد الإدراج", "ps:lib_add" not in ctx.user_data)
    row = A.q("SELECT * FROM library_items WHERE title=?", ("دليل الاختبار الشامل للمكتبة",), "one")
    check("الصف موجود في القاعدة بcontent حقيقي", row is not None and len(row["content"]) > 100 and row["file_type"] == "text")
    # 6) الإدارة ترى المادة في قسم المكتبة (العناوين تظهر أزراراً شفافة)
    u5 = FakeUpdate(msg=FakeMsg(text="📖 المكتبة الرقمية"))
    await A.menu_handler(u5, ctx)
    kb_labels = []
    for mk in u5.message.markups:
        if mk is None:
            continue
        for row in getattr(mk, "inline_keyboard", []):
            for btn in row:
                kb_labels.append(str(getattr(btn, "text", "")))
    all_out = "\n".join(u5.message.replies) + "\n" + "\n".join(kb_labels)
    check("المادة الجديدة تظهر في إدارة المكتبة", "دليل الاختبار الشامل" in all_out)
    return ctx
asyncio.run(lib_flow())

# ───────────────────────── تدفق المكتبة بالملف ─────────────────────────
print("== تدفق إضافة مادة مكتبة عبر ملف (المرحلة 3 بالوسائط) ==")
async def lib_file_flow():
    ctx = FakeCtx()
    q1 = FakeQry("libadd")
    await A.cb_router(FakeUpdate(qry=q1), ctx)
    u2 = FakeUpdate(msg=FakeMsg(text="مادة ملف تجريبية PDF"))
    await A.menu_handler(u2, ctx)
    u3 = FakeUpdate(msg=FakeMsg(text="وصف الملف التجريبي"))
    await A.menu_handler(u3, ctx)
    m1 = FakeUpdate(msg=FakeMsg(document=FakeDoc("FILEID123")))
    await A.media_handler(m1, ctx)
    check("الملف أُدرج مادة تحميل", "أُضيفت المادة للمكتبة" in last_reply(m1.message))
    row = A.q("SELECT * FROM library_items WHERE title=?", ("مادة ملف تجريبية PDF",), "one")
    check("صف الملف صحيح (file_id/file_type)", row is not None and row["file_id"] == "FILEID123" and row["file_type"] == "document")
asyncio.run(lib_file_flow())

# ───────────────────────── تدفق المسارات ─────────────────────────
print("== تدفق إنشاء مسار تعليمي ==")
async def path_flow():
    ctx = FakeCtx()
    u1 = FakeUpdate(msg=FakeMsg(text="🛤 المسارات التعليمية"))
    await A.menu_handler(u1, ctx)
    check("قسم إدارة المسارات يفتح", "إدارة المسارات التعليمية" in last_reply(u1.message))
    q1 = FakeQry("pthnew")
    await A.cb_router(FakeUpdate(qry=q1), ctx)
    check("زر إنشاء مسار يستجيب", "مسار جديد" in last_reply(q1.message))
    u2 = FakeUpdate(msg=FakeMsg(text="مسار الاختبار الآلي"))
    await A.menu_handler(u2, ctx)
    check("المرحلة 2 تطلب وصف المسار", "اكتب وصف المسار" in last_reply(u2.message))
    u3 = FakeUpdate(msg=FakeMsg(text="هدف المسار: إتقان الاختبار الآلي خطوة بخطوة بنهاية محكمة."))
    await A.menu_handler(u3, ctx)
    check("المسار أُنشئ بنجاح", "أُنشئ المسار" in last_reply(u3.message))
    check("الحالة أُغلقت", "ps:path_new" not in ctx.user_data)
    row = A.q("SELECT * FROM paths WHERE title=?", ("مسار الاختبار الآلي",), "one")
    check("المسار موجود في القاعدة", row is not None)
    return ctx
asyncio.run(path_flow())

# ───────────────────────── شفاء الحالة العالقة ─────────────────────────
print("== شفاء الحالات العالقة/التالفة ==")
async def stale_flow():
    ctx = FakeCtx()
    # حالة تالفة من نسخة قديمة (نص بدل قاموس)
    ctx.user_data["ps:lib_add"] = "GARBAGE-FROM-OLD-VERSION"
    u1 = FakeUpdate(msg=FakeMsg(text="أي رسالة عادية"))
    await A.menu_handler(u1, ctx)
    check("الحالة التالفة تُشال برسالة واضحة", "أُلغيت عملية قديمة" in last_reply(u1.message))
    check("الحالة التالفة حُذفت", "ps:lib_add" not in ctx.user_data)
    # حالة عالقة بمرحلة 3 من جلسة قديمة تبتلع النصوص — ثم زر إنشاء مسار يمسحها
    ctx.user_data["ps:lib_add"] = {"stage": 3, "title": "عنوان قديم عالق"}
    q1 = FakeQry("pthnew")
    await A.cb_router(FakeUpdate(qry=q1), ctx)
    check("زر المسار يمسح الحالة العالقة القديمة", "ps:lib_add" not in ctx.user_data)
    check("زر المسار بدأ تدفقه بنظافة", ctx.user_data.get("ps:path_new", {}).get("stage") == 1)
    u2 = FakeUpdate(msg=FakeMsg(text="مسار ما بعد التنظيف"))
    await A.menu_handler(u2, ctx)
    check("نص المسار يصل فوراً بعد التنظيف", "اكتب وصف المسار" in last_reply(u2.message))
    u3 = FakeUpdate(msg=FakeMsg(text="وصف المسار بعد التنظيف من الحالة العالقة القديمة."))
    await A.menu_handler(u3, ctx)
    check("المسار أُنشئ رغم الحالة العالقة السابقة", "أُنشئ المسار" in last_reply(u3.message))
asyncio.run(stale_flow())

# ───────────────────────── إلغاء بـ«إلغاء» ─────────────────────────
print("== الإلغاء النظيف بـ«إلغاء» ==")
async def cancel_flow():
    ctx = FakeCtx()
    q1 = FakeQry("libadd")
    await A.cb_router(FakeUpdate(qry=q1), ctx)
    u1 = FakeUpdate(msg=FakeMsg(text="إلغاء"))
    await A.menu_handler(u1, ctx)
    check("كلمة إلغاء تُغلق الحالة", "ps:lib_add" not in ctx.user_data)
    check("رد الإلغاء واضح", "تم الإلغاء" in last_reply(u1.message))
asyncio.run(cancel_flow())

# ───────────────────────── التصفير ثم الإضافة ─────────────────────────
print("== التصفير الشامل ثم المحتوى والإضافة ==")
flag_before = A.q("SELECT setting_value FROM academy_settings WHERE setting_key='seed_v146_done'", fetch="one")
check("علم البذر موجود قبل التصفير", flag_before is not None)
step_box = ["بدء"]
tables = A._run_reset_tx(step_box)
check(f"التصفير اكتمل ({tables} جدول) وآخر خطوة: {step_box[0]}", step_box[0] == "اعتماد التصفير")
flag_after = A.q("SELECT setting_value FROM academy_settings WHERE setting_key='seed_v146_done'", fetch="one")
check("علم البذر مُحي من التصفير (كي يعاد البذر)", flag_after is None)
nlib_now = A.q("SELECT COUNT(*) AS c FROM library_items", fetch="one")["c"]
npaths_now = A.q("SELECT COUNT(*) AS c FROM paths", fetch="one")["c"]
check("بعد التصفير: القاعدة نظيفة", nlib_now == 0 and npaths_now == 0, f"lib={nlib_now} paths={npaths_now}")
rl, rp = lseed.seed_real_content(A.q, A.now)
check("إعادة البذر بعد التصفير تعمل فوراً: 6 و3", (rl, rp) == (6, 3), f"got {rl},{rp}")
nlib_now = A.q("SELECT COUNT(*) AS c FROM library_items", fetch="one")["c"]
npaths_now = A.q("SELECT COUNT(*) AS c FROM paths", fetch="one")["c"]
check("المكتبة والمسارات ممتلئة بالمحتوى الحقيقي بعد التصفير", nlib_now == 6 and npaths_now == 3, f"lib={nlib_now} paths={npaths_now}")

# الإضافة تعمل بعد التصفير (تدفق كامل ثانية)
async def post_reset_add():
    ctx = FakeCtx()
    q1 = FakeQry("libadd")
    await A.cb_router(FakeUpdate(qry=q1), ctx)
    u2 = FakeUpdate(msg=FakeMsg(text="مادة بعد التصفير"))
    await A.menu_handler(u2, ctx)
    u3 = FakeUpdate(msg=FakeMsg(text="-"))
    await A.menu_handler(u3, ctx)
    u4 = FakeUpdate(msg=FakeMsg(text="محتوى حقيقي طويل بما يكفي ليصبح كتاباً مصغراً داخل الأكاديمية بعد التصفير."))
    await A.menu_handler(u4, ctx)
    check("إضافة مادة بعد التصفير تعمل", "أُضيفت المادة ككتاب مصغر" in last_reply(u4.message))
    q2 = FakeQry("pthnew")
    await A.cb_router(FakeUpdate(qry=q2), ctx)
    u5 = FakeUpdate(msg=FakeMsg(text="مسار بعد التصفير"))
    await A.menu_handler(u5, ctx)
    u6 = FakeUpdate(msg=FakeMsg(text="وصف مسار ما بعد التصفير وهدفه المهني الواضح."))
    await A.menu_handler(u6, ctx)
    check("إنشاء مسار بعد التصفير يعمل", "أُنشئ المسار" in last_reply(u6.message))
asyncio.run(post_reset_add())

# تصفير ثانٍ (تكراري) يعمل بلا فشل
step_box = ["بدء"]
A._run_reset_tx(step_box)
check("التصفير التكراري يعمل بلا أخطاء", step_box[0] == "اعتماد التصفير")
rl2, rp2 = lseed.seed_real_content(A.q, A.now)
check("البذر يعيد نفسه بعد كل تصفير", (rl2, rp2) == (6, 3), f"got {rl2},{rp2}")

# ───────────────────────── V14.7.0 — بلاغ المالك الجديد ─────────────────────────
# تجاوز محدد المعدل داخل السيناريو فقط (الضغط المكثف الوهمي ليس بلاغاً حقيقياً)
_ORIG_RATE_OK = A.rate_ok
A.rate_ok = lambda *a, **k: True

print("== V14.7.0: أزرار الإضافة تظهر دائماً حتى والقسم فارغ تماماً ==")
async def empty_state_buttons():
    # تصفير ثالث بلا بذر: نحصل على أقسام فارغة 100% (حالة بلاغ المالك الحقيقية)
    A._run_reset_tx(["بدء"])
    ctx = FakeCtx()
    # لوحة المكتبة على قاعدة فارغة: يجب أن يظهر زر إضافة مادة فعّال
    u1 = FakeUpdate(msg=FakeMsg(text="📖 المكتبة الرقمية"))
    await A.menu_handler(u1, ctx)
    lib_card = last_reply(u1.message)
    lib_kb = u1.message.markups[-1] if u1.message.markups else None
    lib_buttons = [b.text for row in (lib_kb.inline_keyboard if lib_kb else []) for b in row]
    check("المكتبة الفارغة تعرض زر «➕ إضافة مادة جديدة»", any("إضافة مادة جديدة" in b for b in lib_buttons),
          f"الأزرار: {lib_buttons}")
    check("بطاقة المكتبة الفارغة سليمة الوسوم (متوازنة وبلا وسوم دخيلة)",
          "<script>" not in lib_card and lib_card.count("<b>") == lib_card.count("</b>")
          and "<div" not in lib_card)
    # لوحة المسارات على قاعدة فارغة: يجب أن يظهر زرّا الإنشاء والإضافة
    u2 = FakeUpdate(msg=FakeMsg(text="🛤 المسارات التعليمية"))
    await A.menu_handler(u2, ctx)
    paths_card = last_reply(u2.message)
    paths_kb = u2.message.markups[-1] if u2.message.markups else None
    paths_buttons = [b.text for row in (paths_kb.inline_keyboard if paths_kb else []) for b in row]
    check("المسارات الفارغة تعرض زر «➕ إنشاء مسار جديد»", any("إنشاء مسار جديد" in b for b in paths_buttons),
          f"الأزرار: {paths_buttons}")
    check("المسارات الفارغة تعرض زر «✨ إضافة دورة لمسار»", any("إضافة دورة لمسار" in b for b in paths_buttons),
          f"الأزرار: {paths_buttons}")
asyncio.run(empty_state_buttons())

print("== V14.7.0: حارس الإدارة يوجّه بأزرار فاخرة بدل الرفض الجاف ==")
async def admin_guard_message():
    ctx = FakeCtx()
    u1 = FakeUpdate(msg=FakeMsg(text="نص حر عشوائي من المدير"))
    await A.menu_handler(u1, ctx)
    g = last_reply(u1.message)
    check("الحارس يذكّر بأزرار المكتبة والمسارات", ("المكتبة الرقمية" in g and "المسارات التعليمية" in g), g[:80])
    check("الحارس بلا أي وسوم خام", "<b>" not in g and "</" not in g)
asyncio.run(admin_guard_message())

print("== V14.7.0: الإعلان العام يصل لكل الحسابات وبطاقة فاخرة بلا رموز ==")
class RecBot:
    def __init__(self):
        self.sent = []
    async def send_message(self, chat_id, text, reply_markup=None, parse_mode=None):
        self.sent.append({"chat_id": chat_id, "text": str(text), "pm": parse_mode})
        return type("M", (), {"message_id": 700 + len(self.sent)})()

async def broadcast_everyone():
    # حسابات بأدوار كلها + المدير نفسه (بعد التصفير يبقى المدير فقط)
    A.q("INSERT INTO students(telegram_id, full_name, created_at, role) VALUES(999101,'طالب',?,'student')", (A.now(),))
    A.q("INSERT INTO students(telegram_id, full_name, created_at, role) VALUES(999102,'مدرب',?,'instructor')", (A.now(),))
    A.q("INSERT INTO students(telegram_id, full_name, created_at, role) VALUES(999103,'مشرف',?,'supervisor')", (A.now(),))
    A.q("INSERT INTO students(telegram_id, full_name, created_at, role) VALUES(999104,'ادارة ثانية',?,'admin')", (A.now(),))
    bot = RecBot()
    sent, failed = await A.broadcast_all(bot, "نص الإعلان <b>مع وسم</b>", audience="all")
    ids = sorted(s["chat_id"] for s in bot.sent)
    check("الإعلان يصل المدير نفسه وكل الأدوار", set(ids) == {A.ADMIN_ID, 999101, 999102, 999103, 999104},
          f"sent={ids}")
    check("لا وسوم تُرسل نصاً خاماً إطلاقاً (إما HTML فاخر أو نص نظيف)",
          all(s["pm"] is not None or "<b>" not in s["text"] for s in bot.sent),
          str([(s["pm"] is not None, "<b>" in s["text"]) for s in bot.sent][:2]))
    # تدفق الإعلان الكامل من محادثة المدير: بطاقة فاخرة + تقرير نتائج
    ctx = FakeCtx()
    ctx.bot = RecBot()  # التقاط إرسالات تدفق broadcast_finish نفسه
    u = FakeUpdate(msg=FakeMsg(text="أهلاً بطلابنا الأفاضل، عن قريب اختبارات شاملة"))
    u.message.replies = []
    class _M:
        async def edit_text(self, t, parse_mode=None):
            u.message.replies.append(str(t))
            return True
    u.message.edit_text = _M().edit_text
    state = await A.broadcast_finish(u, ctx)
    # V14.8.0: البث يعمل في مهمة خلفية — ننتظر اكتمال المهام المعلقة
    # قبل فحص التقرير (نفس السلوك الإنتاجي: البوت لا يتجمد أثناء البث).
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
    check("المحادثة تُغلق بعد الإرسال", state == A.ConversationHandler.END)
    card_txt = "\n".join(u.message.replies)
    check("الإعلان يُرسل كبطاقة ملكية «إعلان رسمي من الإدارة»",
          any("إعلان رسمي من الإدارة" in s["text"] for s in ctx.bot.sent))
    check("تقرير النتيجة يعرض عدد الواصلات", "نتيجة بث الإعلان" in card_txt)
    check("لا وسوم خام في تقرير النتيجة", "<b>" not in card_txt or card_txt.count("<b>") == card_txt.count("</b>"))
    check("نسخة الإعلان وصلت لمحادثة المدير نفسه عبر التدفق الكامل",
          any(s["chat_id"] == A.ADMIN_ID for s in ctx.bot.sent))
    A.q("DELETE FROM students WHERE telegram_id>999100 AND telegram_id<999200")
asyncio.run(broadcast_everyone())

print("== V14.7.0: تدفق الإضافة يعمل بعد بلاغ الفراغ (حارس الرموز على نص المستخدم) ==")
async def add_after_empty_check():
    ctx = FakeCtx()
    q1 = FakeQry("libadd")
    await A.cb_router(FakeUpdate(qry=q1), ctx)
    u2 = FakeUpdate(msg=FakeMsg(text="مادة <b>بتوسيم خاطئ</b> & رموز"))
    await A.menu_handler(u2, ctx)
    check("المرحلة 2 تطلب الوصف رغم رموز العنوان", "اكتب وصفاً" in last_reply(u2.message))
    t = A.q("SELECT title FROM library_items ORDER BY id DESC LIMIT 1", fetch="one")
    # العنوان لم يُدرج بعد (نحن في مرحلة 2) — نُكمل الإضافة ثم نفحص التخزين الخام
    u3 = FakeUpdate(msg=FakeMsg(text="وصف"))
    await A.menu_handler(u3, ctx)
    u4 = FakeUpdate(msg=FakeMsg(text="محتوى حقيقي طويل بما يكفي ليصبح كتاباً مصغراً يقرأه الطالب مباشرة من الأكاديمية الآن."))
    await A.menu_handler(u4, ctx)
    check("الإضافة اكتملت رغم رموز العنوان", "أُضيفت المادة ككتاب مصغر" in last_reply(u4.message))
    raw = A.q("SELECT title FROM library_items ORDER BY id DESC LIMIT 1", fetch="one")["title"]
    check("العنوان مخزّن خاماً كما كتبه المدير (يُهرَّب عند العرض فقط)",
          "<b>بتوسيم خاطئ</b>" in raw, f"العنوان: {raw[:60]}")
asyncio.run(add_after_empty_check())
A.rate_ok = _ORIG_RATE_OK  # استعادة المحدد الأصلي (نظافة السيناريو)

# ───────────────────────── النتيجة ─────────────────────────
print("=" * 60)
print(f"النتيجة: نجح {len(PASS)} — فشل {len(FAIL)}")
if FAIL:
    for f in FAIL:
        print("  ❌", f)
    sys.exit(1)
print("كل الاختبارات ناجحة 100%")
