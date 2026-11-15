import unittest
from pathlib import Path

SOURCE = (Path(__file__).resolve().parents[1] / "lamhah_academy.py").read_text(encoding="utf-8")


class MembershipCatalogPolicyTests(unittest.TestCase):
    def test_new_database_does_not_seed_fake_membership_plans(self):
        start = SOURCE.index("def setup_database():")
        end = SOURCE.index("# الاشتراكات", start) if "# الاشتراكات" in SOURCE[start:] else start + 30000
        block = SOURCE[start:end]
        self.assertIn("لا ننشئ باقات عضوية وهمية تلقائياً", block)
        self.assertNotIn('("العضوية الأساسية", 1', block)
        self.assertNotIn('("العضوية الاحترافية", 2', block)

    def test_student_empty_state_is_explicit(self):
        start = SOURCE.index("async def subs_view(")
        end = SOURCE.index("async def subspreview_cb(", start)
        block = SOURCE[start:end]
        self.assertIn("لم تنشر الإدارة أي عضوية فعلية حتى الآن", block)
        self.assertIn("لا توجد عضويات متاحة للطلب حالياً", block)

    def test_admin_cannot_publish_unconfigured_plan(self):
        start = SOURCE.index("async def planc_cb(")
        end = SOURCE.index("async def subsu_cb(", start)
        block = SOURCE[start:end]
        self.assertIn("اربط دورة منشورة واحدة على الأقل", block)
        self.assertIn("غيّر الاسم الافتراضي", block)
        self.assertIn("أضف وصفاً ومميزات حقيقية", block)


if __name__ == "__main__":
    unittest.main()
