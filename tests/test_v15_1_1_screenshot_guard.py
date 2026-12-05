# -*- coding: utf-8 -*-
"""اختبارات V15.1.1 — إعدادات التحكم: مفتاح حماية لقطة الشاشة.

تتحقق ثابتاً (AST على المصدر + سلوك حقيقي لمكتبة Telegram المثبتة بلا شبكة) من:
1. نقاط الربط الإدارية الثلاث: زر قسم النظام والأمان + ADMIN_ACTIONS + PERM_SECTIONS.
2. التوجيه الملكي: المسار pcs مسجّل في ROUTES ومحمي بصلاحية النظام في ROUTE_PERM.
3. التطبيق الحي: التطبيق عبر خريطة api_defaults الحية فقط — دون لمس سطر Defaults.
4. عدم المساس: سطر Defaults كما هو حرفياً، والإعفاءات الصريحة الثمانية عشرة لم تتناقص.
5. الاسترجاع عند الإقلاع: guard_load_state تُستدعى في post_init قبل أي بث.
6. لا جدول جديد ولا لمس لطبقة قاعدة البيانات — الحالة في academy_settings الموجودة.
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


class V1511AdminEntryTests(unittest.TestCase):
    def test_section_button_added(self):
        self.assertIn('KeyboardButton("🎛 إعدادات التحكم"', SRC)
        # الزر داخل قسم النظام والأمان تحديداً (سطر واحد قبله سجل العمليات والمشرفون)
        self.assertIn('[KeyboardButton("🧾 سجل العمليات", style="primary"), '
                      'KeyboardButton("🛡 المشرفون", style="primary")], '
                      '[KeyboardButton("🎛 إعدادات التحكم", style="primary")], '
                      '[KeyboardButton("🔙 لوحة الإدارة", style="primary")]]),', SRC)

    def test_actions_and_perms_maps(self):
        self.assertIn('"🎛 إعدادات التحكم": admin_screenshot_guard,', SRC)
        self.assertIn('"🎛 إعدادات التحكم": "system",', SRC)


class V1511RoutingTests(unittest.TestCase):
    def test_routes_registered(self):
        self.assertIn('("pcs:", pcs_set_cb), ("pcs", pcs_view_cb),', SRC)

    def test_route_perm_system_only(self):
        self.assertIn('"pcs": "system", "pcs:": "system",', SRC)

    def test_handlers_exist(self):
        for fn in ("admin_screenshot_guard", "pcs_view_cb", "pcs_set_cb",
                   "_guard_card", "_guard_kb", "_apply_screenshot_guard",
                   "guard_load_state", "screenshot_guard_enabled"):
            self.assertIn(fn, FUNCS, f"دالة الميزة مفقودة: {fn}")

    def test_admin_guards_on_every_handler(self):
        for fn in ("admin_screenshot_guard", "pcs_view_cb", "pcs_set_cb"):
            self.assertIn("is_admin", func_src(fn), f"حارس الصلاحية مفقود في {fn}")

    def test_toggle_persists_and_audits(self):
        body = func_src("pcs_set_cb")
        self.assertIn("set_setting(_SCREENSHOT_GUARD_KEY", body)
        self.assertIn("_apply_screenshot_guard(context.bot", body)
        self.assertIn("alog(", body)


class V1511NoTouchTests(unittest.TestCase):
    def test_defaults_line_untouched_exactly_once(self):
        self.assertEqual(SRC.count("Defaults(protect_content=True)"), 1)

    def test_explicit_exemptions_not_reduced(self):
        self.assertEqual(SRC.count("protect_content=False"), 18,
                         "عدد الإعفاءات الصريحة تغيّر — ممنوع أي لمس لسياسات المشاركة المعتمدة")

    def test_apply_via_live_api_defaults_only(self):
        body = func_src("_apply_screenshot_guard")
        self.assertIn('api_defaults["protect_content"]', body)
        # ممنوع الأسلوب المحظور من المكتبة (يرفع AttributeError بعد البناء)
        self.assertNotRegex(body, r"\.protect_content\s*=")

    def test_no_new_table_and_no_ddl_in_feature(self):
        self.assertIn('_SCREENSHOT_GUARD_KEY = "screenshot_guard"', SRC)
        body_load = func_src("guard_load_state")
        self.assertIn("get_setting(_SCREENSHOT_GUARD_KEY", body_load)
        # لا CREATE TABLE ولا ALTER داخل دوال الميزة
        for fn in ("_apply_screenshot_guard", "guard_load_state",
                   "admin_screenshot_guard", "pcs_view_cb", "pcs_set_cb"):
            self.assertNotIn("CREATE TABLE", func_src(fn))
            self.assertNotIn("ALTER TABLE", func_src(fn))

    def test_post_init_restores_state_before_any_send(self):
        body = func_src("post_init")
        self.assertIn("guard_load_state(app.bot)", body)
        self.assertLess(body.index("guard_load_state(app.bot)"),
                        body.index("notify_admins"),
                        "استرجاع الحالة يجب أن يسبق أول بث عند الإقلاع")


class V1511LuxuryUITests(unittest.TestCase):
    def test_card_content_luxurious(self):
        body = func_src("_guard_card")
        for frag in ("elite_card(", "elite_stat(", "إعدادات التحكم — حماية لقطة الشاشة",
                     "الحالة الآن", "أكاديمية لمحة التعليمية • إعدادات التحكم"):
            self.assertIn(frag, body, f"عنصر الفخامة مفقود: {frag}")

    def test_buttons_styles_and_callbacks(self):
        body = func_src("_guard_kb")
        self.assertIn('callback_data="pcs:on"', body)
        self.assertIn('callback_data="pcs:off"', body)
        self.assertIn('callback_data="pcs"', body)
        for style in ('"success"', '"danger"', '"primary"'):
            self.assertIn(f"style={style}", body)


class V1511LivePtbBehaviourTests(unittest.TestCase):
    """سلوك حقيقي لمكتبة python-telegram-bot المثبتة — بلا أي شبكة:
    يثبت أن الخريطة الحية تقلب الحماية على كل الإرسالات الجديدة،
    وأن الإعفاءات الصريحة تبقى كما هي مهما تغيّر المفتاح."""

    def _probe(self, defaults):
        try:
            from telegram._utils.defaultvalue import DEFAULT_NONE
            from telegram.ext._extbot import ExtBot
        except Exception as exc:  # pragma: no cover — بيئة بلا مكتبة
            self.skipTest(f"مكتبة python-telegram-bot غير متاحة: {exc}")
        bot = ExtBot("123456:TEST-TOKEN", defaults=defaults)

        def probe(**kw):
            data = dict(chat_id=1, text="x")
            data.update(kw)
            bot._insert_defaults(data)
            return data.get("protect_content")

        return probe, defaults

    def test_live_flip_via_api_defaults(self):
        try:
            from telegram._utils.defaultvalue import DEFAULT_NONE
            from telegram.ext import Defaults
        except Exception as exc:
            self.skipTest(f"مكتبة python-telegram-bot غير متاحة: {exc}")
        probe, d = self._probe(Defaults(parse_mode="HTML", protect_content=True))
        # 1) الوضع الابتدائي: الرسائل العادية محمية
        self.assertEqual(probe(protect_content=DEFAULT_NONE), True)
        # 2) الإغلاق الحي — نفس ما تفعله _apply_screenshot_guard
        d.api_defaults["protect_content"] = False
        self.assertEqual(probe(protect_content=DEFAULT_NONE), False)
        # 3) الفتح الحي
        d.api_defaults["protect_content"] = True
        self.assertEqual(probe(protect_content=DEFAULT_NONE), True)

    def test_explicit_exemption_survives_toggle(self):
        try:
            from telegram._utils.defaultvalue import DEFAULT_NONE
            from telegram.ext import Defaults
        except Exception as exc:
            self.skipTest(f"مكتبة python-telegram-bot غير متاحة: {exc}")
        probe, d = self._probe(Defaults(parse_mode="HTML", protect_content=True))
        self.assertEqual(probe(protect_content=False), False)
        d.api_defaults["protect_content"] = False
        self.assertEqual(probe(protect_content=False), False)
        self.assertEqual(probe(protect_content=DEFAULT_NONE), False)

    def test_runtime_property_still_rejects_assignment(self):
        """الحماية الرسمية للمكتبة سارية — لهذا نستخدم الخريطة الحية لا الخاصية."""
        try:
            from telegram.ext import Defaults
        except Exception as exc:
            self.skipTest(f"مكتبة python-telegram-bot غير متاحة: {exc}")
        d = Defaults(protect_content=True)
        with self.assertRaises(AttributeError):
            d.protect_content = False


if __name__ == "__main__":
    unittest.main()
