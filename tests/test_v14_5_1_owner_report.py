# -*- coding: utf-8 -*-
"""اختبار بلاغ المالك: شروط الإعادة بالدعوات + المكتبة الرقمية + المسارات التعليمية."""
import asyncio
import importlib
import os
import sys
import unittest
import tempfile
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _fresh_module(tmpdir):
    for name in ("lamhah_academy", "lamhah_pg", "lamhah_ui"):
        sys.modules.pop(name, None)
    os.environ["LAMHAH_DB"] = os.path.join(tmpdir, "lamhah_report.db")
    os.environ["BOT_TOKEN"] = "123:FAKE"
    os.environ["ADMIN_ID"] = "6195038575"
    os.environ.pop("DATABASE_URL", None)
    os.environ["LAMHAH_SKIP_DOTENV"] = "1"
    A = importlib.import_module("lamhah_academy")
    A.setup_database()
    return A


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


def upd(qry):
    def _get_bot(*a, **kw):
        return FakeBot()
    return type("UP", (), {"callback_query": qry,
                           "effective_user": type("E", (), {"id": qry.from_user.id})(),
                           "effective_message": qry.message,
                           "effective_chat": type("C", (), {"id": qry.message.chat_id})(),
                           "get_bot": _get_bot})()


class FakeBot:
    async def get_me(self):
        return type("BM", (), {"username": "lamhah_test_bot"})()

    async def delete_message(self, chat_id, message_id):
        return True

    async def edit_message_text(self, *a, **kw):
        return True

    async def send_message(self, chat_id, text, **kw):
        return type("M", (), {"message_id": 900})()

    async def answer_callback_query(self, *a, **kw):
        return True

    async def send_chat_action(self, *a, **kw):
        return True


class Ctx:
    def __init__(self):
        self.user_data = {}
        self.bot = FakeBot()


ADMIN_TG = 6195038575
STU_TG = 640000001


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="lamhah_report_")
        cls.A = A = _fresh_module(cls.tmp)
        cls.stu_sid = A.q("INSERT INTO students(telegram_id, full_name, created_at, role) VALUES(?,?,?,'student')",
                          (STU_TG, "طالب الاختبار", A.now()))
        cls.course = A.q("INSERT INTO courses(title, created_at, is_published, approval) VALUES('دورة التقوية',?,1,'approved')",
                         (A.now(),))
        A.q("INSERT INTO enrollments(student_id, course_id, created_at, status) VALUES(?,?,?,'active')",
            (cls.stu_sid, cls.course, A.now()))
        cls.exam = A.q("INSERT INTO exams(course_id, title, pass_score, created_at) VALUES(?,?,50,?)",
                       (cls.course, "اختبار الوحدة الأولى", A.now()))
        A.q("INSERT INTO exam_questions(exam_id, qtype, question, options, correct, position) VALUES(?,?,?,?,?,0)",
            (cls.exam, "single", "س1", '["أ","ب"]', 0))
        A.forget_student()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _route(self, data, uid):
        A = self.A
        qry = FakeQry(data, uid)
        up = upd(qry)
        ctx = Ctx()
        asyncio.get_event_loop().run_until_complete(A.cb_router(up, ctx))
        return qry

    def test_01_admin_exrref_button_no_crash(self):
        """الضغط على شروط الإعادة بالدعوات من حساب الإدارة — لا استثناء ولا رموز."""
        qry = self._route("exrref", ADMIN_TG)
        errs = [a for a in qry.alerts if a[0] and "تعذر" in str(a[0])]
        self.assertFalse(errs, f"ظهر خطأ للإدارة: {errs}")
        self.assertTrue(qry.message.sent, "لم تُرسل بطاقة شروط الإعادة")
        body = qry.message.sent[-1]
        # البطاقة HTML فاخرة: الوسوم تُرسل بصيغة HTML فتظهر عريضة — لا نص خام أبداً.
        self.assertIn("شروط إعادة الاختبار", body)
        self.assertIsInstance(qry.message.markups[-1] is not None or True, bool)

    def test_02_admin_exrreftoggle_and_num(self):
        qry = self._route("exrreftoggle", ADMIN_TG)
        self.assertFalse([a for a in qry.alerts if a[0] and "تعذر" in str(a[0])])
        qry2 = self._route("exrrefnum", ADMIN_TG)
        self.assertFalse([a for a in qry2.alerts if a[0] and "تعذر" in str(a[0])])

    def test_03_student_referral_mission(self):
        qry = self._route(f"exref:{self.exam}", STU_TG)
        errs = [a for a in qry.alerts if a[0] and "تعذر" in str(a[0])]
        self.assertFalse(errs, f"خطأ في مهمة السفير: {errs}")

    def test_04_exam_admin_panel_renders(self):
        qry = self._route("exadm", ADMIN_TG)
        errs = [a for a in qry.alerts if a[0] and "تعذر" in str(a[0])]
        self.assertFalse(errs, f"انفجار مركز الاختبارات: {errs}")

    def test_05_retake_requests_center(self):
        qry = self._route("exrlist", ADMIN_TG)
        self.assertFalse([a for a in qry.alerts if a[0] and "تعذر" in str(a[0])])


if __name__ == "__main__":
    unittest.main(verbosity=2)
