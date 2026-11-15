import sqlite3
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from lamhah_v12_migrations import apply_migrations


class CertificateRequestMigrationTests(unittest.TestCase):
    def test_adds_grade_without_losing_existing_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'academy.db'
            con = sqlite3.connect(db)
            con.executescript('''
                CREATE TABLE students(id INTEGER PRIMARY KEY);
                CREATE TABLE courses(id INTEGER PRIMARY KEY);
                CREATE TABLE certificates(id INTEGER PRIMARY KEY);
                CREATE TABLE academy_settings(setting_key TEXT PRIMARY KEY, setting_value TEXT);
                CREATE TABLE lesson_progress(id INTEGER PRIMARY KEY, student_id INTEGER, course_id INTEGER, lesson_id INTEGER);
                CREATE TABLE certificate_requests(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id INTEGER NOT NULL,
                    course_id INTEGER NOT NULL,
                    instructor_id INTEGER,
                    course_title_snapshot TEXT NOT NULL DEFAULT '',
                    completed_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    requested_at TEXT NOT NULL,
                    reviewed_at TEXT,
                    reviewed_by INTEGER,
                    rejection_reason TEXT NOT NULL DEFAULT '',
                    certificate_id INTEGER
                );
                INSERT INTO students(id) VALUES(1);
                INSERT INTO courses(id) VALUES(1);
                INSERT INTO certificate_requests(student_id,course_id,completed_at,requested_at)
                VALUES(1,1,'2026-01-01','2026-01-01');
            ''')
            con.commit(); con.close()
            applied = apply_migrations(str(db))
            con = sqlite3.connect(db)
            cols = {r[1] for r in con.execute('PRAGMA table_info(certificate_requests)')}
            count = con.execute('SELECT COUNT(*) FROM certificate_requests').fetchone()[0]
            con.execute("UPDATE certificate_requests SET status='rejected' WHERE id=1")
            con.execute('''INSERT INTO certificate_requests(student_id,course_id,course_title_snapshot,grade,completed_at,requested_at)
                            VALUES(1,1,'Course',95,'2026-01-02','2026-01-02')''')
            con.commit()
            con.close()
            self.assertIn('grade', cols)
            self.assertEqual(count, 1)
            self.assertIn('12.3.0', applied)

    def test_migration_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'academy.db'
            con = sqlite3.connect(db)
            con.executescript('''
                CREATE TABLE students(id INTEGER PRIMARY KEY);
                CREATE TABLE courses(id INTEGER PRIMARY KEY);
                CREATE TABLE certificates(id INTEGER PRIMARY KEY);
                CREATE TABLE academy_settings(setting_key TEXT PRIMARY KEY, setting_value TEXT);
                CREATE TABLE lesson_progress(id INTEGER PRIMARY KEY, student_id INTEGER, course_id INTEGER, lesson_id INTEGER);
            ''')
            con.commit(); con.close()
            apply_migrations(str(db))
            con = sqlite3.connect(db)
            cols = {r[1] for r in con.execute('PRAGMA table_info(certificate_requests)')}
            con.close()
            self.assertIn('grade', cols)
            self.assertEqual(apply_migrations(str(db)), [])


if __name__ == '__main__':
    unittest.main()
