"""Smoke tests for the real certificate PDF builder without starting Telegram polling."""
import ast
import io
import logging
import os
import tempfile
import unittest

SOURCE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "lamhah_academy.py")
FUNCTIONS = {
    "find_arabic_font",
    "_arabic_display_fallback",
    "_certificate_arabic",
    "build_certificate_pdf",
    "_valid_certificate_pdf",
}


class CertificatePdfGenerationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SOURCE, encoding="utf-8") as handle:
            tree = ast.parse(handle.read(), filename=SOURCE)
        nodes = [node for node in tree.body
                 if isinstance(node, ast.FunctionDef) and node.name in FUNCTIONS]
        cls.temp_dir = tempfile.mkdtemp(prefix="lamhah-pdf-test-")
        namespace = {
            "__file__": SOURCE,
            "os": os,
            "io": io,
            "logging": logging,
            "log": logging.getLogger("lamhah.pdf.test"),
            "CERT_DIR": cls.temp_dir,
            "BRAND_LOGO_PATH": os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "lamhah_official_logo.jpg"),
            "DEFAULT_BOT_NAME": "أكاديمية لمحة",
            "get_setting": lambda key, default="": default,
            "fmt_amt": lambda value: str(value),
            "today": lambda: "2026-11-15",
        }
        exec(compile(ast.Module(body=nodes, type_ignores=[]), SOURCE, "exec"), namespace)
        cls.builder = staticmethod(namespace["build_certificate_pdf"])
        cls.validator = staticmethod(namespace["_valid_certificate_pdf"])

    def test_generates_real_pdf_for_arabic_certificate(self):
        path = self.builder(
            "محمد شائع", "مكافحة العدوى والأمراض المعدية", "LMHA-TEST123", 95, "lamhah_bot"
        )
        self.assertTrue(path)
        self.assertTrue(self.validator(path))
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(5), b"%PDF-")

    def test_rejects_missing_or_corrupt_pdf(self):
        self.assertFalse(self.validator(os.path.join(self.temp_dir, "missing.pdf")))
        corrupt = os.path.join(self.temp_dir, "corrupt.pdf")
        with open(corrupt, "wb") as handle:
            handle.write(b"not a pdf" * 200)
        self.assertFalse(self.validator(corrupt))


if __name__ == "__main__":
    unittest.main()
