# -*- coding: utf-8 -*-
"""اختبارات V14.5.0 — عزل الإشعارات، بوابة ابدأ كمدرب، محو سجل الطالب،
حارس الرموز الشامل، وواجبات المدرب بالأزرار."""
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
    """استيراد وحدة نظيفة على قاعدة SQLite مؤقتة (دون DATABASE_URL)."""
    for name in ("lamhah_academy", "lamhah_pg", "lamhah_ui"):
        sys.modules.pop(name, None)
    os.environ["LAMHAH_DB"] = os.path.join(tmpdir, "lamhah_v145.db")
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


class _FakeBot:
    """بوت وهمي يسجل كل عمليات الإرسال للتحقق من الوجهة والوسم."""
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, reply_markup=None, parse_mode=None, **kw):
        self.sent.append({"chat_id": chat_id, "text": str(text), "parse_mode": parse_mode})
        return type("M", (), {"message_id": len(self.sent) + 100})()


class V1450SymbolGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.A = _fresh_module(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_elitehtml_preserved_on_add_and_slice(self):
        A = self.A
        card = A.elite_card("عنوان", "وصف", [A.elite_stat("مفتاح", "قيمة", "◆")],
                            ["سطر"], "تذييل", icon="🎓")
        self.assertIsInstance(card, A.EliteHTML)
        merged = card + "\nسطر إضافي"
        self.assertIsInstance(merged, A.EliteHTML, "الدمج يجب أن يحافظ على هوية البطاقة")
        sliced = card[:50]
        self.assertIsInstance(sliced, A.EliteHTML, "القص يجب أن يحافظ على هوية البطاقة")
        r = "مقدمة\n" + card
        self.assertIsInstance(r, A.EliteHTML, "__radd__ يجب أن يحافظ على الهوية")

    def test_ensure_sendable_matrix(self):
        A = self.A
        # نص عادي بلا وسوم: يبقى نصاً
        t, pm = A._ensure_sendable("رسالة عادية بدون أي وسوم")
        self.assertIsNone(pm)
        # نص عادي بوسوم متوازنة (نتيجة دمج بطاقة) — يُرسل HTML تلقائياً
        t, pm = A._ensure_sendable("سطر أول\n<b>عنوان</b>\n<blockquote>بطاقة</blockquote>")
        self.assertEqual(pm, A.ParseMode.HTML)
        # نص مكسور — تُنزع كل الوسوم ولا يظهر أي رمز
        t, pm = A._ensure_sendable("السعر < 100 و <b>عنوان مكسور</b> <div>غريب</b>")
        self.assertIsNone(pm)
        self.assertNotIn("<", t.replace("السعر < 100", ""))
        self.assertNotIn("<b>", t)
        self.assertNotIn("<div>", t)
        # بطاقة EliteHTML — HTML دائماً
        card = A.elite_card("ن", "و", [], [], "ت")
        t, pm = A._ensure_sendable(card)
        self.assertEqual(pm, A.ParseMode.HTML)
        # نص بوسوم غير مسموحة (script) — ينزع
        t, pm = A._ensure_sendable("سلام <script>alert(1)</script> فضائي")
        self.assertIsNone(pm)
        self.assertNotIn("<script>", t)

    def test_notify_guard_renders_embedded_card_as_html(self):
        """المشهد الحقيقي من تقرير المالك: بطاقة دُمجت داخل f-string وأُرسلت عبر notify."""
        A = self.A
        bot = _FakeBot()
        card = A.elite_card("دورة بانتظار الاعتماد", "استوديو الاعتماد",
                            [A.elite_stat("المدرب", "أحمد", "🧑‍🏫")], ["راجع البرنامج."],
                            "أكاديمية لمحة التعليمية", icon="⏳")
        leaky = f"دورة جديدة بانتظار الاعتماد\n\n{card}"  # f-string ينتج نصاً عادياً
        asyncio.get_event_loop().run_until_complete(
            A.notify(bot, 999001, leaky))
        rec = [s for s in bot.sent if s["chat_id"] == 999001][0]
        self.assertEqual(rec["parse_mode"], A.ParseMode.HTML,
                         "الإشعار المدمج يجب أن يُرسل HTML فاخراً لا وسوماً خاماً")

    def test_notify_strips_broken_tags(self):
        A = self.A
        bot = _FakeBot()
        asyncio.get_event_loop().run_until_complete(
            A.notify(bot, 999002, "عنوان <b>مكسور <i>فيه</b> وسوم <div>"))
        rec = [s for s in bot.sent if s["chat_id"] == 999002][0]
        self.assertIsNone(rec["parse_mode"])
        self.assertNotIn("<b>", rec["text"])
        self.assertNotIn("<div>", rec["text"])


class V1450NotificationIsolationTests(unittest.TestCase):
    """القاعدة الذهبية: إشعار الطلاب لا يصل إلا للطلاب — لا اختلاط أدوار أبداً."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.A = A = _fresh_module(cls.tmp)
        # ستة حسابات بأدوار مختلفة
        cls.uids = {"admin": 888001, "student1": 888002, "instructor": 888003,
                    "supervisor": 888004, "pending": 888005, "student2": 888006}
        for key, uid in cls.uids.items():
            A.q("INSERT INTO students(telegram_id, full_name, created_at, role) VALUES(?,?,?,?)",
                (uid, f"مستخدم {key}", A.now(), key.replace("student1", "student").replace("student2", "student")
                 if key.startswith("student") else key))
        A.forget_student()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_broadcast_default_reaches_students_only(self):
        A = self.A
        bot = _FakeBot()
        asyncio.get_event_loop().run_until_complete(
            A.broadcast_all(bot, "📣 دورة جديدة للطلاب"))
        targets = sorted(s["chat_id"] for s in bot.sent)
        self.assertEqual(targets, [self.uids["student1"], self.uids["student2"]],
                         "بث الطلاب يجب أن يصل للطلاب حصراً — لا مدرب ولا إدارة ولا مشرف")

    def test_broadcast_all_audience_reaches_everyone_including_admin(self):
        """V14.7.0 — الإعلان العام يصل «لجميع مستخدمي الأكاديمية» بلا استثناء:
        طلاباً ومدربين ومشرفين وحساب الإدارة نفسه (نسخة فورية كإثبات وصول).
        بلاغ المالك: بعد التصفير كان يبدو الإعلان «صفر مرسل» لأن المدير كان
        مستثنى — والآن يستلمه هو أولاً."""
        A = self.A
        bot = _FakeBot()
        asyncio.get_event_loop().run_until_complete(
            A.broadcast_all(bot, "📢 إعلان عام", audience="all"))
        targets = sorted(s["chat_id"] for s in bot.sent)
        expected = sorted([self.uids["student1"], self.uids["student2"],
                           self.uids["instructor"], self.uids["pending"],
                           self.uids["admin"], self.uids["supervisor"]])
        self.assertEqual(targets, expected,
                         "الإعلان العام يصل لكل الحسابات بلا استثناء — بمن فيهم الإدارة والمشرفون")

    def test_enrollment_notification_queries_filter_students(self):
        """استعلامات الإشعار الخمسة تمرقّي role='student' في المصدر."""
        with open(SOURCE, encoding="utf-8") as h:
            src = h.read()
        guarded = src.count("e.status='active' AND s.role='student'")
        self.assertGreaterEqual(guarded, 5,
                                f"توقعت 5 استعلامات إشعار محمية، وجدت {guarded}")


class V1450TrainerPromotionTests(unittest.TestCase):
    """الاعتماد يُحوّي كل أثر الطالب ويظهر زر ابدأ كمدرب."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.A = A = _fresh_module(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _seed_student_with_history(self, tg):
        A = self.A
        sid = A.q("INSERT INTO students(telegram_id, full_name, created_at) VALUES(?,?,?)",
                  (tg, "طالب للترقية", A.now()))
        cid = A.q("INSERT INTO courses(title, created_at) VALUES(?,?)", ("دورة تجريبية", A.now()))
        A.q("INSERT INTO enrollments(student_id, course_id, created_at) VALUES(?,?,?)",
            (sid, cid, A.now()))
        A.q("INSERT INTO lesson_progress(student_id, lesson_id, course_id, viewed_at) VALUES(?,?,?,?)",
            (sid, 1, cid, A.now()))
        A.q("INSERT INTO favorites(student_id, lesson_id, created_at) VALUES(?,?,?)",
            (sid, 1, A.now()))
        A.q("INSERT INTO lesson_notes(student_id, lesson_id, course_id, note_text, created_at, updated_at) VALUES(?,?,?,?,?,?)",
            (sid, 1, cid, "ملاحظة", A.now(), A.now()))
        A.q("INSERT INTO reviews(course_id, student_id, rating, created_at) VALUES(?,?,?,?)",
            (cid, sid, 5, A.now()))
        A.q("INSERT INTO subscriptions(student_id, plan_id, starts_at, expires_at) VALUES(?,?,?,?)",
            (sid, 1, A.now(), A.now()))
        A.q("INSERT INTO attendance(session_id, student_id, course_id, date) VALUES(?,?,?,?)",
            (1, sid, cid, A.today()))
        A.q("INSERT INTO assignment_subs(assignment_id, student_id, submitted_at) VALUES(?,?,?)",
            (1, sid, A.now()))
        A.q("INSERT INTO exam_attempts(exam_id, student_id, telegram_id, started_at) VALUES(?,?,?,?)",
            (1, sid, tg, A.now()))
        A.q("INSERT INTO exam_retake_requests(exam_id, student_id, telegram_id, created_at) VALUES(?,?,?,?)",
            (1, sid, tg, A.now()))
        A.q("INSERT INTO competition_entries(competition_id, student_id, telegram_id, created_at) VALUES(?,?,?,?)",
            (1, sid, tg, A.now()))
        A.q("INSERT INTO certificates(telegram_id, code, created_at) VALUES(?,?,?)",
            (tg, f"LMHA-T{tg}", A.now()))
        A.q("INSERT INTO certificate_requests(student_id, course_id, course_title_snapshot, completed_at, requested_at) VALUES(?,?,?,?,?)",
            (sid, cid, "دورة تجريبية", A.now(), A.now()))
        A.q("INSERT INTO wallet_tx(student_id, kind, amount, currency, status, created_at) VALUES(?,?,?,?,?,?)",
            (sid, "reward", 500, "YER", "approved", A.now()))
        A.q("INSERT INTO referrals(referrer_id, invited_telegram_id, created_at) VALUES(?,?,?)",
            (sid, 555000, A.now()))
        A.q("INSERT INTO notifications(telegram_id, kind, text, status, created_at) VALUES(?,?,?,?,?)",
            (tg, "generic", "إشعار قديم", "sent", A.now()))
        A.q("INSERT INTO tickets(student_id, telegram_id, subject, created_at) VALUES(?,?,?,?)",
            (sid, tg, "تذكرة قديمة", A.now()))
        A.q("INSERT INTO payment_requests(telegram_id, course_id, amount, proof_file_id, proof_type, status, created_at) VALUES(?,?,?,?,?,?,?)",
            (tg, cid, 100, "f", "photo", "pending", A.now()))
        A.q("INSERT INTO payment_requests(telegram_id, course_id, amount, proof_file_id, proof_type, status, created_at) VALUES(?,?,?,?,?,?,?)",
            (tg, cid, 200, "f", "photo", "approved", A.now()))
        return sid, cid

    def _count(self, table, where="", params=()):
        A = self.A
        return A.q(f"SELECT COUNT(*) AS c FROM {table} {where}", params, "one")["c"]

    def test_wipe_removes_everything_but_identity_and_keeps_financial_archive(self):
        A = self.A
        tg = 888101
        sid, _ = self._seed_student_with_history(tg)
        counts = A.wipe_student_history(sid)
        self.assertTrue(counts, "يجب أن يُسجل عدد المحو")
        for table in ("enrollments", "lesson_progress", "favorites", "lesson_notes",
                      "reviews", "subscriptions", "attendance", "assignment_subs",
                      "exam_attempts", "exam_retake_requests", "competition_entries",
                      "certificate_requests", "wallet_tx", "referrals", "notifications",
                      "tickets", "course_download_requests"):
            self.assertEqual(self._count(table), 0, f"يجب أن يُمحى {table} كلياً")
        self.assertEqual(self._count("certificates", "WHERE telegram_id=?", (tg,)), 0)
        # صف الهوية يبقى، والسجل المالي المعتمد أرشيف لا يُمس، والمعلّق يُحذف
        row = A.q("SELECT * FROM students WHERE id=?", (sid,), "one")
        self.assertIsNotNone(row, "صف الهوية يجب أن يبقى")
        self.assertEqual(self._count("payment_requests", "WHERE telegram_id=? AND status='approved'", (tg,)), 1)
        self.assertEqual(self._count("payment_requests", "WHERE telegram_id=? AND status='pending'", (tg,)), 0)

    def test_promote_sets_role_wipes_and_invalidates_cache(self):
        A = self.A
        tg = 888102
        sid, _ = self._seed_student_with_history(tg)
        self.assertEqual(A.role_of(tg), "student")
        s = A.promote_to_instructor(sid, 6195038575, 50)
        self.assertIsNotNone(s)
        self.assertEqual(A.role_of(tg), "instructor", "الدور الجديد يجب أن يسري فوراً")
        self.assertEqual(self._count("enrollments"), 0, "تسجيلاته كطالب محية")
        self.assertEqual(self._count("wallet_tx", "WHERE student_id=?", (sid,)), 0, "محفظته صفّرت")
        row = A.q("SELECT role, commission_percent FROM students WHERE id=?", (sid,), "one")
        self.assertEqual(row["role"], "instructor")
        self.assertEqual(float(row["commission_percent"]), 50.0)

    def test_trainer_welcome_button_and_gostart_registered(self):
        with open(SOURCE, encoding="utf-8") as h:
            src = h.read()
        self.assertIn('InlineKeyboardButton("🚀 ابدأ كمدرب", style="success", callback_data="gostart")', src)
        self.assertIn('("gostart", gostart_cb)', src)
        self.assertIn("async def gostart_cb", src)
        self.assertIn("wipe_student_history(sid)", src)
        self.assertIn("def wipe_student_history", src)

    def test_promotion_flow_wired_from_admin_approval(self):
        with open(SOURCE, encoding="utf-8") as h:
            src = h.read()
        i = src.index("s = promote_to_instructor(int(sid), qry.from_user.id, pct)")
        block = src[i:i + 1200]
        self.assertIn("ابدأ كمدرب", block)
        self.assertIn("elite_card(", block)


class V1450AssignmentsTrainerTests(unittest.TestCase):
    """واجباتي في حساب المدرب: زر الإنشاء موجود والمحادثة بالأزرار."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.A = _fresh_module(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_trainer_keyboard_has_new_assignment_button(self):
        A = self.A
        labels = []
        for row in A.INSTRUCTOR_KB.keyboard:
            for btn in row:
                labels.append(btn.text)
        self.assertIn("➕ واجب جديد", labels, "زر إنشاء الواجب مفقود من لوحة المدرب!")
        self.assertIn("📋 واجباتي", labels)

    def test_assignment_conversation_registers_button_selection(self):
        with open(SOURCE, encoding="utf-8") as h:
            src = h.read()
        self.assertIn("CallbackQueryHandler(asg_course_cb, pattern=r\"^asgc:\")", src)
        self.assertIn("CallbackQueryHandler(asg_cancel_cb, pattern=r\"^asgcancel$\")", src)
        self.assertIn("➕ New Assignment", src, "نظير الزر بالإنجليزية مفقود")
        self.assertIn("➕ Add Live Class", src, "نظير زر الفصل المباشر بالإنجليزية مفقود")

    def test_asg_start_uses_buttons_not_numbers(self):
        with open(SOURCE, encoding="utf-8") as h:
            src = h.read()
        i = src.index("async def asg_start")
        block = src[i:src.index("async def asg_course(")]
        self.assertIn('callback_data=f"asgc:{c[\'id\']}"', block)
        self.assertNotIn("أرسل رقم الدورة", block, "يجب ألا يُطلب من المدرب كتابة أرقام")

    def test_admin_course_approval_card_is_clean_elite(self):
        """بطاقة اعتماد دورة المدرب تصل الإدارة بطاقة ملكية نظيفة — لا دمج خام."""
        with open(SOURCE, encoding="utf-8") as h:
            src = h.read()
        self.assertIn('elite_card(\n            "دورة جديدة بانتظار الاعتماد"', src)
        self.assertNotIn("{course_card_text(course)[:1500]}", src,
                         "الدمج الخام القديم للبطاقة داخل نص الإشعار ما زال موجوداً")

    def test_course_notification_targets_students_and_escapes(self):
        with open(SOURCE, encoding="utf-8") as h:
            src = h.read()
        i = src.index("async def cnotif_cb")
        block = src[i:src.index("async def cappr_cb")]
        self.assertIn("_elite_esc(course['title'])", block, "عنوان الدورة يجب تهريبه")
        self.assertNotIn("broadcast_all(\n        context.bot,\n        f\"📣", block)


if __name__ == "__main__":
    unittest.main(verbosity=2)
