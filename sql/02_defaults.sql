-- =====================================================================
-- LAMHAH ACADEMY — القيم الافتراضية (إعدادات الأكاديمية ووسائل الدفع)
-- Idempotent: لا تُعدّل أي قيمة عدّلها المدير لاحقاً (ON CONFLICT DO NOTHING).
-- لا تنشئ أي بيانات وهمية: لا طلاب ولا دورات ولا باقات.
-- =====================================================================
BEGIN;

INSERT INTO academy_settings(setting_key, setting_value) VALUES('attendance_cert_min', '70')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('bot_name', 'أكاديمية لمحة')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('currency_code', 'YER')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('currency_name', 'ريال يمني')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('exam_show_answers', '1')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('exam_retake_fee', '0')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('instructor_share', '50')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('m5_legacy_quiz', '1')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('min_withdraw', '10')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('pricing_currency', 'USD')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('reward_hold_days', '3')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('reward_percent', '10')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('support_handle', '6195038575')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('v12_auto_approve_certificates', '0')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('v12_database_generation', 'fresh')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value) VALUES('welcome_text', 'أهلاً بك مجدداً يا {name} 🎓
تقدمك محفوظ، واخترت ننتظرك من «📚 الدورات التعليمية».')
    ON CONFLICT (setting_key) DO NOTHING;

INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('jeeb', 'جيب', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('jawali', 'جوالي', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('kuraimi', 'الكريمي', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('um_floos', 'أم فلوس', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('cash', 'كاش / نقداً', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('one_cash', 'ون كاش', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('saba_cash', 'سبأ كاش', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('bank_transfer', 'حوالة بنكية / صرافة', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('usdt_trc20', 'USDT — TRC20', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('usdt_erc20', 'USDT — ERC20', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('usdt_bep20', 'USDT — BEP20', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('usdt_polygon', 'USDT — Polygon', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('usdt_arbitrum', 'USDT — Arbitrum', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('usdt_ton', 'USDT — TON', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;
INSERT INTO payment_methods(method_key, method_name, payment_details, enabled, updated_at)
    VALUES('usdt_solana', 'USDT — Solana', '', 0, '2026-11-15 17:21')
    ON CONFLICT (method_key) DO NOTHING;

-- ---------- إعدادات V15.0.0 الافتراضية ----------
INSERT INTO academy_settings(setting_key, setting_value)
    VALUES('coupon_max_percent', '50')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value)
    VALUES('retake_referral_enabled', '1')
    ON CONFLICT (setting_key) DO NOTHING;
INSERT INTO academy_settings(setting_key, setting_value)
    VALUES('retake_referral_target', '10')
    ON CONFLICT (setting_key) DO NOTHING;

COMMIT;
