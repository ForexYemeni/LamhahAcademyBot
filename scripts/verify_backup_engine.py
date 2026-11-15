#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""اختبار محرك lamhah_backup: بناء نسخة كاملة + تحقق + استعادة تجريبية على مخطط معزول."""
import os
import sys

BASE = "/home/z/my-project/work/LAMHAH_ACADEMY_PG"
sys.path.insert(0, BASE)
if not (os.getenv("DATABASE_URL") or "").strip():
    raise SystemExit("ضبط DATABASE_URL في بيئة التشغيل قبل تشغيل هذا الفحص (لا أسرار داخل الملفات).")
os.environ["ADMIN_ID"] = "6195038575"

import lamhah_backup as bk  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {extra}" if extra else ""))


print("== 1) بناء نسخة احتياطية كاملة ==")
zip_path, report = bk.build_full_backup(
    project_root=BASE,
    backup_dir="/tmp/lamhah_bk_test",
    cert_dir="/tmp/lamhah_bk_certs",
    version="13.5.0", admin_id=6195038575)
print("  الملف:", report["name"], "|", report["size"])
check("النسخة أُنشئت", os.path.isfile(zip_path) and os.path.getsize(zip_path) > 0, report["size"])
check("التقرير يذكر عدد الملفات", report.get("files", 0) > 10, str(report.get("files")))
check("لقطة القاعدة سليمة", "لقطة كاملة" in report.get("db_status", ""), report.get("db_status", ""))
check("بلا أسرار (لم يستبعد ملفات بخطأ)", not any(".env" in n for n in report["notes"]),
      "; ".join(report["notes"]))

print("\n== 2) التحقق الشامل من ZIP ==")
ok, info = bk.verify_backup_zip(zip_path)
check("ZIP سليم بلا تلف", ok, "; ".join(info.get("errors", [])) or "كل الفحوص ناجحة")
check("الملفات الأساسية موجودة", not [e for e in info.get("errors", []) if "مفقودة" in e])
check("بصمات SHA256 مطابقة", not [e for e in info.get("errors", []) if "SHA256" in e])
check("لقطة القاعدة فيها جداول كافية", info.get("db_tables", 0) >= 50, str(info.get("db_tables")))
check("لقطة القاعدة فيها صفوف حقيقية", info.get("db_rows", 0) > 0, str(info.get("db_rows")))

print("\n== 3) ملخص المعلومات قبل الاستعادة ==")
summary = bk.backup_info_summary(zip_path)
check("الملخص يظهر الحالة", "جاهزة للاستعادة" in summary or "فاشل" in summary)

print("\n== 4) الاستعادة التجريبية على مخطط معزول (لا تلمس public) ==")
import tempfile, zipfile
extract_dir = tempfile.mkdtemp(prefix="lamhah_restore_test_")
with zipfile.ZipFile(zip_path) as zf:
    zf.extract("database/lamhah_db.json", extract_dir)
db_json = os.path.join(extract_dir, "database", "lamhah_db.json")
TEST_SCHEMA = "lamhah_restore_check"
try:
    done, res = bk.restore_db_from_json(db_json, schema=TEST_SCHEMA)
    check("الاستعادة التجريبية نجحت", done, str(res) if not done else "")
    if done:
        check(f"الجداول أعيدت في {TEST_SCHEMA}", res["tables"] >= 50, str(res["tables"]))
        check("الصفوف أعيدت", res["rows"] > 0, str(res["rows"]))
        # تحقق فعلي من البيانات داخل المخطط المعزول
        import psycopg
        with psycopg.connect(os.environ["DATABASE_URL"], sslmode="require") as con:
            with con.cursor() as cur:
                cur.execute(f"SELECT count(*) FROM {TEST_SCHEMA}.students")
                n = cur.fetchone()[0]
                check("الطلاب في المخطط المعزول", n >= 1, f"{n} طالب")
                cur.execute("SELECT count(*) FROM students WHERE telegram_id=6195038575")
                check("الإدارة الحقيقية في public لم تتأثر", cur.fetchone()[0] == 1)
                cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")
                check("جداول public ما زالت 54", cur.fetchone()[0] == 54)
finally:
    bk.drop_test_schema(TEST_SCHEMA)
    check("تنظيف المخطط المعزول", True, TEST_SCHEMA + " حُذف")

print("\n== 5) فحص حماية ZIP Slip ==")
evil = "/tmp/evil.zip"
with zipfile.ZipFile(evil, "w") as zf:
    zf.writestr("../../etc/evil.txt", "bad")
    zf.writestr("/abs/path.txt", "bad")
try:
    bk.safe_extract(evil, "/tmp/evil_extract")
    check("رفض الأرشيف الخبيث", False)
except ValueError as exc:
    check("رفض الأرشيف الخبيث (ZIP Slip)", True, str(exc)[:60])

print("\n== 6) فحص رفض نسخة ناقصة ==")
trunc = "/tmp/truncated.zip"
with zipfile.ZipFile(zip_path) as src:
    with zipfile.ZipFile(trunc, "w") as dst:
        for name in src.namelist():
            if name != "database/lamhah_db.json":
                dst.writestr(name, src.read(name))
ok2, info2 = bk.verify_backup_zip(trunc)
check("رفض نسخة بلا لقطة قاعدة", not ok2, "; ".join(info2.get("errors", []))[:80])

os.remove(evil)
os.remove(trunc)
os.remove(zip_path)
import shutil
shutil.rmtree(extract_dir, ignore_errors=True)
shutil.rmtree("/tmp/lamhah_bk_test", ignore_errors=True)

print(f"\n===== النتيجة: نجح {len(PASS)} | فشل {len(FAIL)} =====")
sys.exit(1 if FAIL else 0)
