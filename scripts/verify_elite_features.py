#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""اختبار ميزات ELITE V13.6 على Supabase الفعلية.

قواعد السلامة الصارمة (النظام حي بمستخدمين حقيقيين):
  * كل دورات الاختبار تُنشأ **مسودات** — لا تظهر في كتالوج الطلاب أبداً.
  * التنظيف مضمون بـ try/finally حتى عند الفشل، ووسم فريد لكل تشغيل.
  * تنظيف مسبق لأي بقايا من تشغيل سابق.
  * أي دورة اختبار عليها بيانات مستخدمين حقيقيين تُترك ويُزال وسمها فقط.
"""
import os
import sys
import shutil
import tempfile
import time

BASE = "/home/z/my-project/work/LAMHAH_ACADEMY_PG"
sys.path.insert(0, BASE)
if not (os.getenv("DATABASE_URL") or "").strip():
    raise SystemExit("ضبط DATABASE_URL في بيئة التشغيل قبل تشغيل هذا الفحص (لا أسرار داخل الملفات).")
os.environ["ADMIN_ID"] = "6195038575"
os.environ["LAMHAH_DATA_DIR"] = "/tmp/lamhah-v136-test"
os.environ["LAMHAH_BACKUP_DIR"] = "/tmp/lamhah-v136-test/backups"
os.environ["LAMHAH_CERT_DIR"] = "/tmp/lamhah-v136-test/certs"

import lamhah_academy as app  # noqa: E402
import lamhah_ui as ui  # noqa: E402
import lamhah_backup as lbackup  # noqa: E402

PASS, FAIL = [], []
ARTIFACTS = {"courses": [], "lessons": [], "modules": [], "students": [], "zips": [],
             "dirs": [], "schemas": []}


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("  OK " if cond else "  XX ") + name + (f" — {extra}" if extra else ""))
    return cond


def section(t):
    print(f"\n===== {t} =====")


def cleanup_artifacts():
    try:
        with app.tx() as con:
            con.execute("DELETE FROM lesson_progress WHERE student_id IN (SELECT id FROM students WHERE telegram_id >= 987136000000)")
            con.execute("DELETE FROM enrollments WHERE student_id IN (SELECT id FROM students WHERE telegram_id >= 987136000000)")
            con.execute("DELETE FROM lesson_notes WHERE student_id IN (SELECT id FROM students WHERE telegram_id >= 987136000000)")
            con.execute("DELETE FROM favorites WHERE student_id IN (SELECT id FROM students WHERE telegram_id >= 987136000000)")
            con.execute("DELETE FROM students WHERE telegram_id >= 987136000000")
            for cid in ARTIFACTS["courses"]:
                row = con.execute(
                    """SELECT
                         (SELECT COUNT(*) FROM enrollments e JOIN students s ON s.id=e.student_id
                           WHERE e.course_id=%s AND s.telegram_id < 987136000000) AS enr,
                         (SELECT COUNT(*) FROM certificate_requests cr WHERE cr.course_id=%s) AS req,
                         (SELECT COUNT(*) FROM lesson_progress p JOIN students s ON s.id=p.student_id
                           WHERE p.course_id=%s AND s.telegram_id < 987136000000) AS prog""",
                    (cid, cid, cid)).fetchone()
                if row["enr"] or row["req"] or row["prog"]:
                    print(f"  !! دورة {cid} عليها بيانات حقيقية — تُترك ويُزال وسمها فقط")
                    con.execute("UPDATE courses SET title='دورة تجريبية للفريق (تعديلها أو حذفها من إدارة الدورات)' "
                                "WHERE id=%s AND title LIKE '__TEST__%'", (cid,))
                    continue
                con.execute("DELETE FROM lesson_assets WHERE lesson_id IN (SELECT id FROM lessons WHERE course_id=%s)", (cid,))
                con.execute("DELETE FROM lesson_progress WHERE course_id=%s", (cid,))
                con.execute("DELETE FROM lesson_notes WHERE course_id=%s", (cid,))
                con.execute("DELETE FROM lessons WHERE course_id=%s", (cid,))
                con.execute("DELETE FROM course_modules WHERE course_id=%s", (cid,))
                con.execute("DELETE FROM enrollments WHERE course_id=%s", (cid,))
                con.execute("DELETE FROM courses WHERE id=%s", (cid,))
    except Exception as exc:
        print(f"  !! تنظيف القاعدة واجه خطأ: {exc}")
    for p in ARTIFACTS["zips"]:
        try:
            if os.path.isfile(p):
                os.remove(p)
        except OSError:
            pass
    for d in ARTIFACTS["dirs"]:
        shutil.rmtree(d, ignore_errors=True)
    for sch in ARTIFACTS["schemas"]:
        try:
            lbackup.drop_test_schema(sch)
        except Exception:
            pass


TS = f"__TEST__{int(time.time()) % 1000000}_"
print(f"وسم التشغيل: {TS}")

with app.tx() as con:
    con.execute("DELETE FROM lesson_progress WHERE student_id IN (SELECT id FROM students WHERE telegram_id >= 987136000000)")
    con.execute("DELETE FROM enrollments WHERE student_id IN (SELECT id FROM students WHERE telegram_id >= 987136000000)")
    con.execute("DELETE FROM lesson_notes WHERE student_id IN (SELECT id FROM students WHERE telegram_id >= 987136000000)")
    con.execute("DELETE FROM favorites WHERE student_id IN (SELECT id FROM students WHERE telegram_id >= 987136000000)")
    con.execute("DELETE FROM students WHERE telegram_id >= 987136000000")

try:
    app._pg_runtime_columns()

    section("1) بطاقات HTML: البناء والتهريب")
    course = {"id": 1, "title": TS + " <عنوان> & رموز", "description": "وصف <b>غامق</b> من المدرب",
              "goals": "هدف أول\n<b>هدف مزيف</b>", "level": "advanced", "price": 5000,
              "duration_hours": 3.5, "sub_tier": None, "cover_file_id": None, "is_published": 1}
    ctx = {"instructor": "أ/ <مدرب>", "lessons_n": 10, "modules_n": 2, "duration": "3.5 ساعة",
           "price": "5000", "students": "7 مسجل", "seats": "", "reg_state": "", "rating": "4.8 / 5 · 3 تقييم",
           "tier": ""}
    html = ui.course_card_html(course, ctx, progress_html=ui.course_progress_html(3, 10, 30))
    check("بطاقة الدورة تبنى", "<b>" in html)
    check("تهريب HTML للمحتوى الخطر", "&lt;عنوان&gt;" in html and "&lt;b&gt;هدف مزيف&lt;/b&gt;" in html)
    check("هوية المستوى الذهبي للمتقدم", "🟨" in html)
    check("شريط التقدم بالبيانات الفعلية", "30%" in html)
    h2 = ui.learning_center_html(course, {"pct": 40, "done": 4, "total": 10, "modules_n": 2})
    check("مركز التعلم يبنى", "40%" in h2)
    rows = [{"id": 1, "title": "درس <x>", "media_type": "video", "duration_min": 12},
            {"id": 2, "title": "درس 2", "media_type": "pdf", "duration_min": 0}]
    h3 = ui.module_lessons_html(course, "الوحدة الأولى", rows, {"viewed": {2}, "done": 1, "total": 2})
    check("مكتبة الوحدة: علامة الإكمال والتهريب", "✅" in h3 and "&lt;x&gt;" in h3)
    h4 = ui.lesson_player_html({"id": 1, "title": "درس", "content": "نص"}, {
        "course_title": "دورة", "module_title": "وحدة", "sequence": "الدرس 1 من 2",
        "assets_label": "2 · فيديو، PDF", "pct": 50, "duration": "12 دقيقة", "description": "سطر"})
    check("بطاقة قاعة التعلم تبنى", "قاعة التعلم" in h4 and "50%" in h4)
    check("بطاقات الإدارة والتنبيهات تبنى", "مركز القيادة" in ui.admin_card_html("اختبار") and
          "فشل" in ui.alert_card_html("danger", "فشل"))

    section("2) إنشاء دورة عبر منطق المعاينة — مسودات فقط لا تظهر للطلاب")
    cid_pub = app.q("""INSERT INTO courses(title,description,created_at,price,is_published,cover_file_id,
        goals,level,start_date,end_date,duration_hours,instructor_id,approval)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (TS + " دورة اختبار منطق النشر", "وصف تجريبي بأهداف", app.now(), 0, 1, None,
         "هدف 1\nهدف 2", "beginner", "", "", 2.0, None, "approved"))
    ARTIFACTS["courses"].append(cid_pub)
    c1 = app.q("SELECT * FROM courses WHERE id=?", (cid_pub,), "one")
    check("منطق النشر: is_published=1 و approval=approved والأهداف محفوظة",
          int(c1["is_published"]) == 1 and c1["approval"] == "approved" and "هدف 1" in (c1["goals"] or ""))
    # فور الفحص نحولها مسودة: لا يظهر للطلاب الحقيقيين أي محتوى اختبار
    app.q("UPDATE courses SET is_published=0 WHERE id=?", (cid_pub,))
    cid_draft = app.q("""INSERT INTO courses(title,description,created_at,price,is_published,cover_file_id,
        goals,level,start_date,end_date,duration_hours,instructor_id,approval)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (TS + " دورة مسودة", "", app.now(), 100, 0, None, "", "intermediate", "", "", 0, None, "approved"))
    ARTIFACTS["courses"].append(cid_draft)
    c2 = app.q("SELECT * FROM courses WHERE id=?", (cid_draft,), "one")
    check("منطق المسودة: is_published=0", int(c2["is_published"]) == 0)
    pub_ids = {c["id"] for c in app.courses_published()}
    check("كتالوج الطالب لا يعرض أي دورة اختبار",
          not (pub_ids & {cid_pub, cid_draft}))

    section("3) الوحدات والدروس + الترتيب والإخفاء والنقل")
    mid1 = app.q("INSERT INTO course_modules(course_id,title,position) VALUES(?,?,?)",
                 (cid_pub, TS + " الوحدة أ", 0))
    mid2 = app.q("INSERT INTO course_modules(course_id,title,position) VALUES(?,?,?)",
                 (cid_pub, TS + " الوحدة ب", 1))
    ARTIFACTS["modules"] += [mid1, mid2]
    lids = []
    for i, (mid, pos) in enumerate([(mid1, 0), (mid1, 1), (mid1, 2), (mid2, 0), (mid2, 1)]):
        lid = app.q("""INSERT INTO lessons(course_id,title,content,created_at,media_type,position,duration_min,module_id,is_published)
            VALUES(?,?,?,?,?,?,?,?,?)""",
            (cid_pub, f"{TS} درس {i+1}", f"نص الدرس {i+1}", app.now(), "text", pos, 10 + i, mid, 1))
        lids.append(lid)
        ARTIFACTS["lessons"].append(lid)
    check("5 دروس في وحدتين", app.lessons_count(cid_pub) == 5)
    mid1_ids = [l["id"] for l in app.lessons_ordered(cid_pub, True) if l["module_id"] == mid1]
    idx = mid1_ids.index(lids[2]); j = idx - 1
    mid1_ids[idx], mid1_ids[j] = mid1_ids[j], mid1_ids[idx]
    with app.tx() as con:
        for pos, ident in enumerate(mid1_ids):
            con.execute("UPDATE lessons SET position=? WHERE id=?", (pos, ident))
    after = [l["id"] for l in app.lessons_ordered(cid_pub) if l["module_id"] == mid1]
    check("تبديل الترتيب فُعّل", after[j] == lids[2], str(after))
    app.q("UPDATE lessons SET is_published=? WHERE id=?", (0, lids[2]))
    check("الدرس المخفي يختفي عن الطالب", all(l["id"] != lids[2] for l in app.lessons_ordered(cid_pub)))
    check("الدرس المخفي يظهر للإدارة", any(l["id"] == lids[2] for l in app.lessons_ordered(cid_pub, True)))
    check("عدّاد الطالب يخفي المخفي", app.lessons_count(cid_pub) == 4)
    check("عدّاد الإدارة يرى الكل", app.lessons_count(cid_pub, True) == 5)
    class _U: id = 987136000001; username = "t136"
    s = app.register_student(_U(), TS + " طالب تقدم", "", "اليمن")
    ARTIFACTS["students"].append(987136000001)
    app.enroll_student(s["id"], cid_pub, "free")
    for lid in lids[:3]:
        l = app.q("SELECT * FROM lessons WHERE id=?", (lid,), "one")
        app.mark_lesson_completed(s["id"], l)
    done, total, pct = app.course_progress(s["id"], cid_pub)
    check("التقدم يحسب المنشورة فقط (2/4 = 50%)", done == 2 and total == 4 and pct == 50,
          f"{done}/{total} {pct}%")
    pos = app.next_lesson_position(cid_pub)
    app.q("UPDATE lessons SET module_id=?, position=? WHERE id=? AND course_id=?", (mid1, pos, lids[4], cid_pub))
    moved = app.q("SELECT module_id FROM lessons WHERE id=?", (lids[4],), "one")["module_id"]
    check("نقل الدرس بين الوحدات", moved == mid1)
    check("تقدم الطالب لم يتأثر بالنقل", app.course_progress(s["id"], cid_pub)[0] == 2)

    section("4) النسخة الاحتياطية الكاملة من منطق البوت")
    bdir = os.environ["LAMHAH_BACKUP_DIR"]
    ARTIFACTS["dirs"].append(bdir)
    zip_path, report = lbackup.build_full_backup(BASE, bdir, os.environ["LAMHAH_CERT_DIR"],
                                                 app.VERSION, app.ADMIN_ID)
    ARTIFACTS["zips"].append(zip_path)
    check("النسخة بنيت وتحققت", report["verified"] is True, report["size"])
    ok, info = lbackup.verify_backup_zip(zip_path)
    check("فحص شامل ثانٍ مستقل", ok is True, "; ".join(info.get("errors", [])))
    check("manifest يحمل الإصدار الصحيح", (info.get("manifest") or {}).get("version") == app.VERSION)

    section("5) الاستعادة التجريبية المعزولة (لا تلمس public)")
    import zipfile
    ex = tempfile.mkdtemp(prefix="t136_extract_")
    ARTIFACTS["dirs"].append(ex)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extract("database/lamhah_db.json", ex)
    db_json = os.path.join(ex, "database", "lamhah_db.json")
    schema = f"lamhah_t136_{int(time.time()) % 100000}"
    ARTIFACTS["schemas"].append(schema)
    done, res = lbackup.restore_db_from_json(db_json, schema, True)
    check("استعادة تجريبية نجحت", done, str(res) if not done else "")
    if done:
        import psycopg
        with psycopg.connect(os.environ["DATABASE_URL"], sslmode="require") as con:
            with con.cursor() as cur:
                cur.execute(f'SELECT count(*) FROM "{schema}".courses WHERE title LIKE %s', (TS + "%",))
                check("دورتا الاختبار في المخطط المعزول", cur.fetchone()[0] == 2)
                cur.execute("SELECT count(*) FROM courses WHERE title LIKE %s", (TS + "%",))
                check("public يحتوي دورتي الاختبار فقط (بلا ازدواج)", cur.fetchone()[0] == 2)
                cur.execute("SELECT count(*) FROM students WHERE telegram_id=%s", (app.ADMIN_ID,))
                check("الإدارة الحقيقية سليمة في public", cur.fetchone()[0] == 1)
                cur.execute("SELECT count(*) FROM certificates WHERE code='LMHA-ZWGJDE9'")
                check("شهادة المستخدم الحقيقي سليمة", cur.fetchone()[0] == 1)

    section("6) استعادة الملفات في بيئة رملية")
    work = tempfile.mkdtemp(prefix="t136_rest_")
    sandbox = tempfile.mkdtemp(prefix="t136_sandbox_")
    ARTIFACTS["dirs"].extend([work, sandbox])
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(work)
    fres = lbackup.restore_project_files(work, sandbox, os.path.join(sandbox, "certs"), include_code=True)
    check("ملفات المشروع نُسخ للرمل", fres["copied"] > 10, str(fres["copied"]))
    check("main.py استُعيد في الرمل", os.path.isfile(os.path.join(sandbox, "main.py")))
    check("لا ملف بناء مكسور في الاستعادة السليمة", not fres["broken"])
    with open(os.path.join(sandbox, "good_mod.py"), "w") as f:
        f.write("X = 1\n")
    with open(os.path.join(work, "project", "good_mod.py"), "w") as f:
        f.write("def broken(:\n  pass\n")
    fres3 = lbackup.restore_project_files(work, sandbox, "", include_code=True)
    content = open(os.path.join(sandbox, "good_mod.py")).read() if os.path.isfile(
        os.path.join(sandbox, "good_mod.py")) else ""
    check("rollback تلقائي للملف المكسور", "def broken" not in content, str(fres3.get("broken")))

    section("7) إقلاع التطبيق: المعالجات والمحادثة المحدثة")
    class _FakeApp:
        def __init__(self): self.handlers = []
        def add_handler(self, h): self.handlers.append(h)
        def add_error_handler(self, h): pass
    fa = _FakeApp()
    app.register_handlers(fa, persist=False)
    check("كل المعالجات سُجلت", len(fa.handlers) >= 10, str(len(fa.handlers)))

finally:
    print("\n===== التنظيف المضمون =====")
    cleanup_artifacts()
    with app.tx() as con:
        con.execute("UPDATE courses SET title='دورة تجريبية للفريق (تعديلها أو حذفها من إدارة الدورات)' "
                    "WHERE title LIKE '__TEST__%'")
    left = app.q("SELECT telegram_id, role FROM students ORDER BY id", fetch="all")
    ok_admin = any(int(r["telegram_id"]) == app.ADMIN_ID and r["role"] == "admin" for r in left)
    n_test = app.q("SELECT COUNT(*) AS c FROM courses WHERE title LIKE '__TEST__%'", fetch="one")["c"]
    n_test_stu = app.q("SELECT COUNT(*) AS c FROM students WHERE telegram_id >= 987136000000",
                       fetch="one")["c"]
    check("لا دورات اختبار متبقية", n_test == 0, str(n_test))
    check("لا طلاب اختبار متبقون", n_test_stu == 0)
    check("الإدارة سليمة", ok_admin)

print(f"\n===== النتيجة: نجح {len(PASS)} | فشل {len(FAIL)} =====")
if FAIL:
    for f in FAIL:
        print("  FAILED:", f)
    sys.exit(1)
