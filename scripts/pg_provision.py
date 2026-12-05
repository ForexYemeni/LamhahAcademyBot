#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""تهيئة قاعدة Supabase PostgreSQL لأكاديمية لمحة — آمنة وقابلة لإعادة التنفيذ.

الاستخدام:
    python scripts/pg_provision.py

المتطلبات: DATABASE_URL في بيئة التشغيل (Supabase Session Pooler).
المتغير الاختياري: ADMIN_ID (افتراضياً 6195038575).

ما تفعله:
  1) تنفيذ sql/01_schema.sql (كل الجداول + المفاتيح + الفهارس + سجل الترحيلات).
  2) تنفيذ sql/02_defaults.sql (الإعدادات الافتراضية ووسائل الدفع فقط).
  3) ضمان وجود حساب الإدارة (صف students بدور admin) دون المساس بأي بيانات موجودة.
  4) التحقق النهائي من اكتمال المخطط.

مضمونة التكرار (Idempotent): إعادة تشغيلها لا تحذف بيانات ولا تفشل بسبب عناصر موجودة.
"""
import os
import sys
from pathlib import Path

REQUIRED_TABLES = {
    "students", "courses", "lessons", "lesson_assets", "enrollments", "quizzes",
    "results", "certificates", "payment_requests", "academy_settings",
    "payment_methods", "vault_audit", "course_download_policies",
    "course_download_requests", "course_download_licenses", "course_modules",
    "lesson_progress", "favorites", "reviews", "sub_plans", "subscriptions",
    "wallet_tx", "referrals", "exams", "exam_questions", "exam_attempts",
    "exam_retake_requests",
    "finance_log", "assignments", "assignment_subs", "live_classes",
    "attendance_sessions", "attendance", "library_items", "paths",
    "path_courses", "tickets", "ticket_msgs", "admin_log", "notifications",
    "refunds", "coupons", "faqs", "competitions", "competition_entries",
    "lesson_notes", "referral_payout_methods", "academy_chat_threads",
    "academy_chat_messages", "instructor_settings", "instructor_payout_methods",
    "instructor_withdrawal_requests", "certificate_requests",
    "v12_audit_events", "schema_migrations",
}
REQUIRED_MIGRATIONS = {"12.0.0", "12.2.0", "12.3.0"}
SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def dsn():
    url = (os.getenv("DATABASE_URL") or "").strip()
    if not url:
        raise SystemExit("DATABASE_URL غير مضبوط. ضع رابط Supabase Session Pooler في متغيرات البيئة.")
    if not url.startswith(("postgres://", "postgresql://")):
        raise SystemExit("DATABASE_URL ليس رابط PostgreSQL صحيحاً.")
    return url


def run_sql(cur, sql_text: str):
    """تنفيذ ملف SQL كامل: psycopg يقبل عبارات متعددة في استدعاء واحد."""
    cur.execute(sql_text)


def ensure_admin(cur):
    admin_id = int((os.getenv("ADMIN_ID") or "6195038575").strip() or "6195038575")
    cur.execute("SELECT id, role, account_state FROM students WHERE telegram_id = %s", (admin_id,))
    row = cur.fetchone()
    if row is None:
        cur.execute(
            """INSERT INTO students(telegram_id, username, full_name, created_at, role,
                                    account_state, is_banned, lang)
               VALUES (%s, '', 'الإدارة', TO_CHAR(NOW() AT TIME ZONE 'utc', 'YYYY-MM-DD HH24:MI:SS'),
                       'admin', 'active', 0, 'ar')
               ON CONFLICT (telegram_id) DO NOTHING""",
            (admin_id,))
        print(f"  - أنشئ حساب الإدارة (telegram_id={admin_id}, role=admin)")
    else:
        # لا نعدّل هوية ولا صلاحيات حساب إداري موجود أبداً.
        print(f"  - حساب الإدارة موجود مسبقاً (id={row[0]}, role={row[1]}) — لم يُمَس")
    # ضمان الدور فقط إذا كان الصف موجوداً بدور غير إداري (مثلاً سجل قديم من نسخة سابقة)
    cur.execute(
        """UPDATE students SET role='admin'
           WHERE telegram_id = %s AND COALESCE(role,'') <> 'admin'
             AND NOT EXISTS (SELECT 1 FROM students WHERE telegram_id = %s AND role = 'admin')""",
        (admin_id, admin_id))


def main():
    import psycopg

    url = dsn()
    print("== الاتصال بقاعدة Supabase ==")
    with psycopg.connect(url, connect_timeout=25, sslmode=(os.getenv("LAMHAH_PG_SSLMODE") or "require").strip(), autocommit=False) as con:
        with con.cursor() as cur:
            cur.execute("SELECT current_database(), version()")
            db, ver = cur.fetchone()
            print(f"  - المتصل بـ: {db} ({ver.split(',')[0]})")

            cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")
            before = cur.fetchone()[0]
            print(f"  - جداول موجودة قبل التهيئة: {before}")

            print("== تنفيذ 01_schema.sql ==")
            run_sql(cur, (SQL_DIR / "01_schema.sql").read_text(encoding="utf-8"))
            con.commit()
            print("  - تم")

            print("== تنفيذ 02_defaults.sql ==")
            run_sql(cur, (SQL_DIR / "02_defaults.sql").read_text(encoding="utf-8"))
            con.commit()
            print("  - تم")

            print("== حساب الإدارة ==")
            ensure_admin(cur)
            con.commit()

            print("== التحقق النهائي ==")
            cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")
            found = {r[0] for r in cur.fetchall()}
            missing = REQUIRED_TABLES - found
            if missing:
                raise SystemExit("فشل: جداول ناقصة: " + ", ".join(sorted(missing)))
            print(f"  - الجداول: {len(found)}/{len(REQUIRED_TABLES)} مطلوبة موجودة")

            cur.execute("SELECT version FROM schema_migrations ORDER BY version")
            versions = {r[0] for r in cur.fetchall()}
            if not REQUIRED_MIGRATIONS <= versions:
                raise SystemExit("فشل: ترحيلات ناقصة: " + ", ".join(sorted(REQUIRED_MIGRATIONS - versions)))
            print(f"  - سجل الترحيلات: {sorted(versions)}")

            cur.execute("SELECT count(*) FROM information_schema.table_constraints WHERE table_schema='public' AND constraint_type='FOREIGN KEY'")
            print(f"  - المفاتيح الخارجية: {cur.fetchone()[0]}")
            cur.execute("SELECT count(*) FROM pg_indexes WHERE schemaname='public'")
            print(f"  - الفهارس: {cur.fetchone()[0]}")

            admin_id = int((os.getenv("ADMIN_ID") or "6195038575").strip() or "6195038575")
            cur.execute("SELECT telegram_id, role FROM students WHERE telegram_id = %s", (admin_id,))
            row = cur.fetchone()
            if not row or row[1] != "admin":
                raise SystemExit("فشل: حساب الإدارة غير موجود بدور admin")
            print(f"  - حساب الإدارة جاهز: telegram_id={row[0]}, role={row[1]}")

    print("\nPROVISIONING: PASSED (Idempotent — يمكن إعادة تنفيذه بأمان)")


if __name__ == "__main__":
    main()
