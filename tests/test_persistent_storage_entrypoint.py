# -*- coding: utf-8 -*-
"""اختبارات عقد نقطة الدخول infrlo_start.sh في وضع PostgreSQL.

التوقعات الجديدة:
  * لا تشغيل بلا BOT_TOKEN أو DATABASE_URL.
  * رفض أي DATABASE_URL ليس رابط PostgreSQL.
  * وضع الفحص فقط (LAMHAH_STARTUP_CHECK_ONLY=1) يفشل بأمان عند تعذر الاتصال
    دون طباعة أسرار الاتصال.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "infrlo_start.sh"


class InfrloPostgresEntrypointTests(unittest.TestCase):
    def _isolated_app(self, base):
        app = base / "app"
        app.mkdir()
        shutil.copy2(SCRIPT, app / "infrlo_start.sh")
        (app / "scripts").mkdir()
        for name in ("pg_check.py", "pg_provision.py"):
            shutil.copy2(ROOT / "scripts" / name, app / "scripts" / name)
        shutil.copy2(ROOT / "lamhah_pg.py", app / "lamhah_pg.py")
        return app

    def _run(self, script, env):
        return subprocess.run(["bash", str(script)], cwd=script.parent, env=env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)

    def test_refuses_without_bot_token(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._isolated_app(Path(td))
            env = os.environ.copy()
            env.pop("BOT_TOKEN", None)
            env["DATABASE_URL"] = "postgresql://user:pass@127.0.0.1:5/postgres"
            result = self._run(app / "infrlo_start.sh", env)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn("BOT_TOKEN", result.stdout)

    def test_refuses_without_database_url(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._isolated_app(Path(td))
            env = os.environ.copy()
            env["BOT_TOKEN"] = "123456:TESTTOKEN"
            env.pop("DATABASE_URL", None)
            result = self._run(app / "infrlo_start.sh", env)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn("DATABASE_URL", result.stdout)

    def test_rejects_non_postgres_url(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._isolated_app(Path(td))
            env = os.environ.copy()
            env["BOT_TOKEN"] = "123456:TESTTOKEN"
            env["DATABASE_URL"] = "mysql://user:pass@host/db"
            result = self._run(app / "infrlo_start.sh", env)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn("PostgreSQL", result.stdout)

    def test_check_only_fails_cleanly_on_unreachable_db(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._isolated_app(Path(td))
            env = os.environ.copy()
            env["BOT_TOKEN"] = "123456:TESTTOKEN"
            env["DATABASE_URL"] = "postgresql://lamhah_test:secret@127.0.0.1:1/postgres"
            env["LAMHAH_STARTUP_CHECK_ONLY"] = "1"
            result = self._run(app / "infrlo_start.sh", env)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn("ERROR", result.stdout)
            # لا أسرار في المخرجات
            self.assertNotIn("secret", result.stdout)


if __name__ == "__main__":
    unittest.main()
