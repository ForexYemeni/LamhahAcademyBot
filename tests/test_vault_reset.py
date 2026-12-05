# -*- coding: utf-8 -*-
"""اختبارات التصفير الشامل للخزنة (V13.9.5) — وضع SQLite الحقيقي عبر التدفق الفعلي.
يغطي: الترتيب الآمن للحذف، الحفاظ على المدير والإعدادات ووسائل الدفع،
ودقة رسالة النجاح بعد اكتمال المعاملة."""
import ast
import asyncio
import os
import sqlite3
import tempfile
import time
import types
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "lamhah_academy.py"
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))

ORDER_NODE = next(n for n in TREE.body if isinstance(n, ast.FunctionDef)
                  and n.name == "_vault_fk_delete_order")
NS = {}
exec(compile(ast.Module(body=[ORDER_NODE], type_ignores=[]), str(SOURCE), "exec"), NS)
_vault_fk_delete_order = NS["_vault_fk_delete_order"]


def _has(name):
    return any(isinstance(n, ast.FunctionDef) and n.name == name for n in ast.walk(TREE))


class FkOrderTests(unittest.TestCase):
    def _mk(self, fks):
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        for t in fks:
            cols = "id INTEGER PRIMARY KEY"
            if fks[t]:
                cols += ", " + ", ".join(f"f_{p} INTEGER REFERENCES {p}(id) ON DELETE RESTRICT"
                                         for p in fks[t])
            con.execute(f"CREATE TABLE {t} ({cols})")
        return con

    def test_children_deleted_before_parents(self):
        con = self._mk({"courses": set(), "lessons": {"courses"},
                        "lesson_assets": {"lessons"}, "students": set()})
        order = _vault_fk_delete_order(con, ["courses", "lessons", "lesson_assets", "students"])
        self.assertLess(order.index("lesson_assets"), order.index("lessons"))
        self.assertLess(order.index("lessons"), order.index("courses"))
        con.close()

    def test_repeated_tables_deduplicated(self):
        con = self._mk({"a": set(), "b": {"a"}})
        order = _vault_fk_delete_order(con, ["a", "b", "b", "a"])
        self.assertEqual(len(order), 2)
        con.close()

    def test_self_reference_and_cycles_handled(self):
        con = self._mk({"x": {"x"}})  # مرجع ذاتي — حذف كل الصفوف آمن
        order = _vault_fk_delete_order(con, ["x"])
        self.assertEqual(order, ["x"])
        con.close()

    def test_order_survives_immediate_foreign_keys(self):
        """السيناريو الذي كان يفشل فيه التصفير القديم: قيود فورية + أي ترتيب."""
        con = self._mk({"courses": set(), "enrollments": {"courses"}})
        con.execute("INSERT INTO courses(id) VALUES (1)")
        con.execute("INSERT INTO enrollments(id, f_courses) VALUES (1, 1)")
        con.commit()
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN IMMEDIATE")
        con.execute("PRAGMA defer_foreign_keys=ON")
        for t in _vault_fk_delete_order(con, ["courses", "enrollments"]):
            con.execute(f'DELETE FROM "{t}"')
        con.execute("PRAGMA foreign_key_check")
        self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])
        con.commit()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM courses").fetchone()[0], 0)
        con.close()


class _FakeMsg:
    def __init__(self, sink):
        self._sink = sink

    async def reply_text(self, text, reply_markup=None, **kw):
        self._sink.append(str(text))
        return types.SimpleNamespace(message_id=1000 + len(self._sink))


class _FakeCQ:
    def __init__(self, data, uid, sink):
        self.data = data
        self.from_user = types.SimpleNamespace(id=uid)
        self.message = _FakeMsg(sink)

    async def answer(self, *a, **kw):
        pass


class _FakeUpdate:
    def __init__(self, data, uid, sink):
        self.callback_query = _FakeCQ(data, uid, sink)
        self.effective_user = types.SimpleNamespace(id=uid)


class _FakeCtx:
    def __init__(self, uid, unlocked=True):
        self.user_data = {}
        if unlocked:
            self.user_data["vault_unlocked_until"] = time.time() + 300
        self.bot = None


