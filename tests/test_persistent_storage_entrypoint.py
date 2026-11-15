import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "infrlo_start.sh"


class PersistentStorageEntrypointTests(unittest.TestCase):
    def _db(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(path)
        try:
            for name in ("students", "courses", "enrollments", "certificates", "academy_settings"):
                con.execute(f"CREATE TABLE {name}(id INTEGER PRIMARY KEY)")
            con.commit()
        finally:
            con.close()

    def _isolated_app(self, base):
        app = base / "app"
        app.mkdir()
        shutil.copy2(SCRIPT, app / "infrlo_start.sh")
        return app

    def _run(self, script, env):
        return subprocess.run(["bash", str(script)], cwd=script.parent, env=env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def test_refuses_missing_persistent_database(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            app = self._isolated_app(base)
            data = base / "volume" / "lamhah.db"
            env = os.environ.copy()
            env.update({"LAMHAH_DB": str(data), "LAMHAH_STARTUP_CHECK_ONLY": "1"})
            env.pop("LAMHAH_ALLOW_EMPTY_DB", None)
            result = self._run(app / "infrlo_start.sh", env)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn("Refusing to create an empty academy database", result.stdout)
            self.assertFalse(data.exists())

    def test_accepts_valid_database_outside_source_tree(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            app = self._isolated_app(base)
            data = base / "volume" / "lamhah.db"
            self._db(data)
            env = os.environ.copy()
            env.update({"LAMHAH_DB": str(data), "LAMHAH_STARTUP_CHECK_ONLY": "1"})
            result = self._run(app / "infrlo_start.sh", env)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("Persistent SQLite database: integrity OK", result.stdout)
            self.assertIn("STARTUP CHECK OK", result.stdout)

    def test_rejects_database_inside_deployment_checkout(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            app = self._isolated_app(base)
            data = app / "test_ephemeral.db"
            env = os.environ.copy()
            env.update({"LAMHAH_DB": str(data), "LAMHAH_STARTUP_CHECK_ONLY": "1"})
            result = self._run(app / "infrlo_start.sh", env)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn("inside the deployment source directory", result.stdout)
            if data.exists():
                data.unlink()


if __name__ == "__main__":
    unittest.main()
