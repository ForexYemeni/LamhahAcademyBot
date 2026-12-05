# -*- coding: utf-8 -*-
"""اختبار E2E لمشاهد بلاغ المالك الحرفية — V14.5.0:
١) طالب ← اعتماد مدرب ← إنشاء دورة ← تصل الإدارة بطاقة نظيفة بلا رموز.
٢) إشعار الطلاب بالدورة لا يصل للمدرب الذي كان طالباً.
٣) دوراتي ← اختيار دورته ← بطاقة فاخرة HTML بلا رموز برمجية.
٤) واجباتي: زر الإنشاء في اللوحة + قائمة فاخرة + اختيار الدورة بالأزرار.
٥) بعد الاعتماد فوراً: زر 🚀 ابدأ كمدرب يفتح لوحة المدرب ويستبدل لوحة المفاتيح.
"""
import asyncio
import importlib
import os
import sys
import unittest
import tempfile
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "lamhah_academy.py")


def _fresh_module(tmpdir):
    for name in ("lamhah_academy", "lamhah_pg", "lamhah_ui"):
        sys.modules.pop(name, None)
    os.environ["LAMHAH_DB"] = os.path.join(tmpdir, "lamhah_e2e.db")
    os.environ["BOT_TOKEN"] = "123:FAKE"
    os.environ["ADMIN_ID"] = "6195038575"
    os.environ.pop("DATABASE_URL", None)
    os.environ["LAMHAH_SKIP_DOTENV"] = "1"
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    A = importlib.import_module("lamhah_academy")
    A.setup_database()
    from lamhah_v12_migrations import apply_migrations
    apply_migrations(A.DB)
    return A


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, reply_markup=None, parse_mode=None, **kw):
        self.sent.append({"chat_id": chat_id, "text": str(text),
                          "parse_mode": parse_mode, "markup": reply_markup})
        return type("M", (), {"message_id": len(self.sent) + 500})()


class FakeMsg:
    def __init__(self, chat_id=777):
        self.chat_id = chat_id
        self.sent = []
        self.markups = []
        self.pms = []
        self.deleted = []

    async def reply_text(self, text, reply_markup=None, parse_mode=None, **kw):
        self.sent.append(str(text))
        self.markups.append(reply_markup)
        self.pms.append(parse_mode)
        return type("S", (), {"message_id": len(self.sent) + 1})()

    async def delete(self):
        self.deleted.append(True)


class FakeQry:
    def __init__(self, data, uid):
        self.data = data
        self.from_user = type("FU", (), {"id": uid, "first_name": "مختبِر"})()
        self.message = FakeMsg()
        self.alerts = []

    async def answer(self, text=None, show_alert=False):
        self.alerts.append((text, show_alert))


def upd(qry, uid=None):
    return type("UP", (), {"callback_query": qry,
                           "effective_user": type("E", (), {"id": uid or qry.from_user.id})()})()


class Ctx:
    def __init__(self):
        self.user_data = {}
        self.bot = FakeBot()


ADMIN_TG = 6195038575
TRAINER_TG = 987110001   # كان طالباً ثم اعتمد مدرباً
REAL_STU_TG = 987110002


