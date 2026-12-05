# -*- coding: utf-8 -*-
"""سياسة فتح المشاركة والإحالة — V14.8.1.

القاعدة الملكية: كل رسالة تُصمم لتُشارك (بطاقة الدورة، روابط الإحالة، مهمة
السفير) يجب أن تُرسل بـ protect_content=False حتى يستطيع الطالب نسخ الرابط
وإعادة توجيه البطاقة لصديقه — وإلا انعدم غرض الميزة كلها.
وفي المقابل تبقى الحماية العامة Defaults(protect_content=True) قائمة
لمحتوى الدروس المدفوع والاختبارات دون أي مساس.
"""
import unittest
from pathlib import Path

SOURCE = (Path(__file__).resolve().parents[1] / "lamhah_academy.py").read_text(encoding="utf-8")


class ShareReferralOpenPolicyTests(unittest.TestCase):
    def _block(self, start_marker: str, end_marker: str) -> str:
        start = SOURCE.index(start_marker)
        end = SOURCE.index(end_marker, start)
        return SOURCE[start:end]

    def test_share_course_card_is_forwardable(self):
        """🔗 مشاركة الدورة مع صديق — البطاقة قابلة للنسخ وإعادة التوجيه."""
        block = self._block("async def sharec_cb(", "\nasync def certificate_request_student_cb(")
        self.assertIn("protect_content=False", block)
        self.assertNotIn("protect_content=True", block)

    def test_referral_view_screen_is_copyable(self):
        """🎁 شاشة دعوة صديق — رابط الإحالة قابل للنسخ."""
        block = self._block("async def referral_view(", "# ------------------------- طريقة سحب مكافآت الإحالة")
        self.assertIn("protect_content=False", block)
        self.assertNotIn("protect_content=True", block)

    def test_account_referral_link_is_copyable(self):
        """🔗 رابط الإحالة من لوحة الحساب — قابل للنسخ."""
        block = self._block("async def acctref_cb(", "\nasync def langsw_cb(")
        self.assertIn("protect_content=False", block)
        self.assertNotIn("protect_content=True", block)

    def test_ambassador_mission_screen_is_shareable(self):
        """🤝 مهمة السفير — الرابط داخل البطاقة قابل للنسخ والمشاركة."""
        block = self._block("async def exref_cb(", "\nasync def exrefopen_cb(")
        self.assertIn("protect_content=False", block)
        self.assertNotIn("protect_content=True", block)

    def test_lux_screen_supports_open_mode_without_changing_default(self):
        """شاشة التنقل الفاخرة تقبل protect_content اختيارياً — والافتراضي يظل محمياً."""
        self.assertIn(
            "async def lux_screen(update, text, kb=None, parse_mode=None, protect_content=None):",
            SOURCE,
        )
        # كل مسارات الإرسال داخل lux_screen تمرر المعامل (لا شاشة تنفلت من السياسة)
        self.assertGreaterEqual(SOURCE.count("protect_content=protect_content"), 4)

    def test_global_content_protection_remains_intact(self):
        """الحماية العامة لمحتوى الدروس والاختبارات لا تُمس — مفتوحة فقط رسائل المشاركة."""
        self.assertIn("Defaults(protect_content=True)", SOURCE)
        # الشهادات تبقى مفتوحة كما كانت (سياسة V13.6)
        self.assertGreaterEqual(SOURCE.count("protect_content=False"), 12)


if __name__ == "__main__":
    unittest.main()
