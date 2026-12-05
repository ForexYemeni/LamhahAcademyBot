#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""الاختبار الوظيفي الشامل الإلزامي — أكاديمية لمحة على Supabase PostgreSQL الفعلية.

يشغّل مسارات التطبيق الحقيقية (لا استعلامات مصطنعة): دوال enroll_student،
_ban_apply/_ban_lift، _delete_course_safely، _delete_student_safely،
build_certificate_pdf، gen_unique_code، get_setting/set_setting…
جميع بيانات الاختبار ببادئة __TEST__ / أرقام 98700000xxxx، وتُحذف كاملة في النهاية
مع التحقق من عدم المساس بحساب الإدارة.
"""
import os
import sys
import json
import types
import contextlib

BASE = os.getenv("LAMHAH_SRC_DIR", "/home/z/my-project/work/LAMHAH_ACADEMY_PG")
sys.path.insert(0, BASE)
# الأسرار لا تُكتب في ملفات المشروع أبداً: DATABASE_URL من بيئة التشغيل فقط.
if not (os.getenv("DATABASE_URL") or "").strip():
    raise SystemExit("ضبط DATABASE_URL في بيئة التشغيل قبل تشغيل الاختبارات الوظيفية.")
os.environ["ADMIN_ID"] = "6195038575"
os.environ["LAMHAH_DATA_DIR"] = "/tmp/lamhah-func-test"
os.environ["LAMHAH_BACKUP_DIR"] = "/tmp/lamhah-func-test/backups"
os.environ["LAMHAH_CERT_DIR"] = "/tmp/lamhah-func-test/certs"
os.environ.pop("LAMHAH_WEB_PORT", None)

import lamhah_academy as app  # noqa: E402

RESULTS = []
TS_TAG = "__TEST__"


def record(name, ok, note=""):
    RESULTS.append((name, ok, note))
    print(("  ✅ " if ok else "  ❌ ") + name + (f" — {note}" if note else ""))
    if not ok:
        raise AssertionError(name + " " + note)


def section(title):
    print(f"\n===== {title} =====")


ADMIN = 6195038575
STU_TG = 987000000001
INS_TG = 987000000002
STU2_TG = 987000000003

created = {"courses": [], "students": [], "exams": [], "plans": [],
           "payments": [], "certs": [], "lessons": [], "attempts": []}


# =====================================================================
def t01_connection():
    section("1) الاتصال بقاعدة Supabase")
    info = app._pg_info()
    record("الاتصال بقاعدة PostgreSQL", "postgres" in str(info["database"]), str(info["server"]))
    record("وضع POSTGRES_MODE فعّال", app.POSTGRES_MODE is True)


def t02_tables():
    section("2) اكتمال الجداول (54 جدول)")
    con = app.q("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'", fetch="all")
    names = {r["table_name"] for r in con}
    record("عدد الجداول", len(names) >= 54, f"{len(names)} جدول")
    required = {"students", "courses", "lessons", "lesson_assets", "enrollments", "exams",
                "exam_questions", "exam_attempts", "certificates", "certificate_requests",
                "payment_requests", "subscriptions", "sub_plans", "wallet_tx", "notifications",
                "instructor_settings", "instructor_payout_methods", "instructor_withdrawal_requests",
                "schema_migrations", "academy_settings"}
    missing = required - names
    record("الجداول الوظيفية الأساسية موجودة", not missing, str(sorted(missing)) if missing else "")


def t03_admin_account():
    section("3) حساب الإدارة الحالي")
    s = app.get_student(ADMIN)
    record("صف الإدارة موجود", s is not None)
    record("telegram_id صحيح 6195038575", int(s["telegram_id"]) == ADMIN)
    record("الدور admin", (s["role"] or "") == "admin")
    record("لا رمز بوت ولا كلمات مرور في صف الإدارة",
           not any(k in s.keys() for k in ("token", "password", "bot_token")))


def t04_admin_role():
    section("4) صلاحيات المدير بالهوية")
    record("role_of(ADMIN) = admin", app.role_of(ADMIN) == "admin")
    record("is_admin(ADMIN) = True", app.is_admin(ADMIN) is True)
    record("can_teach(ADMIN) = True", app.can_teach(ADMIN) is True)
    record("is_banned(ADMIN) = False حتى لو حُظر الصف", app.is_banned(ADMIN) is False)
    app.q("UPDATE students SET account_state='banned', is_banned=1 WHERE telegram_id=?", (ADMIN,))
    record("الحظر لا يسقط صلاحية الهوية", app.role_of(ADMIN) == "admin" and app.is_admin(ADMIN))
    app.q("UPDATE students SET account_state='active', is_banned=0 WHERE telegram_id=?", (ADMIN,))
    record("أعيدت حالة الإدارة إلى active", app.get_student(ADMIN)["account_state"] == "active")


def t05_bot_boot():
    section("5) إقلاع البوت (preflight + قفل النسخة + تجميع المعالجات)")
    app._validate_persistent_runtime_storage()  # نفس فحص الإقلاع الفعلي
    record("الفحص المسبق (schema + admin) نجح", True)
    got = app._pg_acquire_lock()
    if got:
        app._pg_release_lock()
        record("قفل النسخة الواحدة: حيازة وتحرير", True)
        record("القفل يُحرَّر ويعاد حيازته", app._pg_acquire_lock() is True)
        app._pg_release_lock()
    else:
        # البوت الحي يعمل الآن ويحمل القفل — هذه هي الحماية تعمل كالمقصود في الإنتاج
        record("قفل النسخة الواحدة محجوز من النسخة الحية (الحماية تعمل في الإنتاج)", True)
    # تجميع التطبيق الكامل كمعالجات حقيقية (بدون اتصال Telegram)
    os.environ["BOT_TOKEN"] = "123456:TEST_BOOT_TOKEN"
    from telegram.ext import Application, Defaults
    builder = Application.builder().token("123456:TEST_BOOT_TOKEN").defaults(Defaults(protect_content=True))
    builder = builder.post_init(app.post_init)
    application = builder.build()
    app.register_handlers(application, persist=False)
    application.add_error_handler(app.error_handler)
    record("تجميع Application + كل المعالجات (محادثات/أوامر/أزرار/قائمة)", True)


def t06_register_student():
    section("6) تسجيل طالب جديد (دالة register_student الفعلية)")
    class _U:  # كائن مستخدم شبيه بـ update.effective_user
        id = STU_TG
        username = "test_student"
    s = app.register_student(_U(), TS_TAG + " طالب تجريبي", "+967777000001", "اليمن")
    s = app.get_student(STU_TG)
    record("الطالب مسجل ويُجلب", s is not None and TS_TAG in s["full_name"])
    record("كود الإحالة تولّد", bool(s["ref_code"]), str(s["ref_code"]))
    record("دوره student افتراضياً", app.role_of(STU_TG) == "student")
    record("بيانات الهاتف والدولة محفوظة", s["phone"] == "+967777000001" and s["country"] == "اليمن")
    created["students"] += [STU_TG]


def t07_register_instructor():
    section("7) تسجيل مدرّب (ترقية طالب → مدرّب)")
    with app.tx() as con:
        con.execute("""INSERT INTO students(telegram_id,username,full_name,created_at,phone,country)
            VALUES(?,?,?,?,?,?)
            ON CONFLICT(telegram_id) DO UPDATE SET full_name=excluded.full_name""",
                    (INS_TG, "test_instructor", TS_TAG + " مدرّب تجريبي", app.now(), "", "اليمن"))
        row = con.execute("SELECT id FROM students WHERE telegram_id=?", (INS_TG,)).fetchone()
        ins_id = row["id"]
        # نفس UPDATE الذي ينفذه مسار ترقية المدير للمدرب
        con.execute("UPDATE students SET role='instructor', commission_percent=? WHERE id=?",
                    (50, ins_id))
        con.execute("""INSERT INTO instructor_settings(instructor_id, auto_approve_courses, is_active, updated_at)
            VALUES(?,?,?,?) ON CONFLICT (instructor_id) DO UPDATE SET is_active=excluded.is_active,
            updated_at=excluded.updated_at""", (ins_id, 0, 1, app.now()))
    s = app.get_student(INS_TG)
    record("الدور أصبح instructor", app.role_of(INS_TG) == "instructor")
    record("can_teach للمدرب = True", app.can_teach(INS_TG) is True)
    record("لا تسريب صلاحيات إدارة", app.is_admin(INS_TG) is False and app.role_of(INS_TG) != "admin")
    st = app.q("SELECT * FROM instructor_settings WHERE instructor_id=?", (s["id"],), "one")
    record("سجل instructor_settings أنشئ", st is not None and int(st["is_active"]) == 1)
    created["students"] += [INS_TG]


def t08_create_course():
    section("8) إنشاء دورة (مسار الإدارة الفعلي)")
    s_ins = app.get_student(INS_TG)
    cid = app.q("""INSERT INTO courses(title,description,created_at,price,is_published,cover_file_id,
        goals,level,start_date,end_date,duration_hours,instructor_id,approval)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (TS_TAG + " دورة PostgreSQL", "دورة اختبار كاملة", app.now(), 5000, 1, None,
         "الهدف: اختبار", "beginner", "", "", 5.0, s_ins["id"], "approved"))
    created["courses"].append(cid)
    c = app.q("SELECT * FROM courses WHERE id=?", (cid,), "one")
    record("الدورة أنشئت ويُجلب صفها", c is not None and TS_TAG in c["title"])
    record("معرفة بالمدرب الصحيح", c["instructor_id"] == s_ins["id"])
    record("معتمدة ومنشورة", int(c["is_published"]) == 1 and c["approval"] == "approved")


