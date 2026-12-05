#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""فحص مسبق قبل تشغيل البوت على Supabase PostgreSQL (يُستدعى من infrlo_start.sh).

يتحقق من:
  1) صلاحية الاتصال بقاعدة PostgreSQL (SSL إلزامي).
  2) اكتمال مخطط الأكاديمية (الجداول المطلوبة).
  3) اكتمال سجل الترحيلات (12.3.0).
  4) وجود صف حساب الإدارة بدور admin (دون طباعة أي أسرار).

يفشل برمز خروج غير صفري برسالة واضحة عند أي مشكلة، ولا ينشئ أي بيانات.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

REQUIRED_MIGRATION = "12.3.0"


def main() -> int:
    url = (os.getenv("DATABASE_URL") or "").strip()
    if not url:
        print("ERROR: DATABASE_URL غير مضبوط في متغيرات البيئة.")
        return 1
    admin_id = int((os.getenv("ADMIN_ID") or "6195038575").strip() or "6195038575")

    try:
        import psycopg
    except ImportError as exc:
        print("ERROR: psycopg غير مثبت (ثبّت requirements.txt):", exc)
        return 1

    try:
        with psycopg.connect(url, connect_timeout=20, sslmode=(os.getenv("LAMHAH_PG_SSLMODE") or "require").strip(), autocommit=True) as con:
            with con.cursor() as cur:
                cur.execute("SELECT current_database(), version()")
                db, ver = cur.fetchone()
                print(f"الاتصال: OK — القاعدة {db} على {ver.split(',')[0]}")

                cur.execute("SELECT table_name FROM information_schema.tables "
                            "WHERE table_schema='public' AND table_type='BASE TABLE'")
                tables = {r[0] for r in cur.fetchall()}
                required = {"students", "courses", "lessons", "enrollments", "certificates",
                            "academy_settings", "payment_requests", "exams", "exam_attempts",
                            "exam_retake_requests",
                            "subscriptions", "wallet_tx", "notifications", "admin_log",
                            "certificate_requests", "instructor_settings", "schema_migrations"}
                missing = required - tables
                if missing:
                    print("ERROR: مخطط PostgreSQL غير مكتمل — جداول ناقصة:", ", ".join(sorted(missing)))
                    print("نفّذ أولاً: python scripts/pg_provision.py")
                    return 2
                print(f"المخطط: OK — {len(tables)} جدول موجود")

                cur.execute("SELECT version FROM schema_migrations")
                versions = {r[0] for r in cur.fetchall()}
                if REQUIRED_MIGRATION not in versions:
                    print(f"ERROR: ترحيلات V12 غير مكتملة ({REQUIRED_MIGRATION} مفقود).")
                    print("نفّذ أولاً: python scripts/pg_provision.py")
                    return 3
                print("سجل الترحيلات: OK —", sorted(versions))

                cur.execute("SELECT id, role FROM students WHERE telegram_id = %s", (admin_id,))
                row = cur.fetchone()
                if not row:
                    print(f"ERROR: صف حساب الإدارة (telegram_id={admin_id}) غير موجود.")
                    print("نفّذ أولاً: python scripts/pg_provision.py (سيضيفه بأمان دون المساس بغيره)")
                    return 4
                if row[1] != "admin":
                    print(f"ERROR: صف الإدارة موجود لكن دوره '{row[1]}' وليس admin.")
                    return 5
                print(f"حساب الإدارة: OK — telegram_id={admin_id}, role=admin (id={row[0]})")

                cur.execute("SELECT count(*) FROM students")
                print(f"الطلاب المسجلون: {cur.fetchone()[0]}")

        print("PREFLIGHT: PASSED — قاعدة Supabase جاهزة لتشغيل البوت.")
        return 0
    except psycopg.OperationalError as exc:
        print("ERROR: فشل الاتصال بقاعدة PostgreSQL — تحقق من DATABASE_URL وشبكة Infrlo.")
        print("التفصيل (بلا أسرار):", str(exc).split("@")[0][:200])
        return 6
    except Exception as exc:
        print("ERROR: فحص مسبق فشل:", type(exc).__name__, str(exc)[:200])
        return 7


if __name__ == "__main__":
    sys.exit(main())
