# -*- coding: utf-8 -*-
"""اختبارات V14.6.0 — بلاغ المالك:
1) شفاء الأعمدة الجهازي (محاكاة قاعدة قديمة ناقصة الأعمدة).
2) البذر الملكي: مكتبة حقيقية + مسارات حقيقية بلا تكرار.
3) مادة نصية تُقرأ داخل الأكاديمية فاخرة بلا رموز.
4) بطاقة المسار: خطة مراحل + تقدم حي (⚪/🟢/✅).
5) التنبيه عند خطأ معالج نظيف تماماً — لا كود برمجي أبداً.
6) إضافة مادة نصية من الإدارة بالتدفق الكامل.
"""
import asyncio
import importlib
import os
import sys
import unittest
import tempfile
import shutil
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _fresh_module(tmpdir, dbname="lamhah_v146.db"):
    for name in ("lamhah_academy", "lamhah_pg", "lamhah_ui", "lamhah_seed"):
        sys.modules.pop(name, None)
    os.environ["LAMHAH_DB"] = os.path.join(tmpdir, dbname)
    os.environ["BOT_TOKEN"] = "123:FAKE"
    os.environ["ADMIN_ID"] = "6195038575"
    os.environ.pop("DATABASE_URL", None)
    os.environ["LAMHAH_SKIP_DOTENV"] = "1"
    A = importlib.import_module("lamhah_academy")
    A.setup_database()
    return A


class FakeBot:
    def __init__(self):
        self.sent = []

    async def get_me(self):
        return type("BM", (), {"username": "lamhah_test_bot"})()

    async def delete_message(self, chat_id, message_id):
        return True

    async def send_message(self, chat_id, text, **kw):
        self.sent.append(str(text))
        return type("M", (), {"message_id": 950 + len(self.sent)})()

    async def send_photo(self, *a, **kw):
        self.sent.append("photo")
        return type("M", (), {"message_id": 1})()

    async def send_document(self, *a, **kw):
        self.sent.append("doc")
        return type("M", (), {"message_id": 1})()

    async def send_video(self, *a, **kw):
        return type("M", (), {"message_id": 1})()

    async def send_audio(self, *a, **kw):
        return type("M", (), {"message_id": 1})()

    async def answer_callback_query(self, *a, **kw):
        return True

    async def send_chat_action(self, *a, **kw):
        return True


class FakeMsg:
    def __init__(self, chat_id=777):
        self.chat_id = chat_id
        self.sent = []
        self.markups = []
        self.deleted = []

    async def reply_text(self, text, reply_markup=None, parse_mode=None, **kw):
        self.sent.append(str(text))
        self.markups.append(reply_markup)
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


class Ctx:
    def __init__(self):
        self.user_data = {}
        self.bot = FakeBot()


ADMIN_TG = 6195038575
STU_TG = 641000001


