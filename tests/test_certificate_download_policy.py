import unittest
from pathlib import Path

SOURCE = (Path(__file__).resolve().parents[1] / "lamhah_academy.py").read_text(encoding="utf-8")


class CertificateDownloadPolicyTests(unittest.TestCase):
    def test_student_certificate_download_is_unprotected(self):
        start = SOURCE.index("async def certdl_cb(")
        end = SOURCE.index("# ------------------------- المحفظة", start)
        block = SOURCE[start:end]
        self.assertIn("protect_content=False", block)
        self.assertNotIn("protect_content=True", block)

    def test_admin_certificate_delivery_is_downloadable(self):
        start = SOURCE.index("async def certreissue_cb(")
        end = SOURCE.index("# ------------------------- التقارير", start)
        block = SOURCE[start:end]
        self.assertIn("protect_content=False", block)

    def test_licensed_course_files_remain_on_license_flow(self):
        start = SOURCE.index("async def download_deliver_cb(")
        end = SOURCE.index("def _download_policy_view", start)
        block = SOURCE[start:end]
        self.assertIn("course_download_licenses", block)
        self.assertIn("protect_content=False", block)


if __name__ == "__main__":
    unittest.main()
