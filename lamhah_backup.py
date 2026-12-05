# -*- coding: utf-8 -*-
"""lamhah_backup — نظام النسخ الاحتياطي الكامل والاستعادة الآمنة من داخل البوت.

النسخة الكاملة (ZIP واحد) تحتوي:
  project/   ملفات المشروع البرمجية (py/sh/md/sql/txt + fonts + assets + إعدادات غير سرية)
  database/  lamhah_db.json — لقطة كاملة لقاعدة PostgreSQL (كل الجداول وصفوفها)
  media/     الشهادات PDF والمحتوى المحلي المولد
  config/    .env.example + requirements.txt (بلا أي أسرار)
  manifest.json   بيانات النسخة: الإصدار، الوقت، إحصاءات القاعدة، قائمة الملفات وأحجامها
  checksums.sha256 بصمة SHA256 لكل ملف داخل الأرشيف
  BACKUP_INFO.txt تقرير عربي مقروء

الأمان:
  * لا تُضمَّن الأسرار إطلاقاً (.env وBOT_TOKEN وكلمات المرور مستثناة).
  * verify_backup_zip: فحص ZIP + مطابقة SHA256 + وجود ملفات أساسية + سلامة لقطة القاعدة.
  * safe_extract: حماية ZIP Slip / Path Traversal /Symlinks / حدود حجم وعدد.
  * restore: لا DELETE على القاعدة الحية إلا بعد فحص + نسخة أمان + تأكيد مزدوج،
    وتنفيذ ذرّي داخل معاملة واحدة، مع استعادة تجريبية إلى مخطط معزول أولاً.
  * استعادة الملفات: دمج دون حذف، مع نسخة rollback للملفات المستبدلة وفحص py_compile.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import zipfile
from datetime import datetime

log = logging.getLogger("lamhah.backup")

MAX_UPLOAD_BYTES = 200 * 1024 * 1024        # حد رفع ملف الاستعادة
MAX_EXTRACT_TOTAL = 512 * 1024 * 1024       # حد إجمالي فك الضغط
MAX_EXTRACT_FILES = 5000
TELEGRAM_DOC_LIMIT = 45 * 1024 * 1024       # نرسل أجزاء تحت حد تيليجرام الآمن

PROJECT_EXTS = {".py", ".sh", ".md", ".txt", ".sql", ".json", ".jpg", ".jpeg",
                ".png", ".ttf", ".otf", ".pdf", ".csv", ".cfg"}
PROJECT_BASENAMES = {".gitignore", ".env.example", "requirements.txt"}
PROJECT_SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", "data", "backups",
                     "logs", "certs", ".venv", "venv", "node_modules"}
SECRET_PATTERNS = (re.compile(r"BOT_TOKEN\s*="), re.compile(r"DATABASE_URL\s*=\s*postgres"),
                   re.compile(r"(?i)password\s*=\s*['\"].+['\"]"))

REQUIRED_ENTRIES = (
    "manifest.json", "checksums.sha256", "BACKUP_INFO.txt",
    "database/lamhah_db.json", "project/lamhah_academy.py", "project/lamhah_pg.py",
    "project/sql/01_schema.sql", "project/requirements.txt",
)
REQUIRED_DB_TABLES = {"students", "courses", "lessons", "enrollments", "certificates",
                      "academy_settings", "schema_migrations"}


def _now_stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d_%H%M%S")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 512), b""):
            h.update(chunk)
    return h.hexdigest()


# =====================================================================
# تصدير قاعدة البيانات (لقطة JSON مستقلة عن الوحدة الرئيسية)
# =====================================================================
def export_db_json(out_path: str) -> dict:
    """تصدير كل جداول PostgreSQL إلى JSON (لقطة متسقة داخل معاملة قراءة)."""
    import lamhah_pg  # استيراد متأخر لتفادي الدوران
    con = lamhah_pg.Connection()
    try:
        cur = con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='public' AND table_type='BASE TABLE' "
            "AND table_name NOT LIKE 'pg\\_%' ORDER BY table_name")
        tables = [r["table_name"] for r in cur.fetchall()]
        payload = {"format": "lamhah-pg-json", "kind": "full_backup",
                   "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                   "tables": {}}
        for t in tables:
            cur = con.execute(f'SELECT * FROM "{t}"')
            cols = [d.name for d in cur.description]
            rows = []
            for row in cur.fetchall():
                values = row.values() if isinstance(row, dict) else row
                rows.append([_jsonable(v) for v in values])
            payload["tables"][t] = {"columns": cols, "rows": rows}
    finally:
        con.close()
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, out_path)
    return {t: len(spec["rows"]) for t, spec in payload["tables"].items()}


def _jsonable(v):
    import base64
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if isinstance(v, (bytes, memoryview, bytearray)):
        return {"__b64__": base64.b64encode(bytes(v)).decode("ascii")}
    try:
        import decimal
        if isinstance(v, decimal.Decimal):
            return float(v)
    except ImportError:
        pass
    return v


# =====================================================================
# بناء النسخة الكاملة
# =====================================================================
def _collect_project_files(root: str):
    """جمع ملفات المشروع الآمنة (بلا أسرار ولا مخلفات تشغيل)."""
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in PROJECT_SKIP_DIRS]
        for name in filenames:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            ext = os.path.splitext(name)[1].lower()
            if ext not in PROJECT_EXTS and name not in PROJECT_BASENAMES:
                continue
            if name == ".env" or name.endswith(".env"):
                continue  # الأسرار لا تدخل النسخة أبداً
            if name.endswith(".example"):
                continue  # ملفات القوالب النموذجية مسموحة بالأسماء فقط
            files.append((path, rel))
    return files


def _scan_secrets(path: str) -> bool:
    """فحص سريع: هل يحتوي الملف نمط سر حقيقي؟"""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            text = f.read(200000)
    except OSError:
        return False
    for pat in SECRET_PATTERNS:
        m = pat.search(text)
        if m:
            # .env.example المتوقع أن يحتوي أسماء متغيرات فقط — قيم placeholder تُقبل
            if "<" in text[m.start():m.start() + 160] or "رمز" in text[m.start():m.start() + 160]:
                continue
            return True
    return False


def build_full_backup(project_root: str, backup_dir: str, cert_dir: str = "",
                      version: str = "", admin_id: int = 0) -> tuple:
    """بناء نسخة ZIP كاملة + تقرير. يرجع (zip_path, report_dict)."""
    os.makedirs(backup_dir, exist_ok=True)
    stamp = _now_stamp()
    workdir = tempfile.mkdtemp(prefix="lamhah_bkp_")
    report = {"created": stamp.replace("_", " "), "notes": [], "verified": False}
    try:
        proj_dir = os.path.join(workdir, "project")
        db_dir = os.path.join(workdir, "database")
        media_dir = os.path.join(workdir, "media")
        cfg_dir = os.path.join(workdir, "config")
        for d in (proj_dir, db_dir, media_dir, cfg_dir):
            os.makedirs(d, exist_ok=True)

        # 1) ملفات المشروع
        files = _collect_project_files(project_root)
        secret_hits = []
        for path, rel in files:
            if _scan_secrets(path):
                secret_hits.append(rel)
                continue
            dest = os.path.join(proj_dir, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(path, dest)
        report["files"] = len(files) - len(secret_hits)
        if secret_hits:
            report["notes"].append("استُبعدت ملفات فيها أنماط أسرار: " + ", ".join(secret_hits))

        # 2) قاعدة البيانات
        db_path = os.path.join(db_dir, "lamhah_db.json")
        try:
            counts = export_db_json(db_path)
            report["db_status"] = f"لقطة كاملة — {len(counts)} جدول، {sum(counts.values())} صف"
            report["db_counts"] = counts
        except Exception as exc:
            log.exception("فشل تصدير قاعدة البيانات")
            report["db_status"] = f"فشل: {exc}"
            report["notes"].append("❌ فشل تصدير القاعدة — النسخة غير مكتملة وستفشل في التحقق.")
        # نسخة من ملفات SQL أيضاً
        sql_dir = os.path.join(project_root, "sql")
        if os.path.isdir(sql_dir):
            for name in os.listdir(sql_dir):
                if name.endswith(".sql"):
                    shutil.copy2(os.path.join(sql_dir, name), os.path.join(db_dir, name))

        # 3) الوسائط المحلية (شهادات PDF)
        media_files = 0
        if cert_dir and os.path.isdir(cert_dir):
            for name in os.listdir(cert_dir):
                p = os.path.join(cert_dir, name)
                if os.path.isfile(p) and name.lower().endswith(".pdf"):
                    shutil.copy2(p, os.path.join(media_dir, name))
                    media_files += 1
        report["media"] = f"{media_files} شهادة PDF"

        # 4) الإعدادات النموذجية
        for name in (".env.example", "requirements.txt"):
            src = os.path.join(project_root, name)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(cfg_dir, name))

        # 5) manifest.json
        manifest = {
            "format": "lamhah-full-backup", "version": version,
            "created_at": report["created"], "admin_id_on_record": admin_id,
            "db": {"tables": report.get("db_counts", {}), "status": report.get("db_status", "")},
            "files": report.get("files", 0), "media_pdfs": media_files,
            "notes": report["notes"],
        }
        with open(os.path.join(workdir, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=1)

        # 6) BACKUP_INFO.txt (عربي مقروء)
        info = [
            "نسخة احتياطية كاملة — أكاديمية لمحة",
            f"الإصدار: {version or '—'}",
            f"وقت الإنشاء: {report['created']}",
            f"ملفات المشروع: {report.get('files', 0)}",
            f"قاعدة البيانات: {report.get('db_status', '—')}",
            f"الوسائط: {report['media']}",
            "الأسرار: غير مضمنة (BOT_TOKEN وبيانات الاتصال من متغيرات بيئة الاستضافة).",
            "الاستعادة: من داخل البوت → لوحة الإدارة → النظام والأمان → النسخ الاحتياطي والاستعادة.",
        ]
        with open(os.path.join(workdir, "BACKUP_INFO.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(info) + "\n")

        # 7) checksums.sha256
        hashes = []
        for dirpath, _, filenames in os.walk(workdir):
            for name in sorted(filenames):
                if name == "checksums.sha256":
                    continue
                p = os.path.join(dirpath, name)
                rel = os.path.relpath(p, workdir).replace(os.sep, "/")
                hashes.append(f"{_sha256(p)}  {rel}")
        with open(os.path.join(workdir, "checksums.sha256"), "w", encoding="utf-8") as f:
            f.write("\n".join(hashes) + "\n")

        # 8) التغليف
        os.makedirs(backup_dir, exist_ok=True)
        zip_path = os.path.join(backup_dir, f"LAMHAH_FULL_BACKUP_{stamp}.zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for dirpath, _, filenames in os.walk(workdir):
                for name in sorted(filenames):
                    p = os.path.join(dirpath, name)
                    zf.write(p, os.path.relpath(p, workdir).replace(os.sep, "/"))

        # 9) التحقق الداخلي قبل الإعلان عن النجاح
        ok, vinfo = verify_backup_zip(zip_path)
        report["verified"] = ok
        report["size"] = f"{os.path.getsize(zip_path) / (1024 * 1024):.2f} MB"
        report["name"] = os.path.basename(zip_path)
        if not ok:
            report["notes"].append("❌ فشل التحقق النهائي: " + "; ".join(vinfo.get("errors", [])))
        return zip_path, report
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# =====================================================================
# التحقق من النسخة
# =====================================================================
def verify_backup_zip(zip_path: str) -> tuple:
    """فحص شامل: سلامة ZIP + الملفات الأساسية + SHA256 + سلامة لقطة القاعدة."""
    errors = []
    info = {"errors": errors}
    try:
        size = os.path.getsize(zip_path)
    except OSError as exc:
        return False, {"errors": [f"الملف غير مقروء: {exc}"]}
    info["size"] = size
    if size <= 0:
        return False, {"errors": ["الملف فارغ"]}
    try:
        with zipfile.ZipFile(zip_path) as zf:
            bad = zf.testzip()
            if bad is not None:
                errors.append(f"ملف تالف داخل الأرشيف: {bad}")
            names = set(zf.namelist())
            missing = [e for e in REQUIRED_ENTRIES if e not in names]
            if missing:
                errors.append("ملفات أساسية مفقودة: " + ", ".join(missing))
            # مطابقة checksums
            mismatch = []
            if "checksums.sha256" in names:
                for line in zf.read("checksums.sha256").decode("utf-8", "replace").splitlines():
                    if not line.strip():
                        continue
                    h, _, rel = line.partition("  ")
                    if rel in names and not rel.startswith(("database/", "media/", "config/")):
                        actual = hashlib.sha256(zf.read(rel)).hexdigest()
                        if actual != h.strip():
                            mismatch.append(rel)
                    elif rel in names:
                        actual = hashlib.sha256(zf.read(rel)).hexdigest()
                        if actual != h.strip():
                            mismatch.append(rel)
            if mismatch:
                errors.append("بصمات SHA256 غير مطابقة: " + ", ".join(mismatch[:6]))
            # manifest
            if "manifest.json" in names:
                try:
                    man = json.loads(zf.read("manifest.json").decode("utf-8"))
                    info["manifest"] = man
                except Exception as exc:
                    errors.append(f"manifest.json غير صالح: {exc}")
            # سلامة لقطة القاعدة
            if "database/lamhah_db.json" in names:
                try:
                    payload = json.loads(zf.read("database/lamhah_db.json").decode("utf-8"))
                    tables = payload.get("tables") or {}
                    info["db_tables"] = len(tables)
                    info["db_rows"] = sum(len(s.get("rows") or []) for s in tables.values())
                    if payload.get("format") != "lamhah-pg-json":
                        errors.append("لقطة القاعدة ليست بصيغة lamhah-pg-json")
                    if len(tables) < 5:
                        errors.append(f"لقطة القاعدة ناقصة ({len(tables)} جداول فقط)")
                    miss_t = REQUIRED_DB_TABLES - set(tables)
                    if miss_t:
                        errors.append("جداول ناقصة في اللقطة: " + ", ".join(sorted(miss_t)))
                    if not payload["tables"].get("students", {}).get("rows"):
                        errors.append("لقطة القاعدة بلا مستخدمين (قاعدة فارغة؟)")
                except Exception as exc:
                    errors.append(f"لقطة القاعدة غير صالحة: {exc}")
        info["ok"] = not errors
        return (not errors), info
    except zipfile.BadZipFile:
        errors.append("الملف ليس ZIP سليماً")
        return False, info


def backup_info_summary(zip_path: str) -> str:
    """ملخص عربي لمعلومات النسخة قبل الاستعادة."""
    ok, info = verify_backup_zip(zip_path)
    man = info.get("manifest") or {}
    lines = [
        f"📦 الملف: <code>{esc_p(os.path.basename(zip_path))}</code>",
        f"⚖ الحجم: {info.get('size', 0) / (1024 * 1024):.2f} MB",
        f"🕐 وقت الإنشاء: {esc_p(man.get('created_at', '—'))}",
        f"🏷 إصدار النسخة: {esc_p(man.get('version', '—'))}",
        f"🗄 القاعدة: {info.get('db_tables', 0)} جدول · {info.get('db_rows', 0)} صف",
        f"🗂 ملفات المشروع: {man.get('files', 0)}",
        f"🖼 شهادات PDF: {man.get('media_pdfs', 0)}",
        "",
        ("✅ الفحص الشامل: سليم — جاهزة للاستعادة" if ok
         else "❌ الفحص الشامل: فاشل —\n" + "\n".join("• " + e for e in info.get("errors", []))),
    ]
    return "\n".join(lines)


def esc_p(text) -> str:
    from html import escape
    return escape(str(text or ""))


# =====================================================================
# الاستخراج الآمن (حماية ZIP Slip / Path Traversal)
# =====================================================================
def safe_extract(zip_path: str, dest_root: str) -> list:
    """فك ضغط محمي: يرفض المسارات الخارجة، الروابط الرمزية، والحدود المتجاوزة."""
    names = []
    total = 0
    with zipfile.ZipFile(zip_path) as zf:
        for zi in zf.infolist():
            name = zi.filename
            if name.endswith("/"):
                continue
            norm = os.path.normpath(name.replace("\\", "/"))
            if os.path.isabs(norm) or norm.startswith("..") or "/../" in norm + "/":
                raise ValueError(f"مسار خطير داخل الأرشيف: {name}")
            if zi.is_dir():
                continue
            # Windows-style drives and absolute separators
            if re.match(r"^[A-Za-z]:", norm) or norm.startswith("/"):
                raise ValueError(f"مسار مطلق داخل الأرشيف: {name}")
            total += zi.file_size
            names.append(zi)
        if total > MAX_EXTRACT_TOTAL:
            raise ValueError("حجم محتوى الأرشيف يتجاوز الحد الآمن")
        if len(names) > MAX_EXTRACT_FILES:
            raise ValueError("عدد الملفات يتجاوز الحد الآمن")
        for zi in names:
            target = os.path.join(dest_root, zi.filename.replace("\\", "/"))
            target = os.path.normpath(target)
            if not os.path.abspath(target).startswith(os.path.abspath(dest_root) + os.sep):
                raise ValueError(f"مسار خارج مجلد الاستخراج: {zi.filename}")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(zi) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
    return [zi.filename for zi in names]


# =====================================================================
# استعادة قاعدة البيانات (ذرّية + دعم مخطط معزول للاختبار)
# =====================================================================
def restore_db_from_json(db_json_path: str, schema: str = "public",
                         drop_schema_first: bool = False) -> tuple:
    """استعادة لقطة القاعدة داخل معاملة واحدة.
    schema='public' → القاعدة الحية (بعد نسخة الأمان والتأكيد).
    schema آخر → بيئة اختبار معزولة (استعادة تجريبية)."""
    import psycopg
    url = (os.getenv("DATABASE_URL") or "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL غير مضبوط")
    with open(db_json_path, "r", encoding="utf-8") as f:
        payload = json.load(f)
    if payload.get("format") != "lamhah-pg-json":
        return False, "الملف ليس لقطة lamhah-pg-json"
    tables = payload.get("tables") or {}
    if len(tables) < 5:
        return False, "اللقطة ناقصة (جداول قليلة جداً)"

    q = lambda ident: '"' + ident.replace('"', '""') + '"'
    sq = f"{q(schema)}."
    with psycopg.connect(url, connect_timeout=25, sslmode="require", autocommit=False) as con:
        with con.cursor() as cur:
            if schema != "public":
                if drop_schema_first:
                    cur.execute(f"DROP SCHEMA IF EXISTS {q(schema)} CASCADE")
                cur.execute(f"CREATE SCHEMA IF NOT EXISTS {q(schema)}")
                # بناء الجداول داخل المخطط المعزول من sql/01_schema.sql
                sql_file = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        "sql", "01_schema.sql")
                if os.path.isfile(sql_file):
                    sql_text = open(sql_file, encoding="utf-8").read()
                    # نُزيل BEGIN/COMMIT لأننا ندير المعاملة يدوياً
                    sql_text = re.sub(r"^\s*(BEGIN|COMMIT)\s*;\s*$", "",
                                      sql_text, flags=re.I | re.M)
                    sql_text = sql_text.replace("CREATE TABLE IF NOT EXISTS ",
                                                f"CREATE TABLE IF NOT EXISTS {sq}")
                    sql_text = sql_text.replace("ALTER TABLE ", f"ALTER TABLE {sq}")
                    sql_text = sql_text.replace("nspname = 'public'", f"nspname = '{schema}'")
                    # الفهارس تتبع search_path — لا يمكن تأهيل اسمها بالمخطط
                    cur.execute(f"SET search_path TO {q(schema)}, public")
                    cur.execute(sql_text)
                    con.commit()
            # حذف المحتوى الحالي داخل المخطط ثم إعادة الإدراج (ذرّي)
            cur.execute("SET CONSTRAINTS ALL DEFERRED")
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema=%s AND table_type='BASE TABLE'", (schema,))
            live_tables = {r[0] for r in cur.fetchall()}
            unknown = set(tables) - live_tables
            if unknown and schema == "public":
                raise RuntimeError("المخطط لا يطابق اللقطة: " + ", ".join(sorted(unknown)))
            # حذف بترتيب آمن محسوب من قيود القاعدة نفسها (الأبناء قبل الآباء):
            # نفس علاج التصفير الجذري — المخططات المزوّدة بقيود فورية غير قابلة للتأجيل
            # كانت تفشل في منتصف الحذف بترتيب أبجدي.
            def _fk_safe_order(tset):
                deps = {t: set() for t in tset}
                try:
                    cur.execute(
                        "SELECT tc.table_name AS child, ccu.table_name AS parent "
                        "FROM information_schema.table_constraints tc "
                        "JOIN information_schema.constraint_column_usage ccu "
                        "ON ccu.constraint_name=tc.constraint_name AND ccu.constraint_schema=tc.constraint_schema "
                        "WHERE tc.constraint_type='FOREIGN KEY' AND tc.constraint_schema=%s",
                        (schema,))
                    for row in cur.fetchall():
                        child, parent = row[0], row[1]
                        if child in deps and parent in deps and child != parent:
                            deps[child].add(parent)
                except Exception:
                    pass
                order, done, remaining = [], set(), list(tset)
                while remaining:
                    ready = [t for t in remaining if not (deps[t] - done)]
                    if not ready:
                        order.extend(remaining)
                        break
                    order.extend(ready)
                    done.update(ready)
                    remaining = [t for t in remaining if t not in done]
                return order

            # V14.8.0 — الاستعادة تمحو جداول النسخة فقط: كانت تحذف كل الجداول
            # الحية في المخطط ثم تعيد إدخال ما في الملف فقط، فتُدَمّر جداول
            # أحدث المخطط داخل المعاملة الذرّية نفسها (بيانات حية تُفقد للأبد).
            # الجداول الحية الزائدة تبقى كما هي، وإن كانت مرتبطة بجداول النسخة
            # بمفاتيح أجنبية نرفض الاستعادة برسالة واضحة حمايةً من صفوف يتيمة.
            target_tables = set(tables)
            extra_tables = live_tables - target_tables
            if extra_tables and schema == "public":
                cur.execute(
                    "SELECT tc.table_name AS child, ccu.table_name AS parent "
                    "FROM information_schema.table_constraints tc "
                    "JOIN information_schema.constraint_column_usage ccu "
                    "ON ccu.constraint_name=tc.constraint_name AND ccu.constraint_schema=tc.constraint_schema "
                    "WHERE tc.constraint_type='FOREIGN KEY' AND tc.constraint_schema=%s", (schema,))
                blocking = set()
                for row in cur.fetchall():
                    child, parent = row[0], row[1]
                    if child in extra_tables and parent in target_tables:
                        blocking.add(f"{child} ← {parent}")
                if blocking:
                    raise RuntimeError(
                        "النسخة أقدم من المخطط الحالي: جداول إضافية ("
                        + ", ".join(sorted(extra_tables)) + ") مرتبطة بجداول النسخة ("
                        + ", ".join(sorted(blocking)) + ") — استخدم نسخة بنفس إصدار المخطط لحماية البيانات")
            for t in _fk_safe_order(live_tables & target_tables):
                cur.execute(f"DELETE FROM {sq}{q(t)}")
            raw = con.cursor()
            for t, spec in tables.items():
                cols = spec.get("columns") or []
                rows = spec.get("rows") or []
                if not cols:
                    continue
                col_sql = ", ".join(q(c) for c in cols)
                ph = ", ".join(["%s"] * len(cols))
                raw.executemany(f"INSERT INTO {sq}{q(t)} ({col_sql}) VALUES ({ph})",
                                [tuple(r) for r in rows])
            for t in sorted(tables):
                cur.execute(
                    "SELECT 1 FROM information_schema.columns WHERE table_schema=%s "
                    "AND table_name=%s AND column_name='id' AND "
                    "(is_identity='YES' OR column_default LIKE 'nextval%%')", (schema, t))
                if cur.fetchone():
                    cur.execute(f"SELECT setval(pg_get_serial_sequence(%s, %s), "
                                f"GREATEST((SELECT COALESCE(MAX(id),1) FROM {sq}{q(t)}), 1), true)",
                                (f"{schema}.{t}" if schema != "public" else t, "id"))
        con.commit()
    return True, {"schema": schema, "tables": len(tables),
                  "rows": sum(len(s.get("rows") or []) for s in tables.values())}


def drop_test_schema(schema: str):
    import psycopg
    url = (os.getenv("DATABASE_URL") or "").strip()
    with psycopg.connect(url, connect_timeout=25, sslmode="require", autocommit=True) as con:
        with con.cursor() as cur:
            cur.execute('DROP SCHEMA IF EXISTS %s CASCADE' % ('"' + schema.replace('"', '""') + '"',))


# =====================================================================
# استعادة الملفات (دمج آمن + rollback + فحص بناء)
# =====================================================================
RESTORE_CODE_EXTS = {".py", ".sh"}
RESTORE_ASSET_EXTS = {".md", ".txt", ".sql", ".json", ".jpg", ".jpeg", ".png",
                      ".ttf", ".otf", ".pdf", ".csv", ".cfg"}
RESTORE_BASENAMES = {".gitignore", ".env.example", "requirements.txt"}
NEVER_RESTORE = {".env", "bot.env"}


def restore_project_files(extract_root: str, project_root: str, cert_dir: str,
                          include_code: bool = True) -> dict:
    """استعادة ملفات المشروع من مجلد الاستخراج المعزول:
    دمج (بدون حذف ما ليس في النسخة) + نسخة rollback للملفات المستبدلة + فحص py_compile."""
    result = {"copied": 0, "skipped": 0, "replaced": 0, "broken": [], "rollback_dir": ""}
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_root = os.path.join(project_root, "backups", f"restore_rollback_{ts}")
    changed = []

    def _copy(rel_src, dest, is_code):
        if os.path.basename(dest) in NEVER_RESTORE:
            result["skipped"] += 1
            return
        if is_code and not include_code:
            result["skipped"] += 1
            return
        if os.path.exists(dest):
            os.makedirs(backup_root, exist_ok=True)
            rel_dir = os.path.dirname(rel_src)
            rb_dir = os.path.join(backup_root, rel_dir)
            os.makedirs(rb_dir, exist_ok=True)
            shutil.copy2(dest, os.path.join(rb_dir, os.path.basename(dest)))
            result["replaced"] += 1
            changed.append(dest)
        os.makedirs(os.path.dirname(dest) or dest, exist_ok=True)
        shutil.copy2(os.path.join(extract_root, "project", rel_src), dest)
        result["copied"] += 1

    proj_src = os.path.join(extract_root, "project")
    if os.path.isdir(proj_src):
        for dirpath, dirnames, filenames in os.walk(proj_src):
            dirnames[:] = [d for d in dirnames if d not in PROJECT_SKIP_DIRS]
            for name in filenames:
                rel = os.path.relpath(os.path.join(dirpath, name), proj_src)
                ext = os.path.splitext(name)[1].lower()
                is_code = ext in RESTORE_CODE_EXTS
                if ext not in RESTORE_ASSET_EXTS and name not in RESTORE_BASENAMES and not is_code:
                    result["skipped"] += 1
                    continue
                _copy(rel.replace(os.sep, "/"), os.path.join(project_root, rel), is_code)
    # الوسائط (شهادات)
    media_src = os.path.join(extract_root, "media")
    if cert_dir and os.path.isdir(media_src):
        os.makedirs(cert_dir, exist_ok=True)
        for name in os.listdir(media_src):
            shutil.copy2(os.path.join(media_src, name), os.path.join(cert_dir, name))
            result["copied"] += 1

    # فحص بناء ملفات بايثون المستبدلة؛ عند الخلل نعيد النسخة الأصلية فوراً
    for path in [p for p in changed if p.endswith(".py")]:
        try:
            import py_compile
            py_compile.compile(path, doraise=True)
        except Exception as exc:
            result["broken"].append(os.path.basename(path) + f": {exc}")
    if result["broken"] and changed:
        for path in changed:
            rb = os.path.join(backup_root, os.path.relpath(path, project_root))
            if os.path.isfile(rb):
                shutil.copy2(rb, path)
        result["reverted"] = True
    result["rollback_dir"] = os.path.relpath(backup_root, project_root) if result["replaced"] else ""
    return result


# =====================================================================
# تقسيم الملفات الكبيرة
# =====================================================================
def split_for_telegram(zip_path: str, backup_dir: str) -> list:
    """تقسيم ZIP أكبر من حد تيليجرام إلى أجزاء ثنائية مع دليل إعادة التجميع."""
    size = os.path.getsize(zip_path)
    if size <= TELEGRAM_DOC_LIMIT:
        return [zip_path]
    chunk = 40 * 1024 * 1024
    base = zip_path[:-4]
    parts = []
    with open(zip_path, "rb") as f:
        i = 1
        while True:
            block = f.read(chunk)
            if not block:
                break
            part = f"{base}.part{i:02d}"
            with open(part, "wb") as out:
                out.write(block)
            parts.append(part)
            i += 1
    if len(parts) == 1:
        return [zip_path]
    howto = os.path.join(backup_dir, f"LAMHAH_REJOIN_{_now_stamp()}.txt")
    with open(howto, "w", encoding="utf-8") as f:
        f.write("لإعادة تجميع النسخة على جهازك:\n"
                f"  cat {' '.join(os.path.basename(p) for p in parts)} > {os.path.basename(zip_path)}\n"
                "ثم تحقق من الأرشيف قبل الاستخدام.\n")
    return parts


def cleanup_temp(project_root: str):
    """تنظيف مجلدات العمل المؤقتة دون المساس بالنسخ النهائية."""
    base = tempfile.gettempdir()
    for name in os.listdir(base):
        if name.startswith("lamhah_bkp_") or name.startswith("lamhah_restore_"):
            shutil.rmtree(os.path.join(base, name), ignore_errors=True)
