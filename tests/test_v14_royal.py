# -*- coding: utf-8 -*-
"""اختبارات V14.2.0 ROYAL EXAMS — سرية الإجابات وبوابة الإعادة الملكية."""
import asyncio
import importlib
import os
import sys
import unittest
import tempfile
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "lamhah_academy.py")


def _fresh_module(tmpdir):
    """استيراد وحدة نظيفة على قاعدة SQLite مؤقتة (دون DATABASE_URL)."""
    for name in ("lamhah_academy", "lamhah_pg", "lamhah_ui"):
        sys.modules.pop(name, None)
    os.environ["LAMHAH_DB"] = os.path.join(tmpdir, "lamhah_v14.db")
    os.environ["BOT_TOKEN"] = "123:FAKE"
    os.environ["ADMIN_ID"] = "6195038575"
    os.environ.pop("DATABASE_URL", None)
    os.environ["LAMHAH_SKIP_DOTENV"] = "1"
    if root := ROOT:
        if root not in sys.path:
            sys.path.insert(0, root)
    A = importlib.import_module("lamhah_academy")
    A.setup_database()
    from lamhah_v12_migrations import apply_migrations
    apply_migrations(A.DB)
    return A


class V14StaticIdentityTests(unittest.TestCase):
    """فحوص الهوية والتسجيل عبر قراءة المصدر."""

    @classmethod
    def setUpClass(cls):
        with open(SOURCE, encoding="utf-8") as h:
            cls.source = h.read()
        ui_path = os.path.join(ROOT, "lamhah_ui.py")
        with open(ui_path, encoding="utf-8") as h:
            cls.ui_source = h.read()

    def test_identity_uses_luxury_emoji_cards(self):
        """V14.1.0: الهوية الملكية الفاخرة — إيموجي ذهبية + عريض + بطاقات blockquote في طبقة الهوية."""
        for required in ('"course": "🎓"', '"exam": "🧠"', '"certificate": "🏅"',
                         '"admin": "👑"', '"wallet": "💎"', '"backup": "🛡"'):
            self.assertIn(required, self.ui_source, f"شارة الهوية الملكية مفقودة: {required}")
        self.assertIn('<blockquote>', self.ui_source)
        self.assertIn('def admin_card_html(title, subtitle="", facts=None, sections=None, footer=""):', self.ui_source)

    def test_creation_completion_is_luxury(self):
        # رسالة إتمام إنشاء الدورة: بطاقة ملكية بإيموجي فاخرة
        i = self.source.index("panel = elite_card(\"تم إنشاء الدورة بنجاح\"")
        block = self.source[i:i + 900]
        for required in ("🎉", "👑", "🎓", "✨"):
            self.assertIn(required, block, f"إيموجي فاخرة مفقودة في رسالة الإتمام: {required}")
        self.assertNotIn("◇ الاستثمار: {'مجانية'", block)

    def test_student_course_kb_buttons_luxury(self):
        for clean in ('"▶️ متابعة الدروس"', '"🗂 محتوى الدورة"', '"📋 واجبات الدورة"',
                      '"🚀 الالتحاق بالدورة"', '"🎥 الفصول المباشرة"', '"⭐ تقييم الدورة"',
                      '"🏅 طلب إصدار الشهادة"'):
            self.assertIn(clean, self.source)

    def test_assignments_fully_wired(self):
        # أ1: مسارات الواجبات الست مسجلة + زر على بطاقة الدورة + زر لوحة المدرب
        for route in ('("asgl:", asgl_cb)', '("asgv:", asgv_cb)', '("asub:", asub_cb)',
                      '("asgg:", asgg_cb)', '("asgs:", asgs_cb)', '("asgrade:", asgrade_cb)'):
            self.assertIn(route, self.source)
        self.assertIn('callback_data=f"asgl:{cid}"', self.source)
        self.assertIn('"📋 واجباتي": ins_assignments', self.source)

    def test_library_paths_wired(self):
        # أ8: المكتبة والمسارات لها أزرار طالب + إدارة + مسارات callbacks
        self.assertIn('"library": library_view, "paths": paths_view', self.source)
        self.assertIn('("libi:", libi_cb)', self.source)
        self.assertIn('("pthv:", pthv_cb)', self.source)
        self.assertIn('"📖 المكتبة الرقمية": admin_library', self.source)
        self.assertIn('"🛤 المسارات التعليمية": admin_paths', self.source)
        self.assertIn('KeyboardButton(btext("library", lang), style="primary")', self.source)
        self.assertIn('KeyboardButton(btext("paths", lang), style="primary")', self.source)

    def test_english_entries_live(self):
        # أ9: أزرار الإنجليزية تدخل المحادثات نفسها
        self.assertIn("➕ Add Course", self.source)
        self.assertIn("➕ Add Lesson", self.source)
        self.assertIn("➕ Create Exam", self.source)
        self.assertIn("📢 Broadcast", self.source)
        self.assertIn("➕ Add Payment Method", self.source)
        self.assertNotIn('"➕ Add Course": None', self.source)

    def test_broadcast_cancel_protected(self):
        # أ2: كلمة الإلغاء لا تُرسل إعلاناً للجميع
        i = self.source.index("async def broadcast_finish")
        block = self.source[i:i + 700]
        self.assertIn("CANCEL_WORDS", block)

    def test_module_quick_add_live(self):
        # استوديو المحتوى: «إضافة درس لهذه الوحدة» تعمل لا noop
        self.assertIn('callback_data=f"laquick:{cid}:{mid if mid else 0}"', self.source)
        self.assertIn("async def la_start_module_cb", self.source)
        self.assertIn('pattern=r"^laquick:\\d+:\\d+$"', self.source)

    def test_confirm_step_guard(self):
        # أ6: نص غير متوقع في شاشة التأكيد لا يترك الإنشاء معلقاً
        self.assertIn("async def cc_confirm_text", self.source)
        self.assertIn("MessageHandler(filters.TEXT & ~filters.COMMAND, cc_confirm_text)", self.source)

    def test_supervisor_contact_live(self):
        self.assertIn('if text == "☎️ التواصل مع الإدارة":', self.source)

    def test_catalog_pagination(self):
        self.assertIn("CATALOG_PAGE_SIZE = 8", self.source)
        self.assertIn("async def catalog_page_cb", self.source)
        self.assertIn('("cat:", catalog_page_cb)', self.source)

    def test_cancel_words_in_lesson_and_exam_steps(self):
        i = self.source.index("async def la_module_title")
        self.assertIn("_la_guard", self.source[i:i + 400])
        i = self.source.index("async def la_title(")
        self.assertIn("_la_guard", self.source[i:i + 400])
        i = self.source.index("async def ec_title")
        self.assertIn("CANCEL_WORDS", self.source[i:i + 500])

    def test_money_atomicity(self):
        # د1/د2: الاعتماد والاسترداد داخل معاملة واحدة + هوية الفاعل الفعلي
        i = self.source.index("async def pappr_cb")
        block = self.source[i:i + 4000]
        self.assertIn("with tx() as con:", block)
        self.assertIn("actor = qry.from_user.id", block)
        i = self.source.index("async def refund_ok_cb")
        block = self.source[i:i + 3200]
        self.assertIn("with tx() as con:", block)
        self.assertIn("apply_back = min(due_back, max(0.0, available))", block)

    def test_amount_fences(self):
        # د3: أسوار المبالغ في سحب المحفظة وتسعير الدورة
        self.assertIn("math.isfinite(price)", self.source)
        self.assertIn("math.isfinite(amount)", self.source)

    def test_reset_hardening(self):
        # ب1-ب8: قفل + خيط + سجلات محفوظة + فحص PG حقيقي + تسلسلات + نسخ محمية + رسالة محمية
        self.assertIn("_RESET_RUNNING = False", self.source)
        self.assertIn("await asyncio.to_thread(backup_db, \"vault_before_full_academy_reset\")", self.source)
        self.assertIn("tables_count=await asyncio.to_thread(_run_reset_tx, step_box)", self.source)
        self.assertIn('"vault_audit", "v12_audit_events", "admin_log", "schema_migrations"', self.source)
        self.assertIn("_pg_foreign_key_violations(con)", self.source)
        self.assertIn("SELECT setval(seq, 1, false) FROM ", self.source)
        self.assertIn("WHERE seq IS NOT NULL", self.source)
        self.assertIn("foreign_key_violations as _pg_foreign_key_violations", self.source)
        self.assertIn("_PROTECTED_BACKUP_TAGS", self.source)
        self.assertIn("await asyncio.sleep(1.5)", self.source)
        self.assertIn("sqlite3.IntegrityError, sqlite3.OperationalError", self.source.replace("(sqlite3.OperationalError, sqlite3.IntegrityError)", "sqlite3.IntegrityError, sqlite3.OperationalError"))

    def test_pg_real_fk_check(self):
        pg_path = os.path.join(ROOT, "lamhah_pg.py")
        with open(pg_path, encoding="utf-8") as h:
            pg = h.read()
        self.assertIn("def foreign_key_violations(con):", pg)
        self.assertNotIn('return "SELECT 1 WHERE FALSE", "read", None  # ??? fake reset',
                         pg)
        self.assertIn("pg_advisory_xact_lock(918273645)", pg)
        self.assertIn("PoolTimeout", pg)
        # د8: فشل فحص الهوية لا يُخزّن نهائياً
        self.assertIn("return has\n        _META_CACHE[table] = has", pg)

    def test_backup_restore_fk_order(self):
        bk_path = os.path.join(ROOT, "lamhah_backup.py")
        with open(bk_path, encoding="utf-8") as h:
            bk = h.read()
        self.assertIn("_fk_safe_order", bk)

    def test_performance_layers(self):
        self.assertIn("_SETTINGS_TTL = 30", self.source)
        self.assertIn("def cached_counter(name, fn):", self.source)
        self.assertIn("idx_enroll_course_status ON enrollments(course_id,status)", self.source)
        self.assertIn("_PG_INDEXES", self.source)
        self.assertIn("await asyncio.to_thread(\n        build_certificate_pdf", self.source)
        self.assertIn("await asyncio.to_thread(export_csv_period, days)", self.source)
        self.assertIn("await asyncio.to_thread(backup_db, \"auto\")", self.source)

    def test_luxury_transition_completion(self):
        self.assertIn("_LUX_STALE", self.source)
        self.assertIn("_lux_track_many", self.source)
        # V14.4.0+: سقوط الإرسال المستقل ينزع الوسوم أولاً — لا رموز برمجية أبداً
        # V14.8.1: مسار السقوط نفسه يحمل protect_content (فتح شاشات المشاركة والإحالة)
        self.assertIn("await bot.send_message(chat_id=chat_id, text=_strip_html_tags(text)", self.source)
        self.assertIn("protect_content=protect_content)", self.source)
        # شاشات المدربين عبر الانتقال الفاخر (بطاقة ملكية)
        self.assertIn('elite_card("استوديو البرامج التعليمية"', self.source)

    def test_security_fixes(self):
        self.assertIn("_e = ui.esc", self.source)
        self.assertIn('bind_host = (os.getenv("LAMHAH_VERIFY_BIND") or "127.0.0.1").strip()', self.source)
        self.assertIn("from dotenv import load_dotenv as _load_dotenv", self.source)
        self.assertIn("def _like_escape(term", self.source)
        self.assertIn('f"%{_like_escape(term)}%"', self.source)

    def test_single_error_notifier(self):
        self.assertNotIn("app.add_error_handler(error_handler)", self.source)
        self.assertIn("isinstance(err0, (_tg_errors.NetworkError, _tg_errors.TimedOut, _tg_errors.Conflict))", self.source)

    def test_maintenance_loud_and_features(self):
        self.assertIn('raise RuntimeError(\n                "جدولة المهام غير متاحة', self.source)
        self.assertIn("_AI_DAILY", self.source)
        self.assertIn("last_backup_verify_day", self.source)
        self.assertIn("python-telegram-bot[job-queue]==22.8", open(os.path.join(ROOT, "requirements.txt")).read())

    def test_version_and_reserved_states(self):
        # الإصدار الحالي مع الحفاظ على إصلاحات V14.5.0 (عزل الإشعارات + ابدأ كمدرب)
        # و V14.6.1 (إضافة المكتبة والمسارات بعد التصفير + شفاء الحالات العالقة)
        # و V14.7.0 (أزرار الإضافة الدائمة + الإعلان للجميع + حارس الإدارة الواثق)
        # و V14.8.0 (المراحل الملكية 1-3 + زر الاستكمال + المشاركة + الأقسام الجديدة)
        # و V14.8.1 (فتح المشاركة والإحالة للنسخ وإعادة التوجيه)
        # و V15.0.1 (ألوان الأزرار الأصلية style + إظهار الإصدار في معلومات النظام + إصلاح ROUND على PostgreSQL)
        # و V15.1.0 (نظام وسائل الدفع الملكي: فئات محلية/دولية/عامة + نسخ بلمسة + هاتف المودع)
        # و V15.1.1 (إعدادات التحكم: مفتاح فتح/إغلاق حماية لقطة الشاشة)
        self.assertIn('VERSION = "15.1.1"', self.source)
        self.assertIn("V15.1.1", open(os.path.join(ROOT, "main.py"), encoding="utf-8").read())
        self.assertIn("_ps_payload_valid", self.source)

    def test_catalog_html_exists_and_wired(self):
        """V14.3.0 العلاج الجذري لعدم استجابة «استكشف الدورات»: الدالة موجودة في ui ومسجّلة الاستخدام."""
        ui_src = open(os.path.join(ROOT, "lamhah_ui.py"), encoding="utf-8").read()
        self.assertIn("def courses_catalog_html", ui_src)
        self.assertIn("ui.courses_catalog_html", self.source)

    def test_library_paths_buttons_routed(self):
        """V14.3.0: أزرار إدارة المكتبة والمسارات مسجلة في الموجّه بصلاحية المكتبة."""
        for required in ('("libadd", libadd_cb)', '("libx:", libx_cb)',
                         '("pthnew", pthnew_cb)', '("pthadd", pthadd_cb)',
                         '("pthx:", pthx_cb)',
                         '"libadd": "library"', '"pthx:": "library"'):
            self.assertIn(required, self.source, f"زر بلا مسار: {required}")

    def test_speed_cache_wiring(self):
        """V14.3.0 بسرعة البرق: كاش الدور/الطالب مع إبطال تلقائي عند أي كتابة."""
        for required in ("_STU_CACHE", "_ROLE_CACHE", "def forget_student",
                         "_maybe_invalidate_students", "_lux_cleanup_later",
                         "asyncio.create_task(_lux_cleanup_later"):
            self.assertIn(required, self.source, f"جزء تسريع مفقود: {required}")

    def test_exam_answer_privacy_and_retake_gate(self):
        """V14.2.0: الإجابة الصحيحة مخفية أبداً عند الخطأ، والإعادة بموافقة الإدارة أو الرسوم."""
        # 1) لا إعادة مباشرة ولا مسار exretry إطلاقاً
        self.assertNotIn("async def exretry_cb", self.source)
        self.assertNotIn("exretry:", self.source)
        # 2) تغذية الإجابة: عند الخطأ لا تُكشف الإجابة الصحيحة في كتلة exam_answer_cb
        #    (نبحث عن نمط الكشف الفعلي «الإجابة الصحيحة:» — الاختبار الحيقي أسفل الملف
        #    يضمن كذلك أن نص الخيار الصحيح نفسه لا يظهر أبداً)
        i = self.source.index("async def exam_answer_cb")
        block = self.source[i:self.source.index("async def exam_finish_cb")]
        self.assertIn("إجابة غير صحيحة", block)
        self.assertNotIn("الإجابة الصحيحة:", block)
        self.assertNotIn("الإجابة الصحيحة:</b>", block)
        self.assertIn("لا تُظهر أثناء الاختبار ولا بعده", block)
        # 3) مراجعة ما بعد التسليم: بلا سطر «الصحيحة» إطلاقاً
        j = self.source.index("مراجعة إجابات الطالب بعد الانتهاء")
        rv_block = self.source[j:self.source.index("kb = _retake_result_kb")]
        self.assertNotIn("✔️ الصحيحة", rv_block)
        self.assertIn("الإجابات الصحيحة لا تُعرض", rv_block)
        # 4) بوابة الإعادة: طلب + قرار إدارة + رسوم، مسجلة في الموجّه
        for required in ("async def exrq_cb", '("exrq:", exrq_cb)',
                         "async def exrr_cb", '("exrr:", exrr_cb)',
                         "async def expay_cb", '("expay:", expay_cb)',
                         "async def exrlist_cb", '("exrlist", exrlist_cb)',
                         "async def exrfee_cb", '("exrfee", exrfee_cb)',
                         "CREATE TABLE IF NOT EXISTS exam_retake_requests",
                         "exam_retake_requests SET used=1",
                         # V14.4.0+: بوابة الإعادة ثلاثية المسارات بالصياغة الحالية
                         "📨 طلب موافقة الإدارة",
                         "أو أرسل طلب إعادة وستصلك موافقة الإدارة هنا فور الاعتماد"):
            self.assertIn(required, self.source, f"جزء مفقود من بوابة الإعادة: {required}")
        # 5) مسار طلبات الإعادة ورسومها محمي بصلاحية الاختبارات
        self.assertIn('"exrr:": "exams", "exrlist": "exams", "exrfee": "exams"', self.source)
        # 6) الجدول موجود في مخطط PostgreSQL أيضاً (الإصلاح الذاتي عند الإقلاع)
        schema_sql = open(os.path.join(ROOT, "sql", "01_schema.sql"), encoding="utf-8").read()
        self.assertIn("CREATE TABLE IF NOT EXISTS exam_retake_requests", schema_sql)

    def test_subscriptions_buttons_first(self):
        """مركز العضويات الفاخرة: أزرار عضويات ملكية لا نصوص."""
        self.assertIn('elite_card("مركز العضويات الفاخرة"', self.source)
        self.assertIn("subspreview:{p['id']}", self.source)
        self.assertIn('callback_data="noop"', self.source)