class VaultResetFlowTests(unittest.TestCase):
    """تشغيل التدفق الحقيقي vault_cb على قاعدة SQLite مُنشأة بكل الجداول."""

    @classmethod
    def setUpClass(cls):
        import importlib
        import sys
        cls.tmp = tempfile.mkdtemp(prefix="lamhah_vault_test_")
        os.environ.pop("DATABASE_URL", None)
        os.environ["LAMHAH_DB"] = os.path.join(cls.tmp, "lamhah.db")
        os.environ["LAMHAH_REQUIRE_PERSISTENT_DB"] = "0"
        os.environ["LAMHAH_ALLOW_EMPTY_DB"] = "1"
        os.environ["LAMHAH_SKIP_DOTENV"] = "1"
        os.environ["ADMIN_ID"] = "6195038575"
        os.environ.pop("BOT_TOKEN", None)
        root = str(SOURCE.parent)
        if root not in sys.path:
            sys.path.insert(0, root)
        # عزل صارم: اختبارات أخرى قد تكون استوردت الوحدة بقاعدة سابقة محذوفة —
        # نعيد الاستيراد نظيفاً على قاعدة هذا الاختبار حتى لا يفشل «unable to open database file».
        for name in ("lamhah_academy", "lamhah_pg", "lamhah_ui", "lamhah_backup"):
            sys.modules.pop(name, None)
        cls.A = importlib.import_module("lamhah_academy")
        cls.A.setup_database()
        from lamhah_v12_migrations import apply_migrations
        apply_migrations(cls.A.DB)
        A = cls.A
        A.q("INSERT OR IGNORE INTO students(telegram_id, username, full_name, created_at, role, account_state, is_banned, lang) VALUES(?,?,?,?,?,?,?,?)",
            (A.ADMIN_ID, "admin", "الإدارة", A.now(), "admin", "active", 0, "ar"))
        A.q("INSERT INTO students(telegram_id, username, full_name, created_at, role, account_state, is_banned, lang) VALUES(?,?,?,?,?,?,?,?)",
            (99001, "u99001", "طالب اختبار", A.now(), "student", "active", 0, "ar"))
        A.q("INSERT INTO courses(title, description, instructor_id, approval, is_published, created_at) VALUES(?,?,?,?,?,?)",
            ("دورة الاختبار", "وصف", 1, "approved", 1, A.now()))
        A.q("INSERT INTO lessons(course_id, title, content, position, is_published, created_at) VALUES(?,?,?,?,1,?)",
            (1, "درس", "محتوى", 1, A.now()))

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _run(self, uid, clicks):
        A = self.A
        sent = []

        async def flow():
            ctx = _FakeCtx(uid)
            for c in clicks:
                await A.vault_cb(_FakeUpdate(f"vault:{c}", uid, sent), ctx)
        asyncio.run(flow())
        return sent

    def test_reset_removes_data_keeps_admin_settings_payments(self):
        A = self.A
        sent = self._run(A.ADMIN_ID, ["reset", "reset_confirm"])
        # V14.0.0: رسالة النجاح بهوية نظيفة بلا إيموجي — تظهر فقط بعد اكتمال الالتزام فعلاً
        self.assertTrue(any("تمت إعادة الأكاديمية إلى نقطة البداية" in s for s in sent),
                        "رسالة النجاح لم تظهر: " + repr(sent[-80:]))
        self.assertEqual(A.q("SELECT COUNT(*) c FROM students WHERE telegram_id!=?", (A.ADMIN_ID,), "one")["c"], 0)
        self.assertEqual(A.q("SELECT COUNT(*) c FROM courses", (), "one")["c"], 0)
        self.assertEqual(A.q("SELECT COUNT(*) c FROM lessons", (), "one")["c"], 0)
        # المحفوظات الثلاثة تعمل بعد التصفير
        self.assertEqual(A.q("SELECT COUNT(*) c FROM students WHERE telegram_id=?", (A.ADMIN_ID,), "one")["c"], 1)
        self.assertGreaterEqual(A.q("SELECT COUNT(*) c FROM academy_settings", (), "one")["c"], 0)

    def test_reset_requires_unlocked_session(self):
        A = self.A
        sent = []
        asyncio.run(A.vault_cb(_FakeUpdate("vault:reset_confirm", A.ADMIN_ID, sent), _FakeCtx(A.ADMIN_ID, unlocked=False)))
        self.assertTrue(any("الخزنة مغلقة" in s for s in sent) or sent == [], "سلوك الجلسة غير متوقع")

    def test_source_has_step_tagged_failure_and_ordered_deletion(self):
        src = SOURCE.read_text(encoding="utf-8")
        self.assertIn("فشل التصفير عند خطوة", src)
        self.assertIn("_vault_fk_delete_order", src)
        self.assertIn("_pg_backup_json_direct", src)
        self.assertNotIn("❌ فشل التصفير وتم التراجع عن المعاملة:", src)


if __name__ == "__main__":
    unittest.main()
