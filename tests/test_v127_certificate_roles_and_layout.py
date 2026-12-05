"""Regression checks for V12.7 certificate management, role isolation and UI order."""
import os
import unittest

SOURCE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "lamhah_academy.py")


class V127CertificateAndRoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SOURCE, encoding="utf-8") as handle:
            cls.source = handle.read()

    def test_admin_certificate_center_has_all_states_and_actions(self):
        for token in ("certadmin:0:all", "certstatus:", "suspended", "revoked", "certexport:", "certdetail:"):
            self.assertIn(token, self.source)

    def test_certificate_export_and_delivery_are_unprotected(self):
        self.assertIn("protect_content=False", self.source)
        self.assertIn("async def certexport_cb", self.source)
        self.assertIn("async def certdl_cb", self.source)

    def test_instructor_keyboard_does_not_offer_student_mode(self):
        block = self.source.split("INSTRUCTOR_KB = ReplyKeyboardMarkup([", 1)[1].split("], resize_keyboard=True)", 1)[0]
        self.assertNotIn("STUDENT_HOME", block)

    def test_student_actions_are_role_gated(self):
        # V14.8.0: المتقدم ليصبح مدرباً (pending_instructor) يُعامل طالباً كاملاً
        # في الواجهة حتى القرار — كما يوعد رد الطلب نفسه (علاج الفخ الأسود).
        self.assertIn('if r == "student" or r == "pending_instructor":', self.source)
        self.assertIn('role_of(qry.from_user.id) not in ("student", "pending_instructor")', self.source)
        self.assertIn('student_only_prefixes = ("certlist", "certdl:", "certreq:", "crs:", "mods:", "modl:",', self.source)

    def test_cached_old_certificate_pdfs_are_rebuilt(self):
        block = self.source.split("async def certdl_cb", 1)[1].split("# ------------------------- المحفظة", 1)[0]
        self.assertTrue("path = build_certificate_pdf" in block or "asyncio.to_thread(\n        build_certificate_pdf" in block, "certificate rebuild path missing")
        self.assertIn("لا نعيد استخدام PDF مخزّن", self.source)

    def test_lesson_navigation_is_sent_after_content(self):
        block = self.source.split("async def send_lesson_msg", 1)[1].split("# =====================================================================", 1)[0]
        self.assertLess(block.index("if body:"), block.index('if kb:\n        await bot.send_message(chat_id, "إجراءات الدرس والتنقل"'))


if __name__ == "__main__":
    unittest.main()