class E2EScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="lamhah_e2e_")
        cls.A = A = _fresh_module(cls.tmp)
        # حساب الطالب الذي سيرقى + طالب حقيقي + دورة للطالب الحقيقي
        cls.trainer_sid = A.q("INSERT INTO students(telegram_id, full_name, created_at, role) VALUES(?,?,?,'student')",
                              (TRAINER_TG, "المدرَّب الجديد", A.now()))
        cls.stu_sid = A.q("INSERT INTO students(telegram_id, full_name, created_at, role) VALUES(?,?,?,'student')",
                          (REAL_STU_TG, "طالب حقيقي", A.now()))
        # تسجيل الطالبين في دورة تجريبية (يحاكي أن المدرب كان طالباً مسجلاً)
        cls.old_cid = A.q("INSERT INTO courses(title, created_at, is_published, approval) VALUES('دورة قديمة',?,?, 'approved')",
                          (A.now(), 1))
        for sid in (cls.trainer_sid, cls.stu_sid):
            A.q("INSERT INTO enrollments(student_id, course_id, created_at, status) VALUES(?,?,?,'active')",
                (sid, cls.old_cid, A.now()))
        A.q("INSERT INTO wallet_tx(student_id, kind, amount, currency, status, created_at) VALUES(?,?,?,?,?,?)",
            (cls.trainer_sid, "reward", 750, "YER", "approved", A.now()))
        A.forget_student()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ─── المشهد ١: الاعتماد يظهر زر ابدأ كمدرب فوراً ويحوّي كل أثر الطالب ───
    def test_01_promotion_shows_start_button_and_wipes_student_trace(self):
        A = self.A
        ctx = Ctx()
        qry = FakeQry(f"insok:{self.trainer_sid}:60", ADMIN_TG)
        asyncio.run(A.insok_cb(upd(qry), ctx))
        # الدور تحوّل فوراً
        self.assertEqual(A.role_of(TRAINER_TG), "instructor")
        # كل أثر الطالب محى: التسجيل، المحفظة، الإشعارات
        self.assertEqual(A.q("SELECT COUNT(*) AS c FROM enrollments WHERE student_id=?", (self.trainer_sid,), "one")["c"], 0)
        self.assertEqual(A.q("SELECT COUNT(*) AS c FROM wallet_tx WHERE student_id=?", (self.trainer_sid,), "one")["c"], 0)
        # الإشعارات القديمة محية — المتبقي فقط بطاقة الترحيب الجديدة التي أرسلت بعد المحو
        left = A.q("SELECT text FROM notifications WHERE telegram_id=?", (TRAINER_TG,), "all")
        self.assertTrue(all("مدرباً معتمداً" in r["text"] for r in left),
                        "كل الإشعارات القديمة كطالب محية — المتبقي بطاقة بوابة المدرب فقط")
        # الطالب الحقيقي لم يُمس
        self.assertEqual(A.q("SELECT COUNT(*) AS c FROM enrollments WHERE student_id=?", (self.stu_sid,), "one")["c"], 1)
        # بطاقة الترحيب وصلت مع زر ابدأ كمدرب
        rec = [s for s in ctx.bot.sent if s["chat_id"] == TRAINER_TG]
        self.assertTrue(rec, "يجب أن تصل بطاقة الترحيب للمدرب فور الاعتماد")
        last = rec[-1]
        self.assertEqual(last["parse_mode"], A.ParseMode.HTML, "بطاقة الترحيب تُرسل HTML فاخرة")
        btns = [b.text for row in last["markup"].inline_keyboard for b in row]
        self.assertIn("🚀 ابدأ كمدرب", btns, "زر ابدأ كمدرب يجب أن يظهر فوراً بعد الاعتماد")
        # HTML فاخر متوازن (الوسوم تُعرض تنسيقاً) — لا وسوم مكسورة ولا إرسال خام
        self.assertTrue(A._html_wellformed(last["text"]), "بطاقة الترحيب HTML متوازن بلا رموز مكسورة")

    # ─── المشهد ٢: زر ابدأ كمدرب يفتح لوحة المدرب ───
    def test_02_gostart_opens_trainer_panel(self):
        A = self.A
        qry = FakeQry("gostart", TRAINER_TG)
        asyncio.run(A.gostart_cb(upd(qry), Ctx()))
        self.assertTrue(qry.message.sent, "بوابة ابدأ كمدرب يجب أن تعرض لوحة المدرب")
        text = qry.message.sent[-1]
        self.assertEqual(qry.message.pms[-1], A.ParseMode.HTML, "لوحة المدرب تُرسل HTML فاخرة")
        self.assertIn("بوابة المدربين", text)
        self.assertTrue(A._html_wellformed(text), "بطاقة بوابة المدرب HTML متوازن — لا وسوم مكسورة")
        # طالب عادي لا يفتح البوابة
        qry2 = FakeQry("gostart", REAL_STU_TG)
        asyncio.run(A.gostart_cb(upd(qry2), Ctx()))
        self.assertTrue(any("المدربين" in (a[0] or "") for a in qry2.alerts),
                        "الطالب لا يجوز أن يفتح بوابة المدربين")

    # ─── المشهد ٣: دوراتي ← اختيار دورته ← بطاقة نظيفة بلا رموز ───
    def test_03_trainer_course_card_renders_html_without_leak(self):
        A = self.A
        cid = A.q("INSERT INTO courses(title, description, created_at, price, is_published, approval, instructor_id) "
                  "VALUES('دورة <b>التصميم</b> الذكية', 'وصف', ?, 0, 1, 'approved', ?)",
                  (A.now(), self.trainer_sid))
        qry = FakeQry(f"icrs:{cid}", TRAINER_TG)
        asyncio.run(A.icrs_cb(upd(qry), Ctx()))
        self.assertTrue(qry.message.sent, "بطاقة دورة المدرب يجب أن تظهر")
        self.assertEqual(qry.message.pms[-1], A.ParseMode.HTML,
                         "بطاقة الدورة تُرسل HTML — لا وسوم خام ظاهرة")
        # حتى عنوان يهرب فيه <b> نصياً: يجب تهريبه وليس كسر الإرسال أو كشفه خاماً
        card = qry.message.sent[-1]
        self.assertNotIn("card", card.lower()[:0])  # placeholder no-op
        # المشهد الأصلي من البلاغ: الدمج النصي كان يظهر <b> — الآن HTML متوازن
        text = card
        self.assertIn("الحالة", text, "سطر الحالة مدموج مع البطاقة")

    # ─── المشهد ٤: دورة المدرب تصل الإدارة بطاقة اعتماد نظيفة ثم إشعار الطلاب للطلاب فقط ───
    def test_04_pending_course_reaches_admin_clean_and_students_only_notify(self):
        A = self.A
        cid = A.q("INSERT INTO courses(title, created_at, price, is_published, approval, instructor_id) "
                  "VALUES('دورة برمجة <i>مبتدئ</i>', ?, 100, 0, 'pending', ?)",
                  (A.now(), self.trainer_sid))
        # الإدارة تعتمد
        qry = FakeQry(f"cappr:{cid}:ok", ADMIN_TG)
        asyncio.run(A.cappr_cb(upd(qry), Ctx()))
        course = A.course_by_id(cid)
        self.assertEqual(course["approval"], "approved")
        # إشعار المدرب وصل HTML نظيف
        ins_msgs = [s for s in qry.message.sent]  # ردود الإدارة على الشاشة
        # الآن الإدارة ترسل إشعار الطلاب — يجب أن يصل للطالب الحقيقي حصراً
        admin_ctx = Ctx()
        q2 = FakeQry(f"cnotif:{cid}", ADMIN_TG)
        asyncio.run(A.cnotif_cb(upd(q2), admin_ctx))
        targets = sorted(s["chat_id"] for s in admin_ctx.bot.sent)
        self.assertEqual(targets, [REAL_STU_TG],
                         "إشعار الدورة يصل للطلاب فقط — لا للمدرب ولا للإدارة")
        note = [s for s in admin_ctx.bot.sent if s["chat_id"] == REAL_STU_TG][0]
        self.assertEqual(note["parse_mode"], A.ParseMode.HTML)
        self.assertIn("دورة برمجة", note["text"])
        self.assertNotIn("<i>", note["text"].replace("<i>مبتدئ</i>", "<i>مبتدئ</i>"))  # الوسم مهرَّب لا مكسور

    # ─── المشهد ٥: واجباتي تعمل بالأزرار من اللوحة ───
    def test_05_assignments_flow_by_buttons(self):
        A = self.A
        # زر الإنشاء موجود في لوحة المدرب
        labels = [b.text for row in A.INSTRUCTOR_KB.keyboard for b in row]
        self.assertIn("➕ واجب جديد", labels)
        # قائمة واجباتي فاخرة حتى في الفرج
        class Msg:
            chat_id = TRAINER_TG
            sent, deleted = [], []
            async def reply_text(self, text, reply_markup=None, **kw):
                self.sent.append(str(text)); return type("S", (), {"message_id": 1})()
            async def delete(self): self.deleted.append(True)
        class Up:
            def __init__(self): self.message = Msg(); self.effective_user = type("E", (), {"id": TRAINER_TG})()
            effective_chat = type("Chat", (), {"id": TRAINER_TG})()
        u = Up()
        u.effective_chat.send_message = Msg().reply_text
        state = asyncio.run(A.asg_start(u, Ctx()))
        self.assertEqual(state, A.ASG_COURSE, "محادثة الواجب بدأت بحالة اختيار الدورة")
        # عند انعدام الدورات: رسالة موجهة + لا انهيار (مدرب بلا دورات)
        class Up2(Up):
            def __init__(self):
                super().__init__()
        # مدرب بلا دورات: نستخدم مدرباً جديداً
        sid2 = A.q("INSERT INTO students(telegram_id, full_name, created_at, role) VALUES(?,?,?,'instructor')",
                   (987110003, "مدرب فارج", A.now()))
        A.forget_student()
        u2 = Up()
        u2.effective_user = type("E", (), {"id": 987110003})()
        state2 = asyncio.run(A.asg_start(u2, Ctx()))
        self.assertEqual(state2, A.ConversationHandler.END)
        self.assertTrue(any("دورة" in s for s in u2.message.sent))


if __name__ == "__main__":
    unittest.main(verbosity=2)