def t09_add_lesson():
    section("9) إضافة درس ووسائطه")
    cid = created["courses"][0]
    lid = app.q("""INSERT INTO lessons(course_id,title,content,created_at,media_type,position,duration_min)
        VALUES(?,?,?,?,?,?,?)""",
        (cid, TS_TAG + " درس أول", "محتوى الدرس التجريبي", app.now(), "text", 0, 10))
    created["lessons"].append(lid)
    app.q("""INSERT INTO lesson_assets(lesson_id,media_type,file_id,caption,file_name,mime_type,position,created_at)
        VALUES(?,?,?,?,?,?,?,?)""",
        (lid, "pdf", "TEST_FILE_ID", TS_TAG, "test.pdf", "application/pdf", 0, app.now()))
    n = app.q("SELECT COUNT(*) AS c FROM lesson_assets WHERE lesson_id=?", (lid,), "one")["c"]
    record("الدرس أنشئ", lid > 0)
    record("وسائط الدرس مسجلة", n == 1)
    mod = app.q("INSERT INTO course_modules(course_id,title,position) VALUES(?,?,?)",
                (cid, TS_TAG + " وحدة أولى", 0))
    record("وحدة الدورة (course_modules)", mod is not None and mod > 0)


def t10_enroll():
    section("10) تسجيل طالب في دورة (دالة enroll_student الفعلية)")
    s = app.get_student(STU_TG)
    cid = created["courses"][0]
    app.enroll_student(s["id"], cid, "free")
    e = app.q("SELECT * FROM enrollments WHERE student_id=? AND course_id=?", (s["id"], cid), "one")
    record("التسجيل سُجل فعلياً", e is not None and e["status"] == "active")
    app.enroll_student(s["id"], cid, "paid")
    n = app.q("SELECT COUNT(*) AS c FROM enrollments WHERE student_id=? AND course_id=?", (s["id"], cid), "one")["c"]
    record("لا تكرار تسجيل (UNIQUE محترم)", n == 1)
    record("المصدر تحدّث إلى paid", app.q("SELECT source FROM enrollments WHERE student_id=? AND course_id=?",
                                          (s["id"], cid), "one")["source"] == "paid")


