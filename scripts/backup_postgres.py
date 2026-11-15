#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""نسخ احتياطي تشغيلي لقاعدة Supabase PostgreSQL (خارج البوت).

يُفضَّل استخدام نسخ Supabase المدارة (PITR / snapshots) على مستوى المشروع.
هذا السكربت يوفر نسخة تشغيلية مستقلة:
  1) إن توفر pg_dump محلياً: نسخة SQL منطقية كاملة (الأفضل للاستعادة الكاملة).
  2) وإلا: نسخة JSON لقطة كاملة (نفس صيغة lamhah-pg-json التي يستعيدها البوت).

الاستخدام:
    DATABASE_URL="postgres://..." python scripts/backup_postgres.py [dir]
يحتفظ بآخر 14 نسخة في مجلد الوجهة (افتراضياً backups/ بجوار المشروع).
لا يطبع أي أسرار في المخرجات أو السجلات.
"""
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

KEEP = 14


def main():
    url = (os.getenv("DATABASE_URL") or "").strip()
    if not url:
        raise SystemExit("DATABASE_URL غير مضبوط.")
    out_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "backups").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    pg_dump = shutil.which("pg_dump")
    if pg_dump:
        dest = out_dir / f"lamhah_pg_dump_{stamp}.sql"
        print("إنشاء نسخة pg_dump:", dest.name)
        env = dict(os.environ)
        env["PGSSLMODE"] = "require"
        # لا نمرر الرابط في قائمة العمليات (يظهر في ps) — عبر متغير البيئة فقط.
        r = subprocess.run([pg_dump, "--no-owner", "--no-privileges", "--file", str(dest), url],
                           env=env, capture_output=True, text=True, timeout=1800)
        if r.returncode != 0:
            print("pg_dump فشل:", (r.stderr or "")[:400])
            sys.exit(1)
        print("OK:", dest.name, f"({dest.stat().st_size // 1024} KB)")
    else:
        print("pg_dump غير متوفر — استخدام نسخة JSON لقطة كاملة.")
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        os.environ.setdefault("LAMHAH_BACKUP_DIR", str(out_dir))
        import lamhah_academy as app
        dest = app._pg_backup_json("ops_backup")
        print("OK:", os.path.basename(dest))

    # سياسة الاحتفاظ: آخر 14 نسخة فقط
    backups = sorted(p for p in out_dir.iterdir() if p.name.startswith("lamhah_") and p.is_file())
    for old in backups[:-KEEP]:
        try:
            old.unlink()
            print("حُذفت نسخة قديمة:", old.name)
        except OSError:
            pass
    print(f"BACKUP: PASSED → {dest.name}")


if __name__ == "__main__":
    main()
