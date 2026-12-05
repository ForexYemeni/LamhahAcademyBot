# -*- coding: utf-8 -*-
"""conftest — عزل بيئة الاختبارات (V14.7.0).

المشكلة الجذرية التي يحلها: سيناريو e2e (e2e_v14_6_1_library_paths.py) يعمل
على PostgreSQL حقيقي ويضبط DATABASE_URL، وطبقة التوافق ترقّع sqlite3.connect
عالمياً — فلو نُفذت قبل اختبارات SQLite لوّثت كل المجموعة (فشل جماعي زائف:
«اتصالات القاعدة مشغولة» و«relation already exists»).

الحل: مؤقت تلقائي قبل كل اختبار يعيد البيئة SQLite النظيفة دائماً:
  * حذف DATABASE_URL إن تسرب من أي وحدة سابقة.
  * فك رقعة sqlite3.connect عبر lamhah_pg.uninstall().
اختبارات PostgreSQL الواعية (test_lamhah_pg) تضبط بيئتها بنفسها بعد هذا
التطهير عبر monkeypatch — فلا تتأثر إطلاقاً.
"""
import os


def _clean_sqlite_env():
    os.environ.pop("DATABASE_URL", None)
    os.environ.pop("LAMHAH_PG_SSLMODE", None)
    try:
        import lamhah_pg  # noqa: F401 — الاستيراد وحده لا يرقّع شيئاً
        lamhah_pg.uninstall()
    except Exception:
        pass


import asyncio

import pytest


@pytest.fixture(autouse=True)
def _lamhah_isolated_sqlite_env():
    _clean_sqlite_env()
    yield
    _clean_sqlite_env()


@pytest.fixture(autouse=True)
def _lamhah_fresh_event_loop():
    """حلقة أحداث مفتوحة نظيفة لكل اختبار (Python 3.12):
    أي اختبار سابق استخدم asyncio.run() يترك «لا حلقة حالية» فيُنهار
    get_event_loop() التالي بخطأ زائف — فنضمن حلقة جديدة لكل اختبار."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    yield
    try:
        if not loop.is_closed():
            loop.close()
    except Exception:
        pass
    asyncio.set_event_loop(None)