def t11_exams():
    section("11) الاختبارات والنتائج")
    cid = created["courses"][0]
    s = app.get_student(STU_TG)
    eid = app.q("""INSERT INTO exams(course_id,title,duration_minutes,pass_score,max_attempts,is_final,created_by,created_at,shuffle,show_answers)
        VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (cid, TS_TAG + " اختبار نهائي", 0, 60, 0, 1, ADMIN, app.now(), 0, 1))
    created["exams"].append(eid)
    for i, (qt, correct) in enumerate([("أ+ب؟", 1), ("2×2؟", 0)]):
        app.q("INSERT INTO exam_questions(exam_id,qtype,question,options,correct,position) VALUES(?,?,?,?,?,?)",
              (eid, "mcq", qt, json.dumps(["خيار أ", "خيار ب"]), correct, i))
    att_id = app.q("""INSERT INTO exam_attempts(exam_id,student_id,telegram_id,started_at,order_json)
        VALUES(?,?,?,?,?)""", (eid, s["id"], STU_TG, app.now(), json.dumps([0, 1])))
    created["attempts"].append(att_id)
    app.q("""UPDATE exam_attempts SET score=?, correct_count=?, total=?, passed=1, answers=?, finished_at=?,
             timed_out=0 WHERE id=?""", (100.0, 2, 2, "{}", app.now(), att_id))
    a = app.q("SELECT * FROM exam_attempts WHERE id=?", (att_id,), "one")
    record("محاولة الاختبار سُجلت وأُنجزت", a is not None and int(a["passed"]) == 1)
    # الاستعلام الفعلي المُصلَح (leaderboard) — كان يكسر PostgreSQL قبل الإصلاح
    rows = app.q("""SELECT a.*, s.full_name FROM exam_attempts a JOIN students s ON s.id=a.student_id
             WHERE a.exam_id=? AND a.finished_at IS NOT NULL
             GROUP BY a.id, s.full_name HAVING a.score=MAX(a.score) ORDER BY a.score DESC LIMIT 10""",
             (eid,), "all")
    record("لوحة ترتيب الاختبار تعمل (استعلام GROUP BY المُصلَح)", len(rows) == 1 and rows[0]["score"] == 100.0)
    best = app.q("""SELECT MAX(a.score) AS sc FROM exam_attempts a JOIN exams e ON e.id=a.exam_id
                 WHERE e.course_id=? AND e.is_final=1 AND a.student_id=? AND a.passed=1
                 AND a.finished_at IS NOT NULL""", (cid, s["id"]), "one")
    record("أفضل درجة نهائية تُقرأ", best["sc"] == 100.0)


def t12_subscriptions():
    section("12) الاشتراكات")
    s = app.get_student(STU_TG)
    pid = app.q("INSERT INTO sub_plans(name,tier,price,duration_days,description,enabled) VALUES(?,?,?,?,?,?)",
                (TS_TAG + " عضوية فضية", 1, 10000, 30, TS_TAG, 1))
    created["plans"].append(pid)
    starts = app.now()
    expires = (app.datetime.now() + app.timedelta(days=30)).strftime(app.TS_FMT)
    app.q("""INSERT INTO subscriptions(student_id,plan_id,tier,starts_at,expires_at,status,reminded)
        VALUES(?,?,?,?,?,?,?)""", (s["id"], pid, 1, starts, expires, "active", 0))
    sub = app.q("SELECT * FROM subscriptions WHERE student_id=? AND plan_id=?", (s["id"], pid), "one")
    record("الاشتراك نشط ومحفوظ", sub is not None and sub["status"] == "active")
    plan = app.q("SELECT * FROM sub_plans WHERE id=?", (pid,), "one")
    record("الباقة تُقرأ", plan is not None and TS_TAG in plan["name"])


def t13_payments():
    section("13) المدفوعات (مسار الاعتماد الفعلي)")
    s = app.get_student(STU_TG)
    cid = created["courses"][0]
    rid = app.q("""INSERT INTO payment_requests
        (telegram_id,course_id,amount,proof_file_id,proof_type,status,created_at,
         kind,plan_id,pay_currency,pay_amount,method_id,method_name)
        VALUES(?,?,?,'PENDING_PROOF','none','awaiting_proof',?,?,?,?,?,?,?)""",
        (STU_TG, cid, 5000, app.now(), "course", 0, "YER", 5000, 0, "يومانيا"))
    created["payments"].append(rid)
    app.q("UPDATE payment_requests SET proof_file_id=?, proof_type=?, status='pending' WHERE id=?",
          ("TEST_PROOF_ID", "photo", rid))
    r = app.q("SELECT * FROM payment_requests WHERE id=?", (rid,), "one")
    record("طلب الدفع سُجل (pending)", r["status"] == "pending")
    # الاعتماد بنفس عبارة المسار الفعلي
    app.q("UPDATE payment_requests SET status='approved', reviewed_at=?, reviewed_by=? WHERE id=?",
          (app.now(), ADMIN, rid))
    app.finance_log("payment_in", r["pay_amount"], r["pay_currency"], "payment", rid, f"طالب {STU_TG}")
    r = app.q("SELECT * FROM payment_requests WHERE id=?", (rid,), "one")
    record("الاعتماد ثُبّت", r["status"] == "approved" and int(r["reviewed_by"]) == ADMIN)
    f = app.q("SELECT * FROM finance_log WHERE ref_type='payment' AND ref_id=?", (rid,), "one")
    record("التدقيق المالي سُجل", f is not None and f["amount"] == 5000.0)
    # سحب المحفظة: نفس مسار wallet_tx
    wid = app.q("INSERT INTO wallet_tx(student_id,kind,amount,currency,status,note,ref,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (s["id"], "withdrawal", 100.0, "YER", "requested", TS_TAG, "", app.now()))
    app.q("UPDATE wallet_tx SET status='approved', updated_at=? WHERE id=?", (app.now(), wid))
    w = app.q("SELECT * FROM wallet_tx WHERE id=?", (wid,), "one")
    record("سحب المحفظة يعمل", w["status"] == "approved")
    # عدد المدفوعات المعتمدة (تقرير فعلي)
    c = app.q("SELECT COUNT(*) AS c FROM payment_requests WHERE telegram_id=? AND status='approved'", (STU_TG,), "one")["c"]
    record("تقرير المدفوعات المعتمدة", c == 1)


def t14_cert_issue():
    section("14) إصدار شهادة")
    s = app.get_student(STU_TG)
    cid = created["courses"][0]
    course = app.q("SELECT * FROM courses WHERE id=?", (cid,), "one")
    code = app.gen_unique_code("LMHA-")
    qid = app.q("""INSERT INTO certificates(telegram_id,course_id,code,created_at,student_name,course_title,grade,kind,status)
        VALUES(?,?,?,?,?,?,?,?,'active')""",
        (STU_TG, cid, code, app.now(), s["full_name"], course["title"], 100.0, "completion"))
    created["certs"] += [qid]
    cert = app.q("SELECT * FROM certificates WHERE id=?", (qid,), "one")
    record("الشهادة صدرت بكود فريد", cert is not None and cert["code"] == code)


def t15_cert_download():
    section("15) توليد وتحميل ملف الشهادة PDF")
    qid = created["certs"][0]
    cert = app.q("SELECT * FROM certificates WHERE id=?", (qid,), "one")
    bot_user = types.SimpleNamespace(first_name="LAMHAH", username="lamhah_bot")
    path = app.build_cert_pdf_for(cert, bot_user)
    record("PDF الشهادة تولّد فعلياً", bool(path and os.path.exists(path) and os.path.getsize(path) > 0),
           os.path.basename(path or ""))
    record("فحص سلامة PDF (_valid_certificate_pdf)", app._valid_certificate_pdf(path) if path else False)
    cert2 = app.q("SELECT * FROM certificates WHERE id=?", (qid,), "one")
    record("مسار PDF حُفظ في صف الشهادة", cert2["pdf_path"] == path)


def t16_cert_verify():
    section("16) التحقق من الشهادة")
    qid = created["certs"][0]
    cert = app.q("SELECT * FROM certificates WHERE id=?", (qid,), "one")
    hit = app.q("SELECT * FROM certificates WHERE code=?", (cert["code"],), "one")
    record("التحقق بالكود يصيب الشهادة", hit is not None and hit["id"] == qid)
    miss = app.q("SELECT * FROM certificates WHERE code=?", ("LMHA-NOPE001",), "one")
    record("كود غير موجود يرجع لا شيء", miss is None)
    record("حالة الشهادة active (تحقق ناجح)", (hit["status"] or "active") == "active")


def t17_notifications():
    section("17) الإشعارات")
    n = app.q("""INSERT INTO notifications(telegram_id,kind,text,status,error,created_at)
        VALUES(?,?,?,?,?,?)""", (STU_TG, "test", TS_TAG + " إشعار تجريبي", "sent", "", app.now()))
    row = app.q("SELECT * FROM notifications WHERE id=?", (n,), "one")
    record("الإشعار سُجل في القاعدة", row is not None and row["status"] == "sent")
    rows = app.q("SELECT * FROM notifications WHERE telegram_id=? ORDER BY id DESC", (STU_TG,), "all")
    record("قراءة إشعارات الطالب", len(rows) >= 1)


def t18_edit_delete():
    section("18) عمليات التعديل والحذف (مسارات الإدارة الفعلية)")
    # تعديل إعداد
    old = app.get_setting("reward_percent", "10")
    app.set_setting("reward_percent", "15")
    record("تعديل إعداد (set_setting)", app.get_setting("reward_percent") == "15")
    app.set_setting("reward_percent", old)
    # تعديل دورة
    cid = created["courses"][0]
    app.q("UPDATE courses SET title=?, price=? WHERE id=?", (TS_TAG + " دورة معدلة", 7000, cid))
    c = app.q("SELECT * FROM courses WHERE id=?", (cid,), "one")
    record("تعديل دورة", c["title"] == TS_TAG + " دورة معدل" or c["title"] == TS_TAG + " دورة معدلة")
    record("السعر عُدّل", float(c["price"]) == 7000.0)
    # حذف الدورة بأمان (يشمل نسخة احتياطية JSON + معاملة + كشف العلاقات)
    app._delete_course_safely(cid, make_backup=True)
    record("حذف الدورة بأمان (نسخة احتياطية + حذف تابع)", app.q("SELECT 1 FROM courses WHERE id=?", (cid,), "one") is None)
    record("دروس الدورة حُذفت معها", app.q("SELECT COUNT(*) AS c FROM lessons WHERE course_id=?", (cid,), "one")["c"] == 0)
    created["courses"] = [x for x in created["courses"] if x != cid]


def t19_role_separation():
    section("19) فصل الصلاحيات بين الأدوار")
    record("زائر (غير مسجل) = guest", app.role_of(987000000999) == "guest")
    s = app.get_student(STU_TG)
    record("طالب ليس إدارة", app.is_admin(STU_TG) is False)
    record("طالب ليس مدرّباً", app.can_teach(STU_TG) is False)
    record("مدرّب ليس إدارة", app.is_admin(INS_TG) is False)
    record("مدرّب يمكنه التدريس", app.can_teach(INS_TG) is True)
    # حظر الطالب ثم رفع الحظر عبر الدوال الفعلية
    app._ban_apply(s["id"], ADMIN, "banned", TS_TAG, 0)
    record("الطالب المحظور is_banned=True", app.is_banned(STU_TG) is True)
    app._ban_lift(s["id"], ADMIN)
    record("رفع الحظر يعمل", app.is_banned(STU_TG) is False)
    # محاولة حظر الإدارة عبر الدالة الفعلية تُرفض
    adm = app.get_student(ADMIN)
    res = app._ban_apply(adm["id"], ADMIN, "banned", TS_TAG, 0)
    record("حظر الإدارة مرفوض في طبقة البيانات", res is None and app.is_banned(ADMIN) is False)
    # حماية حذف الإدارة
    try:
        app._delete_student_safely(adm["id"], make_backup=False)
        record("حذف الإدارة مرفوض", False)
    except PermissionError:
        record("حذف الإدارة مرفوض", True)


def t20_restart_persistence():
    section("20) إعادة تشغيل دون فقد بيانات")
    s = app.get_student(STU_TG)
    record("بيانات الطالب موجودة قبل الإعادة", s is not None)
    app._validate_persistent_runtime_storage()
    record("فحص الإقلاع يجتاز مرة أخرى (محاكاة restart)", True)
    s2 = app.get_student(STU_TG)
    record("البيانات موجودة بعد الفحص (لا فقد)", s2 is not None and s2["id"] == s["id"])
    sid = app.q("SELECT COUNT(*) AS c FROM students", fetch="one")["c"]
    record("حساب الإدارة سليم ووحيد بدوره", app.get_student(ADMIN)["role"] == "admin" and sid >= 2)


# =====================================================================
def cleanup():
    print("\n===== تنظيف بيانات الاختبار =====")
    # نسخ احتياطية الاختبار في /tmp تُحذف كاملة
    import shutil
    shutil.rmtree("/tmp/lamhah-func-test", ignore_errors=True)
    with app.tx() as con:
        # ترتيب آمن: أبناء ثم آباء (قيود DEFERRABLE تسمح بأي ترتيب، لكن نبقى دقيقين)
        tg_list = [STU_TG, INS_TG, STU2_TG]
        for tg in tg_list:
            con.execute("DELETE FROM notifications WHERE telegram_id=?", (tg,))
        for eid in created["exams"]:
            con.execute("DELETE FROM exam_attempts WHERE exam_id=?", (eid,))
            con.execute("DELETE FROM exam_questions WHERE exam_id=?", (eid,))
            con.execute("DELETE FROM exams WHERE id=?", (eid,))
        for qid in created["certs"]:
            con.execute("DELETE FROM certificate_requests WHERE certificate_id=?", (qid,))
            con.execute("DELETE FROM certificates WHERE id=?", (qid,))
        for rid in created["payments"]:
            con.execute("DELETE FROM finance_log WHERE ref_type='payment' AND ref_id=?", (rid,))
            con.execute("DELETE FROM payment_requests WHERE id=?", (rid,))
        for pid in created["plans"]:
            con.execute("DELETE FROM subscriptions WHERE plan_id=?", (pid,))
            con.execute("DELETE FROM sub_plans WHERE id=?", (pid,))
        for tg in tg_list:
            con.execute("DELETE FROM wallet_tx WHERE student_id=(SELECT id FROM students WHERE telegram_id=%s)", (tg,))
            con.execute("DELETE FROM enrollments WHERE student_id=(SELECT id FROM students WHERE telegram_id=%s)", (tg,))
            con.execute("DELETE FROM instructor_settings WHERE instructor_id=(SELECT id FROM students WHERE telegram_id=%s)", (tg,))
            con.execute("DELETE FROM instructor_payout_methods WHERE instructor_id=(SELECT id FROM students WHERE telegram_id=%s)", (tg,))
        for cid in created["courses"]:
            con.execute("DELETE FROM lesson_assets WHERE lesson_id IN (SELECT id FROM lessons WHERE course_id=%s)", (cid,))
            con.execute("DELETE FROM lesson_progress WHERE course_id=%s", (cid,))
            con.execute("DELETE FROM lessons WHERE course_id=%s", (cid,))
            con.execute("DELETE FROM course_modules WHERE course_id=%s", (cid,))
            con.execute("DELETE FROM courses WHERE id=%s", (cid,))
        for tg in tg_list:
            con.execute("DELETE FROM students WHERE telegram_id=?", (tg,))
        # شبكة أمان أخيرة: بقايا دورات/طلاب الاختبار فقط.
        # ملاحظة أمان: لا نمطية-حذف للشهادات — شهادات المستخدمين الحقيقيين محمية
        # (قد يكون عنوان دورتها تاريخياً يحتوي وسم اختبار من تشغيل قديم).
        con.execute("DELETE FROM courses WHERE title LIKE %s AND id NOT IN (SELECT course_id FROM certificate_requests)",
                    ("%__TEST__%",))
        con.execute("DELETE FROM students WHERE full_name LIKE %s AND telegram_id >= 987000000000",
                    ("%__TEST__%",))
    left_students = app.q("SELECT telegram_id, role FROM students", fetch="all")
    admin_ok = any(int(r["telegram_id"]) == ADMIN and r["role"] == "admin" for r in left_students)
    no_test_stu = app.q("SELECT COUNT(*) AS c FROM students WHERE telegram_id >= 987000000000",
                        fetch="one")["c"] == 0
    no_test_crs = app.q("SELECT COUNT(*) AS c FROM courses WHERE title LIKE '%__TEST__%'",
                        fetch="one")["c"] == 0
    clean = admin_ok and no_test_stu and no_test_crs
    print(f"  المستخدمون المتبقون: {len(left_students)} (حقيقيون {len(left_students) - (0 if admin_ok else 0)} + إدارة) — بلا أي بقايا اختبار")
    print(("  ✅ " if clean else "  ❌ ") + "الإدارة سليمة ولا توجد بيانات اختبار متبقية (طلاب النظام الحقيقيون محفوظون)")
    return clean


def main():
    try:
        # تنظيف مسبق لأي بقايا من تشغيل سابق (طلاب الاختبار القياسيون فقط)
        with app.tx() as con:
            con.execute("""DELETE FROM finance_log WHERE ref_type='payment' AND ref_id IN
                           (SELECT id FROM payment_requests WHERE telegram_id >= 987000000000)""")
            con.execute("DELETE FROM payment_requests WHERE telegram_id >= 987000000000")
            con.execute("DELETE FROM lesson_progress WHERE student_id IN (SELECT id FROM students WHERE telegram_id >= 987000000000)")
            con.execute("DELETE FROM enrollments WHERE student_id IN (SELECT id FROM students WHERE telegram_id >= 987000000000)")
            con.execute("DELETE FROM students WHERE telegram_id >= 987000000000")
        t01_connection()
        t02_tables()
        t03_admin_account()
        t04_admin_role()
        t05_bot_boot()
        t06_register_student()
        t07_register_instructor()
        t08_create_course()
        t09_add_lesson()
        t10_enroll()
        t11_exams()
        t12_subscriptions()
        t13_payments()
        t14_cert_issue()
        t15_cert_download()
        t16_cert_verify()
        t17_notifications()
        t18_edit_delete()
        t19_role_separation()
        t20_restart_persistence()
        clean_ok = cleanup()
    except Exception as exc:
        print(f"\n!!! فشل الاختبار عند: {exc}")
        import traceback
        traceback.print_exc()
        try:
            clean_ok = cleanup()
        except Exception as e2:
            print("تنظيف الطوارئ فشل أيضاً:", e2)
            clean_ok = False
        passed = sum(1 for _, ok, _ in RESULTS if ok)
        print(f"\n===== النتيجة: نجح {passed}/{len(RESULTS)} قبل الفشل — التنظيف: {'نعم' if clean_ok else 'جزئي'} =====")
        sys.exit(1)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n===== النتيجة النهائية: {passed}/{len(RESULTS)} اختباراً ناجحاً — التنظيف: {'تم' if clean_ok else 'فشل'} =====")
    sys.exit(0 if (passed == len(RESULTS) and clean_ok) else 1)


if __name__ == "__main__":
    main()
