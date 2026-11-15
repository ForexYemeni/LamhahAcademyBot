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
        self.assertIn("photo=logo", self.source)
        self.assertIn("await send_branded_panel(update.message, msg", self.source)
        self.assertIn("await send_branded_panel(\n        update.message", self.source)

    def test_certificate_uses_official_logo_asset(self):
        self.assertIn("logo_path = BRAND_LOGO_PATH", self.source)
        self.assertIn("c.drawImage(ImageReader(logo_path)", self.source)

    def test_keyboard_labels_and_role_layouts_remain_unchanged(self):
        self.assertIn('"📚 الدورات التعليمية"', self.source)
        self.assertIn('"🧑‍🏫 لوحة المدرب"', self.source)
        self.assertIn('ADMIN_KB = ReplyKeyboardMarkup([', self.source)
        self.assertIn('INSTRUCTOR_KB = ReplyKeyboardMarkup([', self.source)


if __name__ == "__main__":
    unittest.main()