class V146Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="lamhah_v146_")
        cls.A = A = _fresh_module(cls.tmp)
        cls.stu_sid = A.q("INSERT INTO students(telegram_id, full_name, created_at, role) VALUES(?,?,?,'student')",
                          (STU_TG, "طالب المسارات", A.now()))
        A.forget_student()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _route(self, data, uid):
        A = self.A
        qry = FakeQry(data, uid)
        up = type("UP", (), {"callback_query": qry,
                             "effective_user": type("E", (), {"id": uid})(),
                             "effective_message": qry.message,
                             "effective_chat": type("C", (), {"id": qry.message.chat_id})()})()
        ctx = Ctx()

        def _get_bot(*a, **kw):
            return ctx.bot
        up.get_bot = _get_bot
        asyncio.get_event_loop().run_until_complete(A.cb_router(up, ctx))
        return qry, ctx

    # ─── 1) شفاء الأعمدة: محاكاة قاعدة قديمة فقدت عموداً مضافاً لاحقاً ───
    def test_01_sqlite_column_healing_restores_content(self):
        A = self.A
        # نحذف العمود الجديد لمحاكاة قاعدة مُجهزة بنسخة أقدم
        con = sqlite3.connect(A.DB)
        con.execute("ALTER TABLE library_items DROP COLUMN content")
        con.commit()
        con.close()
        # إعادة تشغيل الإقلاع يجب أن تشفي العمود تلقائياً
        A.setup_database()
        con = sqlite3.connect(A.DB)
        cols = {r[1] for r in con.execute("PRAGMA table_info(library_items)")}
        con.close()
        self.assertIn("content", cols, "الشفاء التلقائي لم يستعد عمود المحتوى")

    def test_01b_schema_parser_extracts_all_tables(self):
        from lamhah_pg import _parse_schema_columns
        sql = open(os.path.join(ROOT, "sql", "01_schema.sql"), encoding="utf-8").read()
        tables = _parse_schema_columns(sql)
        self.assertGreaterEqual(len(tables), 50, "المحلل لم يستخرج كل الجداول")
        for t in ("students", "library_items", "paths", "path_courses", "exam_retake_requests"):
            self.assertIn(t, tables)
            self.assertTrue(tables[t], f"لا أعمدة لجدول {t}")
        # قيود لا أعمدة
        self.assertNotIn("id", [c[0] for c in tables["students"]])

    # ─── 2) البذر الملكي: محتوى حقيقي بلا تكرار ───
    def test_02_seed_real_content_once(self):
        A = self.A
        nlib, npaths = A.lseed.seed_real_content(A.q, A.now)
        self.assertGreaterEqual(nlib, 6, "لم تُبذر مواد المكتبة الحقيقية")
        self.assertGreaterEqual(npaths, 3, "لم تُبذر المسارات الحقيقية")
        # استدعاء ثانٍ: لا تكرار إطلاقاً
        nlib2, npaths2 = A.lseed.seed_real_content(A.q, A.now)
        self.assertEqual((nlib2, npaths2), (0, 0), "البذر كرر المحتوى عند الاستدعاء الثاني")
        # حذف الإدارة لكل المحتوى: لا عودة تلقائية للمبذور أبداً (علم دائم)
        A.q("DELETE FROM library_items")
        A.q("DELETE FROM paths")
        nlib3, npaths3 = A.lseed.seed_real_content(A.q, A.now)
        self.assertEqual((nlib3, npaths3), (0, 0), "المبذور عاد رغم العلم الدائم")
        n_items = A.q("SELECT COUNT(*) AS c FROM library_items", fetch="one")["c"]
        self.assertEqual(int(n_items), 0)
        # استعادة المحتوى للاختبارات التالية (إدراج مباشر يتجاوز العلم)
        for it in A.lseed.LIBRARY_ITEMS:
            A.q("""INSERT INTO library_items(title, description, content, file_id,
                file_type, added_by, created_at) VALUES(?,?,?,?,?,?,?)""",
                (it["title"], it["description"], it["content"], "", "text", 0, A.now()))
        for p in A.lseed.LEARNING_PATHS:
            A.q("INSERT INTO paths(title, description, created_at) VALUES(?,?,?)",
                (p["title"], p["description"], A.now()))
        items = A.q("SELECT * FROM library_items", fetch="all")
        self.assertTrue(all((i["content"] or "").strip() and (i["file_type"] or "") == "text"
                            for i in items), "مادة مبذورة بلا محتوى حقيقي")
        self.assertTrue(all(len(i["content"]) > 900 for i in items), "محتوى المادة مبذور غير كافٍ (ليس كتاباً حقيقي)")

    def test_02b_seeded_items_open_as_readable_cards(self):
        A = self.A
        first_id = A.q("SELECT id FROM library_items ORDER BY id LIMIT 1", fetch="one")["id"]
        qry, ctx = self._route(f"libi:{first_id}", STU_TG)
        self.assertFalse([a for a in qry.alerts if a[0] and "تعذر" in str(a[0])],
                         "انفجار عند فتح مادة نصية")
        self.assertTrue(qry.message.sent, "لم تُعرض بطاقة المادة النصية")
        body = qry.message.sent[-1]
        self.assertIn("الاسترجاع النشط", body, "المحتوى الحقيقي غير ظاهر للطالب")
        self.assertNotIn("None", body)
        self.assertNotIn("&lt;blockquote", body)

    # ─── 3) بطاقة المسار: خطة مراحل حقيقية + تقدم حي ───
    def test_03_path_card_shows_stage_plan(self):
        A = self.A
        pid = A.q("SELECT id FROM paths ORDER BY id LIMIT 1", fetch="one")["id"]
        qry, ctx = self._route(f"pthv:{pid}", STU_TG)
        self.assertFalse([a for a in qry.alerts if a[0] and "تعذر" in str(a[0])],
                         "انفجار عند فتح بطاقة مسار")
        self.assertTrue(qry.message.sent, "بطاقة المسار لم تُرسل")
        body = qry.message.sent[-1]
        self.assertIn("المرحلة 1", body, "خطة المراحل الحقيقية غير ظاهرة")

    def test_03b_path_progress_marks_live(self):
        A = self.A
        pid = A.q("SELECT id FROM paths ORDER BY id LIMIT 1", fetch="one")["id"]
        cid = A.q("INSERT INTO courses(title, created_at, is_published, approval, price) VALUES('مرحلة عملية',?,1,'approved',0)",
                  (A.now(),))
        A.q("INSERT INTO path_courses(path_id, course_id, position) VALUES(?,?,0)", (pid, cid))
        A.q("INSERT INTO lessons(course_id, title, content, created_at) VALUES(?,?,?,?)",
            (cid, "الدرس الأول", "محتوى", A.now()))
        # طالب غير مسجل -> ⚪ ثم يسجل -> 🟢 ثم يكمل -> ✅
        qry, _ = self._route(f"pthv:{pid}", STU_TG)
        body = qry.message.sent[-1]
        self.assertIn("⚪", body, "المرحلة المتاحة لم تُعلَّم ⚪")
        A.q("INSERT INTO enrollments(student_id, course_id, created_at, status) VALUES(?,?,?,'active')",
            (self.stu_sid, cid, A.now()))
        A.forget_student()
        qry, _ = self._route(f"pthv:{pid}", STU_TG)
        body = qry.message.sent[-1]
        self.assertIn("🟢", body, "المرحلة المسجل بها لم تُعلَّم 🟢")
        lid = A.q("SELECT id FROM lessons WHERE course_id=?", (cid,), "one")["id"]
        A.q("INSERT INTO lesson_progress(student_id, lesson_id, course_id, viewed_at, completed_at) VALUES(?,?,?,?,?)",
            (self.stu_sid, lid, cid, A.now(), A.now()))
        qry, _ = self._route(f"pthv:{pid}", STU_TG)
        body = qry.message.sent[-1]
        self.assertIn("✅", body, "المرحلة المكتملة لم تُعلَّم ✅")

    # ─── 4) التنبيه عند الخطأ نظيف: لا كود برمجي أبداً ───
    def test_04_error_alert_is_clean_no_code(self):
        A = self.A

        async def boom(update, context):
            raise RuntimeError("sensitive technical detail XYZ123")
        A.ROUTES.append(("boomv146:", boom))
        try:
            qry, _ = self._route("boomv146:1", ADMIN_TG)
        finally:
            A.ROUTES[:] = [r for r in A.ROUTES if r[0] != "boomv146:"]
        alerts = [str(a[0]) for a in qry.alerts if a[0]]
        self.assertTrue(alerts, "لم يظهر أي تنبيه عند الخطأ")
        joined = "\n".join(alerts)
        self.assertIn("تعذر تنفيذ العملية", joined)
        for leak in ("RuntimeError", "XYZ123", "TypeError", "Traceback", "AttributeError"):
            self.assertNotIn(leak, joined, f"كود برمجي ظهر في التنبيه: {leak}")

    # ─── 5) إضافة مادة نصية من الإدارة بالتدفق الكامل ───
    def test_05_admin_adds_text_material_full_flow(self):
        """V14.6.1: النص يُرسل عبر menu_handler كما في الإنتاج تماماً.
        (النسخة القديمة كانت تستدعي media_handler مباشرة بنص — وهذا مسار
        لا يحدث في الواقع أبداً: النصوص تمر عبر menu_handler حصراً، ولهذا
        كانت المرحلة الثالثة تُبتلع صمتاً أمام المالك)."""
        A = self.A

        class FakeUpdMsg:
            def __init__(self, text):
                self.text = text
                self.photo = None
                self.document = None
                self.video = None
                self.audio = None
                self.chat_id = ADMIN_TG
                self.message_id = 555
                self.sent = []

            async def reply_text(self, t, **kw):
                self.sent.append(str(t))
                return True
        updm = FakeUpdMsg("دليل مختصر لصناعة المحتوى التعليمي\nحدد الهدف أولاً، ثم ابنِ الخطوات، ثم اختبر الفهم، ثم حسّن بناء الملاحظات.")
        upd = type("UP", (), {"message": updm,
                              "effective_user": type("E", (), {"id": ADMIN_TG})(),
                              "effective_message": updm})()
        ctx = Ctx()
        ctx.user_data["ps:lib_add"] = {"stage": 3, "title": "📘 دليل صناعة المحتوى",
                                       "description": "دليل عملي مختصر"}
        asyncio.get_event_loop().run_until_complete(A.menu_handler(upd, ctx))
        self.assertTrue(updm.sent, "المرحلة الثالثة ردت بصمت — ابتلاع نصوص ممنوع")
        self.assertIn("أُضيفت المادة ككتاب مصغر", updm.sent[-1])
        self.assertNotIn("ps:lib_add", ctx.user_data, "الحالة لم تُغلق بعد الإضافة")
        item = A.q("SELECT * FROM library_items WHERE title LIKE '%دليل صناعة المحتوى%'", fetch="one")
        self.assertIsNotNone(item, "المادة النصية لم تُحفظ")
        self.assertEqual((item["file_type"] or ""), "text")
        self.assertGreater(len(item["content"] or ""), 60)
        self.assertEqual((item["file_id"] or ""), "")
        # تظهر فوراً للطالب
        qry, _ = self._route(f"libi:{item['id']}", STU_TG)
        self.assertIn("دليل صناعة المحتوى", qry.message.sent[-1])

    # ─── 5ب) حالة مكتبة عالقة/تالفة من نسخة قديمة تُشفى ذاتياً بلا ابتلاع ───
    def test_05b_stale_lib_state_self_heals(self):
        A = self.A

        class FakeUpdMsg:
            def __init__(self, text):
                self.text = text
                self.chat_id = ADMIN_TG
                self.message_id = 556
                self.sent = []

            async def reply_text(self, t, **kw):
                self.sent.append(str(t))
                return True
        updm = FakeUpdMsg("أي رسالة عادية")
        upd = type("UP", (), {"message": updm,
                              "effective_user": type("E", (), {"id": ADMIN_TG})(),
                              "effective_message": updm})()
        ctx = Ctx()
        ctx.user_data["ps:lib_add"] = "GARBAGE-OLD-VERSION"
        asyncio.get_event_loop().run_until_complete(A.menu_handler(upd, ctx))
        self.assertTrue(updm.sent, "حالة تالفة عالقة ردت بصمت")
        self.assertIn("أُلغيت عملية قديمة", updm.sent[-1])
        self.assertNotIn("ps:lib_add", ctx.user_data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
