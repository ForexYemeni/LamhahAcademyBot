import ast
import sqlite3
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "lamhah_academy.py"
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))
NODE = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == "course_progress")
NS = {}
exec(compile(ast.Module(body=[NODE], type_ignores=[]), str(SOURCE), "exec"), NS)
course_progress = NS["course_progress"]


class CourseProgressTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE lessons(id INTEGER PRIMARY KEY, course_id INTEGER,
                is_published INTEGER DEFAULT 1);
            CREATE TABLE lesson_progress(
                student_id INTEGER, lesson_id INTEGER, course_id INTEGER,
                completed_at TEXT
            );
        """)
        def query(sql, params=(), fetch="one"):
            cur = self.db.execute(sql, params)
            return cur.fetchone() if fetch == "one" else cur.fetchall()
        NS["q"] = query

    def tearDown(self):
        self.db.close()

    def test_single_lesson_complete(self):
        self.db.execute("INSERT INTO lessons VALUES(1,10,1)")
        self.db.execute("INSERT INTO lesson_progress VALUES(7,1,10,'2026-01-01')")
        self.assertEqual(course_progress(7,10), (1,1,100))

    def test_single_lesson_incomplete(self):
        self.db.execute("INSERT INTO lessons VALUES(1,10,1)")
        self.assertEqual(course_progress(7,10), (0,1,0))

    def test_multiple_lessons(self):
        self.db.executemany("INSERT INTO lessons VALUES(?,10,1)", [(1,), (2,), (3,)])
        self.db.executemany("INSERT INTO lesson_progress VALUES(7,?,10,'done')", [(1,), (2,)])
        self.assertEqual(course_progress(7,10), (2,3,66))

    def test_orphan_and_duplicate_progress_are_ignored(self):
        self.db.execute("INSERT INTO lessons VALUES(1,10,1)")
        self.db.executemany("INSERT INTO lesson_progress VALUES(7,?,10,'done')", [(1,), (1,), (999,)])
        self.assertEqual(course_progress(7,10), (1,1,100))

    def test_empty_course_is_not_complete(self):
        self.assertEqual(course_progress(7,10), (0,0,0))


if __name__ == "__main__":
    unittest.main()
