# -*- coding: utf-8 -*-
"""اختبارات V15.1.0 — نظام وسائل الدفع الملكي.

تتحقق ثابتاً (بلا اتصال بالشبكة أو قاعدة الإنتاج) من:
1. أعمدة البنية الجديدة (فئة الوسيلة، صاحب الحساب، رقم الحساب، الشبكة، هاتف المودع).
2. الثوابت الفاخرة: المحافظ اليمنية، الشبكات الدولية، شبكات USDT، أسماء الفئات.
3. التدفق الإداري الكامل: الفئات ← الاختيار ← صاحب الحساب ← الرقم/العنوان.
4. شاشات الطالب: بطاقة التحويل + أزرار النسخ المسجلة في الموجّه بلا صلاحية إدارية.
5. بطاقة تأكيد الدفع للإدارة مع هاتف المودع.
6. حواجز الصلاحية على كل معالجات تعديل وسائل الدفع (كانت ناقصة قبل V15.1.0).
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(ROOT, "lamhah_academy.py"), encoding="utf-8").read()
TREE = ast.parse(SRC)
FUNCS = {n.name: n for n in ast.walk(TREE)
         if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def func_src(name):
    node = FUNCS.get(name)
    if node is None:
        return ""
    start = node.lineno - 1
    end = max((n.end_lineno for n in ast.walk(node)
               if hasattr(n, "end_lineno")), default=node.end_lineno)
    return "\n".join(SRC.splitlines()[start:end])


COL = 'TEXT DEFAULT'


class V151PaymentSchemaTests(unittest.TestCase):
    def test_new_columns_registered(self):
        self.assertIn('("category", "TEXT DEFAULT \'\'")', SRC)
        self.assertIn('("account_holder", "TEXT DEFAULT \'\'")', SRC)
        self.assertIn('("account_number", "TEXT DEFAULT \'\'")', SRC)
        self.assertIn('("network", "TEXT DEFAULT \'\'")', SRC)
        self.assertIn('("payer_phone", "TEXT DEFAULT \'\'")', SRC)

    def test_category_constants(self):
        for token in ("PAY_CATEGORY_NAMES", "PAY_CATEGORY_EMOJI",
                      "LOCAL_WALLET_OPTIONS", "INTL_NETWORK_OPTIONS",
                      "CRYPTO_NETWORK_OPTIONS", "PAY_CATEGORY_ORDER",
                      "LOCAL_DEFAULT_KEYS"):
            self.assertIn(token, SRC)
        for wallet in ("جيب", "جوالي", "الكريمي", "أم فلوس", "ون كاش", "سبأ كاش"):
            self.assertIn(wallet, SRC, f"محفظة يمنية مفقودة: {wallet}")
        for net in ("وسترن يونيون", "موني جرام"):
            self.assertIn(net, SRC, f"شبكة دولية مفقودة: {net}")
        for chain in ("TRC20", "ERC20", "BEP20", "Polygon", "Arbitrum", "TON", "Solana"):
            self.assertIn(chain, SRC, f"شبكة USDT مفقودة: {chain}")


class V151AdminFlowTests(unittest.TestCase):
    def test_add_flow_steps_wired(self):
        for fn in ("pmadd_cb", "pmcat_cb", "pmpick_cb", "pmnetadd_cb",
                   "_pm_add_save", "ps_pmadd"):
            self.assertIn(fn, FUNCS, f"دالة التدفق الإداري مفقودة: {fn}")
        for frag in ('callback_data="pmcat:local"', 'callback_data="pmcat:intl"',
                     'callback_data="pmcat:crypto"', 'callback_data=f"pmpick:{cat}:{name}"',
                     'callback_data=f"pmnetadd:{net}"'):
            self.assertIn(frag, SRC, f"مقطع التدفق مفقود: {frag}")

    def test_add_flow_inserts_structured_data(self):
        body = func_src("_pm_add_save")
        for col in ("category", "account_holder", "account_number", "network", "enabled"):
            self.assertIn(col, body)

    def test_field_edit_handlers(self):
        self.assertIn("PM_FIELD_META", SRC)
        for fn in ("pmfield_cb", "ps_pm_field"):
            self.assertIn(fn, FUNCS)
        self.assertIn('"pm_field": ps_pm_field', SRC)
        # اسم العمود من قاموس مغلق — لا تلوين إدخال المستخدم في SQL
        self.assertIn("SET {field}=?", func_src("ps_pm_field"))

    def test_admin_guards_added(self):
        for fn in ("pmd_cb", "pmc_cb", "pmf_cb", "pmx2_cb"):
            self.assertIn("is_admin", func_src(fn),
                          f"حارس الصلاحية مفقود في {fn}")
        for fn in ("ps_pm_details", "ps_pm_currencies", "ps_pm_fee", "ps_pm_field"):
            self.assertIn("is_admin", func_src(fn),
                          f"حارس الصلاحية مفقود في {fn}")


class V151StudentFlowTests(unittest.TestCase):
    def test_copy_buttons_and_routes(self):
        for fn in ("pmcopy_cb", "pmcopyh_cb", "pay_copy_kb"):
            self.assertIn(fn, FUNCS)
        self.assertIn('("pmcopy:", pmcopy_cb)', SRC)
        self.assertIn('("pmcopyh:", pmcopyh_cb)', SRC)
        # أزرار النسخ متاحة للجميع: ليست في حارس الصلاحيات الإدارية
        self.assertNotIn('"pmcopy": "payments"', SRC)
        self.assertNotIn('"pmcopyh": "payments"', SRC)

    def test_lux_card_builder(self):
        self.assertIn("def pay_lux_card", SRC)
        body = func_src("pay_lux_card")
        self.assertIn("ELITE_BRAND", body)
        self.assertIn("blockquote", body)
        self.assertIn("_elite_line", body)

    def test_summary_card_uses_bold_price_and_phone_step(self):
        self.assertIn("pay_lux_card", func_src("payc_cb"))
        self.assertIn("سعر الدورة", SRC)
        self.assertIn('context.user_data["ps:payphone"] = {"req_id": int(req_id)}', SRC)

    def test_payer_phone_pseudo_handler(self):
        self.assertIn('"payphone": ps_payphone', SRC)
        body = func_src("ps_payphone")
        self.assertIn("payer_phone", body)
        self.assertIn("CANCEL_WORDS", body)
        self.assertIn("re.sub", body)  # تنقية الأرقام

    def test_proof_requires_phone_and_sends_lux_card(self):
        body = func_src("_handle_proof")
        self.assertIn("payer_phone", body)
        self.assertIn('ud["ps:payphone"] = {"req_id": int(req["id"])}', body)
        self.assertIn("pay_lux_card", body)
        self.assertIn("هاتف المودع", body)

    def test_enroll_and_subs_cards(self):
        self.assertIn('method_badge(m), style="success"', SRC)
        self.assertIn("_sorted_methods", func_src("subsplan_cb"))


class V151AdminViewTests(unittest.TestCase):
    def test_pview_lux_card(self):
        body = func_src("pview_cb")
        self.assertIn("pay_lux_card", body)
        self.assertIn("هاتف المودع", body)
        self.assertIn("method_transfer_lines", body)

    def test_pending_list_shows_phone(self):
        body = func_src("admin_payments")
        self.assertIn("payer_phone", body)
        self.assertIn("methods_map", body)

    def test_transfer_lines_html_safe(self):
        body = func_src("method_transfer_lines")
        self.assertIn("_elite_esc", body)
        self.assertIn("<code>", body)


class V151RegressionGuards(unittest.TestCase):
    def test_version_bumped(self):
        self.assertIn('VERSION = "15.1.1"', SRC)

    def test_no_html_tags_in_plain_replies(self):
        # حماية القاعدة الذهبية: رسائل حالات شبه المحادثة الجديدة نص عادي —
        # أي وسم HTML فيها يظهر حرفياً للمستخدم (reply_text بلا parse_mode).
        for fn in ("ps_payphone", "ps_pmadd", "ps_pm_field"):
            body = func_src(fn)
            for line in body.splitlines():
                if "reply_text" in line:
                    self.assertNotIn("<b>", line,
                                     f"وسم HTML في رسالة نص عادي داخل {fn}: {line.strip()}")

    def test_routes_registered(self):
        for route in ("pmcat:", "pmpick:", "pmnetadd:", "pmcopy:", "pmcopyh:",
                      "pmh:", "pmnum:", "pmnet:"):
            self.assertIn(f'("{route}"', SRC, f"مسار غير مسجل: {route}")


if __name__ == "__main__":
    unittest.main()