class FakeMsg:
    def __init__(self, text=None):
        self.text = text
        self.sent = []

    async def reply_text(self, text, reply_markup=None, **kw):
        self.sent.append(str(text))
        return type("S", (), {"message_id": len(self.sent) + 1})()


class V14RuntimeFlowTests(unittest.TestCase):
    """فحوص تدفق حقيقية على قاعدة مؤقتة."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="lamhah_v14_")
        cls.A = _fresh_module(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_cancel_during_confirm_clears_session(self):
        """أ6: كتابة «إلغاء» في شاشة التأكيد تفرغ الجلسة ولا يعمل حفظ لاحق."""
        A = self.A
        ctx = type("C", (), {"user_data": {"cc": {"title": "دورة اختبار التأكيد", "by": "admin"}}})()
        msg = FakeMsg("إلغاء")
        upd = type("U", (), {"message": msg, "effective_user": type("E", (), {"id": A.ADMIN_ID})(),
                             "effective_chat": type("Chat", (), {"id": A.ADMIN_ID})()})()
        async def flow():
            state = await A.cc_confirm_text(upd, ctx)
            return state
        state = asyncio.run(flow())
        self.assertEqual(state, A.ConversationHandler.END)
        self.assertIsNone(ctx.user_data.get("cc"))

    def test_menu_press_during_lesson_flow_exits_clean(self):
        """هـ5: زر قائمة داخل محادثة الدروس يخرج بأمان دون حفظ «إلغاء» كعنوان."""
        A = self.A
        ctx = type("C", (), {"user_data": {"la": {"course_id": None, "assets": []}}})()
        msg = FakeMsg("🎓 دوراتي")
        upd = type("U", (), {"message": msg, "effective_user": type("E", (), {"id": A.ADMIN_ID})(),
                             "effective_chat": type("Chat", (), {"id": A.ADMIN_ID})()})()
        async def flow():
            return await A.la_title(upd, ctx)
        state = asyncio.run(flow())
        self.assertEqual(state, A.ConversationHandler.END)
        self.assertIsNone(ctx.user_data.get("la"))

    def test_content_edit_rejects_cancel_as_data(self):
        """لا يُحفظ «إلغاء» كعنوان وحدة أثناء التعديل."""
        A = self.A
        ctx = type("C", (), {"user_data": {"lamhah_content_edit": {
            "kind": "module_title", "course_id": 1, "object_id": 1, "telegram_id": A.ADMIN_ID}}})()
        msg = FakeMsg("إلغاء")
        upd = type("U", (), {"message": msg, "effective_user": type("E", (), {"id": A.ADMIN_ID})()})()
        handled = asyncio.run(A._content_edit_text(upd, ctx))
        self.assertTrue(handled)
        self.assertIsNone(ctx.user_data.get("lamhah_content_edit"))

    def test_elite_card_is_luxury_html(self):
        """البطاقة الملكية تُرجع EliteHTML يحوي إيموجي وعريضاً وblockquote ويهرّب الخام."""
        A = self.A
        card = A.elite_card("عنوان فاخر", "وصف", [A.elite_stat("الملكي", "القيمة", "👑"), "نص خام <خطر>"],
                            ["سطر إرشادي"], "تذييل", icon="👑")
        self.assertIsInstance(card, A.EliteHTML)
        self.assertIn("👑 <b>عنوان فاخر</b>", card)
        self.assertIn("<blockquote>", card)
        self.assertIn("<b>الملكي:</b>", card)
        # الخام يُهرَّب إلزامياً
        self.assertIn("نص خام &lt;خطر&gt;", card)
        self.assertNotIn("نص خام <خطر>", card)


    def test_reset_preserves_audit_tables(self):
        """ب7: سجلات التدقيق وسجل الترحيلات تنجو من التصفير."""
        A = self.A
        A.q("INSERT INTO admin_log(admin_id,action,target,details,created_at) VALUES(?,?,?,?,?)",
            (A.ADMIN_ID, "v14_test", "", "", A.now()))
        step_box = ["x"]
        tables = A._run_reset_tx(step_box)
        self.assertGreater(tables, 40)
        self.assertGreaterEqual(A.q("SELECT COUNT(*) c FROM admin_log", (), "one")["c"], 1)
        self.assertGreaterEqual(A.q("SELECT COUNT(*) c FROM schema_migrations", (), "one")["c"], 1)

    def test_prune_protects_reset_backups(self):
        """ب8: نسخ ما قبل التصفير المحمية لا تُحذف من الاحتفاظ."""
        A = self.A
        bdir = os.path.join(self.tmp, "backups")
        os.makedirs(bdir, exist_ok=True)
        paths = []
        for i in range(20):
            p = os.path.join(bdir, f"lamhah_auto_{i:020d}.sqlite3")
            open(p, "w").write("x")
            paths.append(p)
        prot = os.path.join(bdir, "lamhah_vault_before_full_academy_reset_0001.sqlite3")
        open(prot, "w").write("keep me")
        A._prune_backups(sorted(paths + [prot]))
        self.assertTrue(os.path.exists(prot), "النسخة المحمية حُذفت — وعد التصفير ينكسر")

    def test_identity_card_luxury_html(self):
        """بطاقة الدورة للطالب بهوية ملكية فاخرة: إيموجي + عريض + blockquote."""
        A = self.A
        course = {"id": 0, "title": "دورة الهوية", "description": "وصف", "goals": "هدف أول",
                  "level": "beginner", "price": 0, "duration_hours": 0, "sub_tier": None,
                  "cover_file_id": None, "is_published": 1, "instructor_id": None,
                  "seats": 0, "reg_from": "", "reg_to": "", "archived": 0}
        html = A.ui.course_card_html(course, {"instructor": "مدرب", "lessons_n": 3, "modules_n": 1})
        self.assertIn("🎓 <b>دورة الهوية</b>", html)
        self.assertIn("<blockquote>", html)
        self.assertIn("<b>مدرب</b>", html)
        self.assertIn("🎯 مخرجات التعلم", html)

    def test_catalog_page_callbacks_registered(self):
        A = self.A
        data = {p for p, _f in A.ROUTES}
        self.assertIn("cat:", data)
        self.assertIn("asgl:", data)
        self.assertIn("libi:", data)

    def test_reset_lock_flag_exists(self):
        self.assertIsInstance(self.A._RESET_RUNNING, bool)


class FakeBot:
    """بوت زائف يلتقط ما يُرسل — لفحص تدفقات الاختبارات كاملة."""

    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, reply_markup=None, **kw):
        self.sent.append(str(text))
        return type("M", (), {"message_id": len(self.sent) + 500, "chat_id": chat_id})()

    async def send_chat_action(self, *a, **kw):
        return True

    async def delete_message(self, chat_id, message_id):
        return True


class FakeQryMsg:
    def __init__(self, chat_id=777):
        self.chat_id = chat_id
        self.sent = []
        self.markups = []

    async def reply_text(self, text, reply_markup=None, **kw):
        self.sent.append(str(text))
        self.markups.append(reply_markup)
        return type("S", (), {"message_id": len(self.sent) + 1})()


class FakeQry:
    def __init__(self, data, uid):
        self.data = data
        self.from_user = type("FU", (), {"id": uid, "first_name": "مختبِر"})()
        self.message = FakeQryMsg()
        self.alerts = []

    async def answer(self, text=None, show_alert=False):
        self.alerts.append((text, show_alert))


class FakeCtx:
    def __init__(self):
        self.user_data = {}
        self.bot = FakeBot()


def _fake_update(qry):
    return type("UP", (), {"callback_query": qry,
                           "effective_user": type("E", (), {"id": qry.from_user.id})()})()


class V14RetakeGateTests(unittest.TestCase):
    """V14.2.0 — تدفق حقيقي كامل: سرية الإجابة + بوابة الإعادة بالموافقة والرسوم."""

    STU_TG = 888001

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="lamhah_v14_gate_")
        cls.A = _fresh_module(cls.tmp)
        A = cls.A
        A.q("INSERT INTO courses(title,description,goals,level,price,duration_hours,created_at) "
            "VALUES('دورة بوابة الإعادة','', '', 'beginner',0,0,?)", (A.now(),))
        row = A.q("SELECT id FROM courses ORDER BY id DESC LIMIT 1", (), "one")
        cls.cid = row["id"]
        A.q("INSERT INTO exams(course_id,title,duration_minutes,pass_score,max_attempts,is_final,"
            "created_by,created_at) VALUES(?,'اختبار البوابة',0,60,0,0,NULL,?)", (cls.cid, A.now()))
        erow = A.q("SELECT id FROM exams ORDER BY id DESC LIMIT 1", (), "one")
        cls.eid = erow["id"]
        # سؤال واحد: الخيار الأول «صنعاء» هو الصحيح — سرّيته هي موضوع الاختبار
        A.q("INSERT INTO exam_questions(exam_id,qtype,question,options,correct,position) "
            "VALUES(?,'mcq','ما عاصمة اليمن؟','صنعاء\nعدن\nتعز',0,0)", (cls.eid,))
        A.q("INSERT INTO students(telegram_id,username,full_name,created_at,role,account_state,is_banned,lang) "
            "VALUES(?,'','طالب البوابة',?,'student','active',0,'ar')", (cls.STU_TG, A.now()))
        srow = A.q("SELECT id FROM students WHERE telegram_id=?", (cls.STU_TG,), "one")
        cls.sid = srow["id"]
        A.q("INSERT INTO enrollments(student_id,course_id,created_at,status,source) "
            "VALUES(?,?,?,'active','free')", (cls.sid, cls.cid, A.now()))

    def test_01_first_attempt_free_and_wrong_answer_hides_correct(self):
        """المحاولة الأولى حرة، وعند الخطأ لا يظهر النص الصحيح إطلاقاً."""
        A = self.A
        ctx = FakeCtx()
        qry = FakeQry(f"exs:{self.eid}", self.STU_TG)
        asyncio.run(A.exs_cb(_fake_update(qry), ctx))
        n = A.q("SELECT COUNT(*) AS c FROM exam_attempts WHERE exam_id=?", (self.eid,), "one")["c"]
        self.assertEqual(n, 1, "المحاولة الأولى يجب أن تبدأ بحرية")
        att = A.q("SELECT id FROM exam_attempts ORDER BY id DESC LIMIT 1", (), "one")["id"]
        # الإجابة بالخيار الثاني (خطأ) — الخيار الأول هو الصحيح
        qry2 = FakeQry(f"exa:{self.eid}:{att}:0:1", self.STU_TG)
        asyncio.run(A.exam_answer_cb(_fake_update(qry2), ctx))
        feedback = "\n".join(qry2.message.sent) + "\n" + "\n".join(ctx.bot.sent)
        self.assertIn("إجابة غير صحيحة", feedback, "يجب أن يظهر إشعار الخطأ")
        self.assertNotIn("صنعاء", feedback, "تسريب! ظهرت الإجابة الصحيحة للطالب")
        # المحاولة اكتملت تلقائياً (سؤال واحد) — النتيجة والمراجعة بلا كشف أيضاً
        att_row = A.q("SELECT * FROM exam_attempts WHERE id=?", (att,), "one")
        self.assertIsNotNone(att_row["finished_at"], "المحاولة تسلّمت تلقائياً بعد آخر سؤال")
        self.assertEqual(att_row["correct_count"], 0)
        self.assertNotIn("صنعاء", "\n".join(ctx.bot.sent), "تسريب في بطاقة النتيجة أو المراجعة")

    def test_02_retake_blocked_without_approval(self):
        """الإعادة المباشرة محجوبة: بطاقة البوابة تظهر ولا تُنشأ محاولة جديدة."""
        A = self.A
        ctx = FakeCtx()
        qry = FakeQry(f"exs:{self.eid}", self.STU_TG)
        asyncio.run(A.exs_cb(_fake_update(qry), ctx))
        n = A.q("SELECT COUNT(*) AS c FROM exam_attempts WHERE exam_id=?", (self.eid,), "one")["c"]
        self.assertEqual(n, 1, "لا يجوز إنشاء محاولة جديدة دون اعتماد")
        gate = "\n".join(qry.message.sent)
        # V14.4.0+: بوابة الإعادة ثلاثية المسارات — الطلب يصل للإدارة بموافقة بضغطة
        self.assertIn("بوابة إعادة الاختبار الملكية", gate, "بطاقة البوابة يجب أن تظهر")
        self.assertIn("أو أرسل طلب إعادة", gate, "مسار موافقة الإدارة مذكور على البطاقة")
        # زر الطلب موجود على البطاقة (الأزرار في markup لا في النص)
        markup = qry.message.markups[-1] if qry.message.markups else None
        btns = [b.text for row in (markup.inline_keyboard if markup else []) for b in row]
        self.assertIn("📨 طلب موافقة الإدارة", btns, "زر طلب الإعادة يجب أن يظهر على بوابة الحجب")

    def test_03_request_then_admin_approval_then_retake(self):
        """طلب الإعادة يصل للإدارة، والموافقة تفتح إعادة واحدة تُستهلك عند البدء."""
        A = self.A
        # الطالب يطلب الإعادة
        qry = FakeQry(f"exrq:{self.eid}", self.STU_TG)
        asyncio.run(A.exrq_cb(_fake_update(qry), ctx := FakeCtx()))
        req = A.q("SELECT * FROM exam_retake_requests ORDER BY id DESC LIMIT 1", (), "one")
        self.assertEqual(req["status"], "pending")
        self.assertEqual(req["student_id"], self.sid)
        # الإدارة توافق
        admin_qry = FakeQry(f"exrr:{req['id']}:ok", A.ADMIN_ID)
        asyncio.run(A.exrr_cb(_fake_update(admin_qry), FakeCtx()))
        req = A.q("SELECT * FROM exam_retake_requests WHERE id=?", (req["id"],), "one")
        self.assertEqual(req["status"], "approved")
        self.assertEqual(req["used"], 0)
        # الطالب يبدأ الإعادة المعتمدة
        ctx2 = FakeCtx()
        qry2 = FakeQry(f"exs:{self.eid}", self.STU_TG)
        asyncio.run(A.exs_cb(_fake_update(qry2), ctx2))
        n = A.q("SELECT COUNT(*) AS c FROM exam_attempts WHERE exam_id=?", (self.eid,), "one")["c"]
        self.assertEqual(n, 2, "الإعادة المعتمدة بدأت فعلاً")
        req = A.q("SELECT * FROM exam_retake_requests WHERE id=?", (req["id"],), "one")
        self.assertEqual(req["used"], 1, "الاعتماد استُهلك عند بدء الإعادة")

    def test_04_open_attempt_resumes_without_new_credit(self):
        """المحاولة الجارية المفتوحة تُستأنف ولا تحتاج اعتماداً جديداً."""
        A = self.A
        n_before = A.q("SELECT COUNT(*) AS c FROM exam_attempts WHERE exam_id=?", (self.eid,), "one")["c"]
        ctx = FakeCtx()
        qry = FakeQry(f"exs:{self.eid}", self.STU_TG)
        asyncio.run(A.exs_cb(_fake_update(qry), ctx))
        n_after = A.q("SELECT COUNT(*) AS c FROM exam_attempts WHERE exam_id=?", (self.eid,), "one")["c"]
        self.assertEqual(n_after, n_before, "لا محاولة جديدة — استئناف فقط")
        self.assertIn("استأنفنا", "\n".join(qry.message.sent))

    def test_05_after_retake_gate_blocks_again_and_fee_path(self):
        """بعد الإعادة: البوابة تحجب مجدداً، ورسوم الإعادة (0 = معطلة) لا تظهر كزر."""
        A = self.A
        att = A.q("SELECT id FROM exam_attempts WHERE finished_at IS NULL ORDER BY id DESC LIMIT 1", (), "one")["id"]
        A.q("UPDATE exam_attempts SET finished_at=?, score=0, total=1, correct_count=0, passed=0 WHERE id=?",
            (A.now(), att))
        ctx = FakeCtx()
        qry = FakeQry(f"exs:{self.eid}", self.STU_TG)
        asyncio.run(A.exs_cb(_fake_update(qry), ctx))
        self.assertIn("أو أرسل طلب إعادة", "\n".join(qry.message.sent))
        # الرسوم الافتراضية معطلة: لا زر دفع في بطاقة البوابة
        markup = qry.message.markups[-1] if qry.message.markups else None
        btns = [b.text for row in (markup.inline_keyboard if markup else []) for b in row]
        self.assertTrue(all("رسوم" not in (b or "") for b in btns),
                        "الرسوم معطلة (0) فلا يجوز ظهور زر الدفع")
        # تفعيل الرسوم يفتح زر الدفع في بوابة الإعادة
        A.set_setting("exam_retake_fee", "150")
        ctx2 = FakeCtx()
        qry2 = FakeQry(f"exs:{self.eid}", self.STU_TG)
        asyncio.run(A.exs_cb(_fake_update(qry2), ctx2))
        markup2 = qry2.message.markups[-1] if qry2.message.markups else None
        btns2 = [b.text for row in (markup2.inline_keyboard if markup2 else []) for b in row]
        self.assertTrue(any("150" in (b or "") for b in btns2), "زر الإعادة المدفوعة يجب أن يظهر عند تفعيل الرسوم")
        # طلب الإعادة المدفوعة يخصم من المحفظة ويفتح اعتماداً فورياً
        A.wallet_add(self.sid, "adjust", 500, "available", note="شحن اختباري")
        qry3 = FakeQry(f"expay:{self.eid}", self.STU_TG)
        asyncio.run(A.expay_cb(_fake_update(qry3), FakeCtx()))
        avail, _, _ = A.wallet_summary(self.sid)
        self.assertEqual(avail, 350.0, "خُصصت رسوم 150 من رصيد 500")
        req = A.q("SELECT * FROM exam_retake_requests WHERE status='paid' ORDER BY id DESC LIMIT 1", (), "one")
        self.assertIsNotNone(req, "سُجل اعتماد مدفوع")
        ctx3 = FakeCtx()
        qry4 = FakeQry(f"exs:{self.eid}", self.STU_TG)
        asyncio.run(A.exs_cb(_fake_update(qry4), ctx3))
        req = A.q("SELECT * FROM exam_retake_requests WHERE id=?", (req["id"],), "one")
        self.assertEqual(req["used"], 1, "الاعتماد المدفوع استُهلك عند البدء")
        A.set_setting("exam_retake_fee", "0")


if __name__ == "__main__":
    unittest.main(verbosity=2)
