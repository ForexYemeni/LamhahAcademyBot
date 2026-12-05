# -*- coding: utf-8 -*-
"""سياسات V15.0.0 الملكية — تحرس كل إصلاحات التدقيق الشامل إلى الأبد."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "lamhah_academy.py").read_text(encoding="utf-8")
PG = (ROOT / "lamhah_pg.py").read_text(encoding="utf-8")
SCHEMA = (ROOT / "sql" / "01_schema.sql").read_text(encoding="utf-8")


class WalletWithdrawalPolicyTests(unittest.TestCase):
    def test_wallet_add_returns_txid(self):
        """C1: سحب الإحالة يعمل — wallet_add يعيد معرف الحركة دائماً."""
        start = SOURCE.index("def wallet_add(")
        end = SOURCE.index("def wallet_summary(")
        block = SOURCE[start:end]
        self.assertIn("return con.execute(_sql, _args).lastrowid", block)
        self.assertIn("return q(_sql, _args)", block)


class AccessGuardPolicyTests(unittest.TestCase):
    def test_callback_router_blocks_banned(self):
        """A1: بوابة الحظر في موجّه الأزرار — المحظور لا يلمس زراً إطلاقاً."""
        start = SOURCE.index("async def cb_router(")
        block = SOURCE[start:start + 2500]
        self.assertIn("if is_banned(qry.from_user.id):", block)

    def test_cnotif_is_admin_only(self):
        """A2: بث الإشعار الإعلاني للإدارة فقط + على مستوى الموجّه أيضاً."""
        start = SOURCE.index("async def cnotif_cb(")
        block = SOURCE[start:start + 900]
        self.assertIn("if not is_admin(qry.from_user.id):", block)
        self.assertIn('"cnotif:": "courses"', SOURCE)

    def test_grading_is_teachers_only_with_ownership(self):
        """A3: التقييم للمدربين المالكين فقط — فتح وحفظ."""
        start = SOURCE.index("async def asgrade_cb(")
        block = SOURCE[start:start + 600]
        self.assertIn("if not can_teach(qry.from_user.id):", block)
        self.assertIn("_can_manage_course(update.effective_user.id, a[\"course_id\"])", SOURCE)

    def test_attendance_report_is_private(self):
        """A4: تقرير الحضور للمدرب المالك والإدارة فقط."""
        start = SOURCE.index("async def attrep_cb(")
        block = SOURCE[start:start + 800]
        self.assertIn("can_teach(qry.from_user.id)", block)
        self.assertIn("_can_manage_course(qry.from_user.id, sess[\"course_id\"])", block)

    def test_applyins_cannot_demote_staff(self):
        """M20: زر التقديم القديم لا يُسقط دور مدرب/مشرف نشط."""
        start = SOURCE.index("async def applyins_cb(")
        block = SOURCE[start:start + 900]
        self.assertIn('role in ("instructor", "supervisor", "admin")', block)
        self.assertIn("clear_pseudo(context)", block)


class ExamIntegrityPolicyTests(unittest.TestCase):
    def test_exam_start_is_atomic(self):
        """A5: البدء داخل tx مع UPDATE ... AND used=0 + فهرس UNIQUE جزئي."""
        start = SOURCE.index("async def exs_cb(")
        block = SOURCE[start:start + 6500]
        self.assertIn("with tx() as con:", block)
        self.assertIn("AND used=0", block)
        self.assertIn("raise _StartRace()", block)
        self.assertIn("ux_attempts_open", SCHEMA)

    def test_attendance_cert_exempt_from_progress_gate(self):
        """A6: شهادة الحضور لا تُحتجز خلف بوابة 100%."""
        start = SOURCE.index("def issue_certificate(")
        block = SOURCE[start:start + 1200]
        self.assertIn('if kind != "attendance":', block)

    def test_late_submission_never_passes(self):
        """M19: التسليم المتأخر لا يُحتسب ناجحاً ولا يمنح شهادة."""
        start = SOURCE.index("async def _finish_exam(")
        block = SOURCE[start:start + 2200]
        self.assertIn("and not timed_out", block)

    def test_question_delete_blocked_with_open_attempts_and_renumbers(self):
        """M18: الحذف مغلق أثناء محاولات مفتوحة + إعادة ترقيم فعلية."""
        start = SOURCE.index("async def exqdel2_cb(")
        block = SOURCE[start:start + 1400]
        self.assertIn("finished_at IS NULL", block)
        self.assertIn("UPDATE exam_questions SET position=?", block)

    def test_button_path_blocks_duplicate_questions(self):
        """M18ب: فحص التكرار في مسار الأزرار مثل مسار النص."""
        start = SOURCE.index("async def ec_correct_pick_cb(")
        block = SOURCE[start:start + 1200]
        self.assertIn("هذا السؤال مكرر", block)

    def test_leaderboard_needs_enrollment_and_has_back(self):
        """M23: لوحة الترتيب للمسجلين فقط + زر عودة."""
        start = SOURCE.index("async def exam_lb_cb(")
        block = SOURCE[start:start + 1800]
        self.assertIn("is_enrolled", block)
        self.assertIn('callback_data=f"exi:{eid}"', block)


class OrphanCleanupPolicyTests(unittest.TestCase):
    def test_student_delete_cleans_wallet_retakes_notes_chat(self):
        """M8: حذف الطالب يمحو كل ما يتبعه — لا أوراق يتيمة."""
        start = SOURCE.index("def _delete_student_safely(")
        block = SOURCE[start:start + 4000]
        for needle in ("exam_retake_requests", "lesson_notes", "academy_chat_threads",
                       "referral_payout_methods"):
            self.assertIn(needle, block)

    def test_course_delete_cleans_retake_requests(self):
        """M9: حذف الدورة يمحو اعتمادات الإعادة لاختباراتها."""
        start = SOURCE.index("def _delete_course_safely(")
        block = SOURCE[start:start + 4000]
        self.assertIn('d("exam_retake_requests", "exam_id", exam_id)', block)


class PerformancePolicyTests(unittest.TestCase):
    def test_hot_paths_run_off_loop(self):
        """M1: بطاقة الدورة ومركز التعلم والوحدة والدرس في خيوط عامل."""
        self.assertIn("await asyncio.to_thread(_course_card_sync", SOURCE)
        self.assertIn("await asyncio.to_thread(_mods_sync", SOURCE)
        self.assertIn("await asyncio.to_thread(_modl_sync", SOURCE)
        self.assertIn("await asyncio.to_thread(_les_sync", SOURCE)

    def test_module_lessons_bulk_assets(self):
        """M2: مرفقات الوحدة باستعلام مجمّع واحد."""
        self.assertIn("def lesson_assets_bulk(", SOURCE)
        self.assertIn("lesson_assets_bulk([l[\"id\"] for l in all_lessons])", SOURCE)

    def test_pool_matches_concurrency(self):
        """M3: المسبح 32 مع فحص صحة عند السحب ومهلة صريحة."""
        self.assertIn('os.getenv("LAMHAH_PG_POOL_MAX", "32")', PG)
        self.assertIn("timeout=8", PG)
        self.assertIn("ConnectionPool.check_connection", PG)

    def test_send_exam_question_accepts_prefetched(self):
        """M14: لا تحميل مزدوج لأسئلة الاختبار مع كل إجابة."""
        self.assertIn("async def _send_exam_question(bot, chat_id, exam, idx, att_id, qs=None):", SOURCE)


class MoneyCouponPolicyTests(unittest.TestCase):
    def test_coupon_unique_per_student_with_cap(self):
        """M13: الكوبون مرة واحدة للطالب + سقف خصم ملكي."""
        start = SOURCE.index("async def payc_cb(") if "async def payc_cb(" in SOURCE else SOURCE.index("coupon_start_cb")
        self.assertIn("الكوبون مرة واحدة لكل طالب", SOURCE)
        self.assertIn('get_setting("coupon_max_percent", "50")', SOURCE)

    def test_coupon_exhaustion_aborts_approval(self):
        """M13ب: استنفاد الكوبون يُجهض الاعتماد داخل المعاملة — لا خسارة صامتة."""
        self.assertIn("raise _CouponExhausted(", SOURCE)
        self.assertIn("except _CouponExhausted:", SOURCE)
        self.assertNotIn("WHERE code=? AND active=1 AND (max_uses=0 OR used_count<max_uses)\") ,\n", SOURCE)

    def test_seats_guard_atomic(self):
        """M25: الالتحاق الذري + إجهاض الاعتماد عند امتلاء المقاعد."""
        self.assertIn("def enroll_with_seat_guard(", SOURCE)
        self.assertIn("raise _SeatsFull()", SOURCE)
        self.assertIn("except _SeatsFull:", SOURCE)

    def test_money_rounded_at_write_and_summary(self):
        """M14: تقريب نقدي عند الكتابة والملخص معاً."""
        self.assertIn("amount = round(float(amount), 2)", SOURCE)
        self.assertIn("ROUND(SUM(amount),2)", SOURCE)


class RestoreResetPolicyTests(unittest.TestCase):
    def test_writes_paused_during_restore_and_reset(self):
        """A8: نافذة الاستعادة/التصفير مغلقة — q() وtx() مرفوضان أثناءها."""
        self.assertIn("_RESTORE_ACTIVE", SOURCE)
        self.assertIn('raise RuntimeError("جارٍ تنفيذ استعادة/تصفير قاعدة البيانات', SOURCE)
        block = SOURCE[SOURCE.index("def _pg_restore_json("):SOURCE.index("def _pg_restore_json_impl(")]
        self.assertIn("_set_restore(True)", block)

    def test_restore_lifts_statement_timeout(self):
        """A8ب: الاستعادة الكبيرة لا تموت على 45 ثانية."""
        self.assertIn("SET LOCAL statement_timeout=0", SOURCE)

    def test_reset_preserves_plans_faq_coupons_supervisors(self):
        """توجيه المالك الدائم: التصفير لا يمحو الخطط/الأسئلة/الكوبونات/المشرفين."""
        block = SOURCE[SOURCE.index("def _run_reset_tx_impl("):]
        self.assertIn('"faqs", "coupons", "sub_plans"', block)
        self.assertIn("NOT IN ('admin','supervisor')", SOURCE)


class BroadcastNotificationPolicyTests(unittest.TestCase):
    def test_notify_honors_retryafter(self):
        """LOW2: الإشعار المفرد ينتظر الحظر ويعيد المحاولة."""
        start = SOURCE.index("async def notify(")
        block = SOURCE[start:start + 2600]
        self.assertIn("except _terr.RetryAfter as exc:", block)

    def test_broadcast_all_excludes_banned(self):
        """LOW3: «الجميع» = كل الحيّين بلا المحظورين."""
        self.assertIn("NOT IN ('banned','deleted')", SOURCE)

    def test_whatsnew_flag_set_before_broadcast(self):
        """LOW6: لا بث مزدوج عند انهيار منتصف البث."""
        start = SOURCE.index("async def whatsnew_job(")
        block = SOURCE[start:start + 2000]
        self.assertLess(block.index('set_setting("whatsnew_last_version"'),
                        block.index("await broadcast_all"))

    def test_protected_backup_tags_complete(self):
        """LOW5: نسخ الأمان قبل الاستعادة/الحذف لا تُقلّم أبداً."""
        self.assertIn('"before_restore", "before_course_delete", "before_student_delete"', SOURCE)


class BrandPolishPolicyTests(unittest.TestCase):
    def test_no_elite_membership_string_left(self):
        """LOW8: آخر أثر للعلامة القديمة محذوف من EN."""
        self.assertNotIn("Elite Membership", SOURCE)

    def test_student_free_fields_escaped_in_admin_card(self):
        """LOW13: حقول الطالب الحرة مهربّة في بطاقة الإدارة."""
        self.assertIn('_elite_esc(str(s[\'specialty\'])[:120])', SOURCE)

    def test_time_now_seconds_precision(self):
        """M17: الطوابع الزمنية بدقة الثواني — أساس ميزات الدقة المستقبلية."""
        self.assertIn('TS_FULL_FMT = "%Y-%m-%d %H:%M:%S"', SOURCE)
        self.assertIn("return datetime.now().strftime(TS_FULL_FMT)", SOURCE)

    def test_data_dir_not_tmp_on_infrlo(self):
        """A9: بيانات التشغيل دائمة لا عابرة."""
        sh = (ROOT / "infrlo_start.sh").read_text(encoding="utf-8")
        self.assertIn("$APP_DIR/data/lamhah-runtime", sh)
        self.assertNotIn("/tmp/lamhah-runtime", sh)

    def test_backup_snapshot_consistent(self):
        """M16: لقطة النسخ الاحتياطي من لحظة واحدة REPEATABLE READ."""
        self.assertIn("BEGIN SNAPSHOT REPEATABLE READ", SOURCE)
        self.assertIn("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ", PG)
        self.assertIn("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ", SOURCE)


class UniversalSearchPolicyTests(unittest.TestCase):
    def test_search_button_wired_end_to_end(self):
        """اقتراح المالك: البحث الشامل — زر + معالج + حالة + مسار."""
        self.assertIn('"search":     ("🔍 البحث الشامل", "🔍 Universal Search")', SOURCE)
        self.assertIn("async def search_view(", SOURCE)
        self.assertIn("async def ps_search(", SOURCE)
        self.assertIn('"search": search_view,', SOURCE)
        self.assertIn('"search": ps_search,', SOURCE)

    def test_cert_share_card_open_and_wired(self):
        """اقتراح المالك: بطاقة تحقق عامة قابلة للمشاركة."""
        self.assertIn("async def cshare_cb(", SOURCE)
        self.assertIn('("cshare:", cshare_cb)', SOURCE)
        start = SOURCE.index("async def cshare_cb(")
        block = SOURCE[start:start + 2200]
        self.assertIn("protect_content=False", block)

    def test_instant_rating_at_completion(self):
        """اقتراح المالك: تقييم فوري بلحظة اكتمال الدورة."""
        self.assertIn("نجومك تكتب تاريخ الأكاديمية", SOURCE)


if __name__ == "__main__":
    unittest.main()
