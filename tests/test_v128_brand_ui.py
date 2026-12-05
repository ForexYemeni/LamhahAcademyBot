"""V12.8 brand identity and dashboard presentation regression tests."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(__file__))
SOURCE = os.path.join(ROOT, "lamhah_academy.py")


class V128BrandUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SOURCE, encoding="utf-8") as handle:
            cls.source = handle.read()

    def test_official_logo_asset_is_packaged(self):
        logo = os.path.join(ROOT, "assets", "lamhah_official_logo.jpg")
        self.assertTrue(os.path.isfile(logo))
        self.assertGreater(os.path.getsize(logo), 20_000)

    def test_home_panels_use_official_brand_photo(self):
        self.assertIn("async def send_branded_panel", self.source)
        # V13.9.3: الشعار الرسمي هو التصميم الوحيد — لا لوحات مرسومة إطلاقاً
        self.assertIn("BRAND_LOGO_PATH if os.path.isfile(BRAND_LOGO_PATH)", self.source)
        self.assertIn("await send_branded_panel(update.message, msg", self.source)
        self.assertIn("await send_branded_panel(\n        update.message", self.source)
        self.assertIn("return await send_branded_panel(target, caption, keyboard)", self.source)

    def test_no_drawn_dashboard_panels_anymore(self):
        # أي رسم لوحات PIL مُعطل نهائياً من قرار الهوية V13.9.3
        ui_path = os.path.join(ROOT, "lamhah_ui.py")
        with open(ui_path, encoding="utf-8") as handle:
            ui_source = handle.read()
        self.assertIn("return None", ui_source)
        self.assertNotIn("img.save(path", ui_source)

    def test_certificate_uses_official_logo_asset(self):
        self.assertIn("logo_path = BRAND_LOGO_PATH", self.source)
        self.assertIn("c.drawImage(ImageReader(logo_path)", self.source)

    def test_keyboard_labels_and_role_layouts_remain_unchanged(self):
        # تسميات الهوية الفاخرة V13.9.3 موحّدة في كل اللوحات
        for label in ('"✨📚 استكشف الدورات"', '"🎓 دوراتي"', '"💎 محفظتي"',
                      '"🏅 شهاداتي"', '"👑 العضويات الفاخرة"', '"🤖 مساعد لمحة الذكي"',
                      '"✨ إضافة دورة"', '"✨ دورة جديدة"', '"➕ إضافة درس"',
                      '"✨ إنشاء اختبار"', '"🖥 مركز تشغيل الأكاديمية"'):
            self.assertIn(label, self.source)
        self.assertIn('"🧑‍🏫 لوحة المدرب"', self.source)
        self.assertIn('ADMIN_KB = ReplyKeyboardMarkup([', self.source)
        self.assertIn('INSTRUCTOR_KB = ReplyKeyboardMarkup([', self.source)

    def test_course_creation_preview_has_all_keys(self):
        # الإصلاح الجذري V13.9.3: معاينة الدورة لا تنهار (KeyError) بعد اليوم
        self.assertIn('"instructor_id": None, "seats": 0, "reg_from": "", "reg_to": "", "archived": 0', self.source)
        self.assertIn("cc_cancel_cb", self.source)
        self.assertIn("extra_fallbacks=", self.source)
        self.assertIn("_cc_guard", self.source)

    def test_lux_transition_system_present(self):
        # نظام الانتقال الفاخر: حذف ضغطة الزر + استبدال الشاشة السابقة بأناقة
        self.assertIn("LUX_MENU_PRESS_TEXTS", self.source)
        self.assertIn("async def lux_screen", self.source)
        self.assertIn("_lux_forget_previous", self.source)


if __name__ == "__main__":
    unittest.main()
