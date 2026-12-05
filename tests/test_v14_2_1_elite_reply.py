# -*- coding: utf-8 -*-
"""اختبارات V14.2.1 — العلاج الجذري لظهور «الرموز النصية البرمجية».

تقرير المالك: «بتظهر رموز نصية برمجية عند الضغط على اضافة درس».
السبب الجذري: 15 موضعاً كانت تُرسل بطاقة elite_card (HTML) عبر reply_text
بدون parse_mode=HTML فظهرت وسوم <b>/<blockquote> كنص برمجي حرفي.
الحل: دالة elite_reply الموحدة — HTML أولاً مع سقوط آمن لنص نظيف بلا وسوم.

هذه الفحوص تحبس الانحدار: أي موضع مستقبلي يرسل elite_card عبر reply_text
دون parse_mode أو دون elite_reply سيفشل الاختبار فوراً.
"""
import asyncio
import importlib
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "lamhah_academy.py")


class EliteReplyStaticTests(unittest.TestCase):
    """فحوص المصدر الثابتة: كل بطاقة فاخرة تُرسل بأمان في كل الملف."""

    @classmethod
    def setUpClass(cls):
        with open(SOURCE, encoding="utf-8") as h:
            cls.lines = h.read().split("\n")

    def _call_end(self, idx):
        depth = 0
        started = False
        j = idx
        while j < len(self.lines):
            for ch in self.lines[j]:
                if ch == "(":
                    depth += 1
                    started = True
                elif ch == ")":
                    depth -= 1
            if started and depth <= 0:
                return j
            j += 1
        return idx

    def test_every_elite_card_send_is_parse_mode_safe(self):
        """لا يوجد أي reply_text يرسل elite_card دون elite_reply أو parse_mode."""
        bad = []
        starters = [i for i, l in enumerate(self.lines) if ".reply_text(" in l]
        for idx in starters:
            end = self._call_end(idx)
            call = "\n".join(self.lines[idx:end + 1])
            if "elite_card(" not in call:
                continue
            if "parse_mode" in call or "elite_reply(" in call:
                continue
            bad.append(idx + 1)
        self.assertEqual(bad, [], f"مواضع ترسل البطاقة الملكية بلا حماية HTML: {bad}")

    def test_elite_reply_helper_exists_with_safe_fallback(self):
        src = "\n".join(self.lines)
        self.assertIn("async def elite_reply(target, text", src)
        self.assertIn("_strip_html_tags(text)", src, "السقوط الآمن يجب أن يزيل الوسوم لا يعرضها")

    def test_lesson_studio_all_steps_use_elite_reply(self):
        """محادثة إضافة الدرس كاملة (كل خطواتها) عبر elite_reply — 15 موضع استدعاء + التعريف."""
        src = "\n".join(self.lines)
        self.assertEqual(src.count("elite_reply("), 16,
                         "عدد مواضع elite_reply تغير — راجع الفحص الثابت أعلاه")


class EliteReplyLiveTests(unittest.TestCase):
    """تدفق حقيقي: الضغط على «إضافة درس» يجب أن يرسل HTML ولا يظهر وسوم برمجية."""

    @classmethod
    def setUpClass(cls):
        for name in ("lamhah_academy", "lamhah_pg", "lamhah_ui"):
            sys.modules.pop(name, None)
        cls.tmp = tempfile.mkdtemp(prefix="lamhah_v1421_")
        os.environ["LAMHAH_DB"] = os.path.join(cls.tmp, "lamhah_v1421.db")
        os.environ["BOT_TOKEN"] = "123:FAKE"
        os.environ["ADMIN_ID"] = "6195038575"
        os.environ.pop("DATABASE_URL", None)
        os.environ["LAMHAH_SKIP_DOTENV"] = "1"
        if ROOT not in sys.path:
            sys.path.insert(0, ROOT)
        cls.A = importlib.import_module("lamhah_academy")
        cls.A.setup_database()
        from lamhah_v12_migrations import apply_migrations
        apply_migrations(cls.A.DB)
        A = cls.A
        # دورة تابعة للمدير مباشرة
        A.q("INSERT INTO courses(title,description,goals,level,price,duration_hours,created_at) "
            "VALUES('دورة فحص الرموز البرمجية','', '', 'beginner',0,0,?)", (A.now(),))
        cls.cid = A.q("SELECT id FROM courses ORDER BY id DESC LIMIT 1", (), "one")["id"]

    def test_la_start_sends_html_card_not_raw_tags(self):
        """ضغطة «➕ إضافة درس»: البطاقة تصل HTML فاخرة — لا وسوم برمجية حرفية."""
        A = self.A
        sent = {}
        upd = type("U", (), {})()
        upd.effective_user = type("EU", (), {"id": 6195038575})()
        upd.message = type("M", (), {
            "text": "➕ إضافة درس",
            "reply_text": None,
        })()

        async def fake_reply_text(text, reply_markup=None, **kw):
            sent["text"] = str(text)
            sent["kw"] = kw
            sent["markup"] = reply_markup
            return type("M2", (), {"message_id": 1})()

        upd.message.reply_text = fake_reply_text
        upd.message.delete = asyncio.sleep  # تُستدعى بدون انتظار نتيجة حقيقية
        ctx = type("C", (), {"user_data": {}})()
        ctx.user_data = {}
        asyncio.run(A.la_start(upd, ctx))
        self.assertIn("text", sent, "لم تُرسل أي بطاقة عند الضغط على إضافة درس")
        self.assertEqual(sent["kw"].get("parse_mode"), A.ParseMode.HTML,
                         "الخلل الأصلي عاد: البطاقة أُرسلت بلا parse_mode=HTML فتظهر الوسوم برمجية")
        # البطاقة الفاخرة موجودة الهوية
        self.assertIn("استوديو إنشاء الدروس", sent["text"])
        self.assertIn("<b>", sent["text"])

    def test_elite_reply_fallback_never_shows_tags(self):
        """فشل تحليل HTML؟ الطالب/المدير يرى نصاً نظيفاً — لا <b> ولا <blockquote> أبداً."""
        A = self.A

        class BadTarget:
            def __init__(self):
                self.sent = {}

            async def reply_text(self, text, reply_markup=None, **kw):
                self.sent["kw"] = kw
                self.sent["text"] = str(text)
                if kw.get("parse_mode"):
                    raise RuntimeError("محاكاة فشل تحليل HTML")
                return None

        t = BadTarget()
        card = A.elite_card("عنوان فاخر", "شرح", ["سطر حقائق"], ["سطر إرشاد"], "LAMHAH ELITE")
        asyncio.run(A.elite_reply(t, card, reply_markup=None))
        self.assertNotIn("parse_mode", t.sent["kw"], "المحاولة الأولى HTML كما هو مطلوب")
        self.assertNotIn("<b>", t.sent["text"], "تسريب وسم برمجي في السقوط الآمن!")
        self.assertNotIn("<blockquote>", t.sent["text"], "تسريب وسم برمجي في السقوط الآمن!")
        self.assertIn("عنوان فاخر", t.sent["text"], "المحتوى النصي يجب أن يبقى كاملاً")


if __name__ == "__main__":
    unittest.main()
