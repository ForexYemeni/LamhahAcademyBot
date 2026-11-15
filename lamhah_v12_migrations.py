# -*- coding: utf-8 -*-
"""LAMHAH Academy V12 additive schema foundation.

This module is intentionally independent from python-telegram-bot so it can be
run by the Termux installer and tested before the bot is started.
It never imports or copies records from a previous database.
"""
from __future__ import annotations
import os
import sqlite3
from datetime import datetime, timezone

MIGRATIONS = [
    ("12.0.0", """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL
        );

        -- Trainer controls are separate from student-facing profile data.
        CREATE TABLE IF NOT EXISTS instructor_settings (
            instructor_id INTEGER PRIMARY KEY,
            auto_approve_courses INTEGER NOT NULL DEFAULT 0 CHECK(auto_approve_courses IN (0,1)),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
            updated_at TEXT NOT NULL,
            FOREIGN KEY(instructor_id) REFERENCES students(id) ON DELETE RESTRICT
        );

        -- Private payout destination details. Never include these fields in
        -- public notifications or general application logs.
        CREATE TABLE IF NOT EXISTS instructor_payout_methods (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            instructor_id INTEGER NOT NULL,
            provider_name TEXT NOT NULL,
            account_holder TEXT NOT NULL,
            account_identifier TEXT NOT NULL,
            phone_number TEXT NOT NULL DEFAULT '',
            extra_details TEXT NOT NULL DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(instructor_id) REFERENCES students(id) ON DELETE RESTRICT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS ux_instructor_one_active_payout
            ON instructor_payout_methods(instructor_id) WHERE is_active=1;

        CREATE TABLE IF NOT EXISTS instructor_withdrawal_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            instructor_id INTEGER NOT NULL,
            payout_method_id INTEGER NOT NULL,
            amount_minor INTEGER NOT NULL CHECK(amount_minor > 0),
            currency_code TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending','approved','rejected','paid','cancelled')),
            instructor_note TEXT NOT NULL DEFAULT '',
            admin_note TEXT NOT NULL DEFAULT '',
            requested_at TEXT NOT NULL,
            reviewed_at TEXT,
            reviewed_by INTEGER,
            paid_at TEXT,
            FOREIGN KEY(instructor_id) REFERENCES students(id) ON DELETE RESTRICT,
            FOREIGN KEY(payout_method_id) REFERENCES instructor_payout_methods(id) ON DELETE RESTRICT
        );
        CREATE INDEX IF NOT EXISTS idx_v12_withdrawal_status
            ON instructor_withdrawal_requests(status, requested_at);
        CREATE INDEX IF NOT EXISTS idx_v12_withdrawal_instructor
            ON instructor_withdrawal_requests(instructor_id, requested_at);

        CREATE TABLE IF NOT EXISTS certificate_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL,
            instructor_id INTEGER,
            course_title_snapshot TEXT NOT NULL DEFAULT '',
            completed_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending','approved','rejected','issued')),
            requested_at TEXT NOT NULL,
            reviewed_at TEXT,
            reviewed_by INTEGER,
            rejection_reason TEXT NOT NULL DEFAULT '',
            certificate_id INTEGER,
            FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE RESTRICT,
            FOREIGN KEY(course_id) REFERENCES courses(id) ON DELETE RESTRICT,
            FOREIGN KEY(instructor_id) REFERENCES students(id) ON DELETE RESTRICT,
            FOREIGN KEY(certificate_id) REFERENCES certificates(id) ON DELETE RESTRICT
        );
        CREATE INDEX IF NOT EXISTS idx_v12_cert_requests_status
            ON certificate_requests(status, requested_at);
        CREATE INDEX IF NOT EXISTS idx_v12_cert_requests_instructor
            ON certificate_requests(instructor_id, status);
        CREATE UNIQUE INDEX IF NOT EXISTS ux_v12_one_pending_certificate_request
            ON certificate_requests(student_id, course_id) WHERE status='pending';
        CREATE UNIQUE INDEX IF NOT EXISTS ux_v12_one_issued_certificate_request
            ON certificate_requests(student_id, course_id) WHERE status='issued';

        CREATE TABLE IF NOT EXISTS v12_audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_telegram_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL DEFAULT '',
            entity_id INTEGER,
            result TEXT NOT NULL DEFAULT 'success'
                CHECK(result IN ('success','denied','failure')),
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_v12_audit_actor_time
            ON v12_audit_events(actor_telegram_id, created_at);

        -- These settings are configuration only; no user/business records are seeded.
        INSERT OR IGNORE INTO academy_settings(setting_key,setting_value)
            VALUES('v12_auto_approve_certificates','0');
        INSERT OR IGNORE INTO academy_settings(setting_key,setting_value)
            VALUES('v12_database_generation','fresh');
    """),
    ("12.2.0", """
        CREATE INDEX IF NOT EXISTS idx_progress_completed
            ON lesson_progress(student_id,course_id,completed_at);
    """),
]


def apply_migrations(db_path: str) -> list[str]:
    db_path = os.path.abspath(os.path.expanduser(db_path))
    parent = os.path.dirname(db_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    con = sqlite3.connect(db_path, timeout=60)
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=60000")
        con.execute("PRAGMA journal_mode=WAL")
        # Core schema is initialized by the legacy application setup first.
        required = {"students", "courses", "certificates", "academy_settings"}
        present = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = required - present
        if missing:
            raise RuntimeError("Core schema is missing; run application setup first: " + ", ".join(sorted(missing)))
        con.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)""")
        applied_now = []
        # V12.2 additive field: safe for an existing V12 database and its records.
        progress_cols = {r[1] for r in con.execute("PRAGMA table_info(lesson_progress)")}
        if "completed_at" not in progress_cols:
            con.execute("ALTER TABLE lesson_progress ADD COLUMN completed_at TEXT DEFAULT NULL")
            con.commit()
        for version, sql in MIGRATIONS:
            if con.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,)).fetchone():
                continue
            con.executescript("BEGIN IMMEDIATE;\n" + sql + "\nCOMMIT;")
            stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
            con.execute("INSERT INTO schema_migrations(version,applied_at) VALUES(?,?)", (version, stamp))
            con.commit()
            applied_now.append(version)
        # V12.3 fixes certificate requests: the workflow stores an optional
        # final-exam grade. Run after base migrations so fresh databases are
        # covered too. This is additive and preserves every existing request.
        cert_req_tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "certificate_requests" in cert_req_tables:
            cert_req_cols = {r[1] for r in con.execute("PRAGMA table_info(certificate_requests)")}
            if "grade" not in cert_req_cols:
                con.execute("ALTER TABLE certificate_requests ADD COLUMN grade REAL")
                con.commit()
        if not con.execute("SELECT 1 FROM schema_migrations WHERE version='12.3.0'").fetchone():
            stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
            con.execute("INSERT INTO schema_migrations(version,applied_at) VALUES('12.3.0',?)", (stamp,))
            con.commit()
            applied_now.append("12.3.0")
        check = con.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            raise sqlite3.DatabaseError("integrity_check failed: " + str(check))
        fk_errors = con.execute("PRAGMA foreign_key_check").fetchall()
        if fk_errors:
            raise sqlite3.DatabaseError("foreign_key_check failed: " + repr(fk_errors[:5]))
        return applied_now
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Apply LAMHAH V12 database migrations")
    parser.add_argument("database", help="SQLite database path")
    args = parser.parse_args()
    done = apply_migrations(args.database)
    print("Applied:", ", ".join(done) if done else "already up to date")
    print("Integrity: ok")
