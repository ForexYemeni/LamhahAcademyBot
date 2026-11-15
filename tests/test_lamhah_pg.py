# -*- coding: utf-8 -*-
"""اختبارات وحدة لترجمة SQL في lamhah_pg (بلا حاجة لقاعدة بيانات)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lamhah_pg import (translate_sql, _replace_qmarks, _outside_quotes_transform,  # noqa: E402
                       _scalar_maxmin_to_greatest, Connection, HybridRow, install)


def test_qmark_basic():
    got, kind, po = translate_sql("SELECT * FROM students WHERE telegram_id=? AND role=?")
    assert got == "SELECT * FROM students WHERE telegram_id=%s AND role=%s"
    assert kind == "read"


def test_qmark_quote_safe():
    sql = "SELECT * FROM t WHERE a='q?x' AND b=?"
    got, _, _ = translate_sql(sql)
    assert "'q?x'" in got and got.count("%s") == 1


def test_insert_or_ignore():
    got, kind, _ = translate_sql("INSERT OR IGNORE INTO favorites(a,b) VALUES(?,?)")
    assert got == "INSERT INTO favorites(a,b) VALUES(%s,%s) ON CONFLICT DO NOTHING"
    assert kind == "write"


def test_insert_or_replace_rejected():
    import pytest
    with pytest.raises(RuntimeError):
        translate_sql("INSERT OR REPLACE INTO t(a) VALUES(1)")


def test_like_to_ilike_outside_quotes_only():
    got, _, _ = translate_sql("SELECT * FROM courses WHERE title LIKE ? AND code='LIKE_LIT'")
    assert "title ILIKE %s" in got and "'LIKE_LIT'" in got


def test_scalar_max_to_greatest():
    got, _, _ = translate_sql("UPDATE t SET x=MAX(y-1,0) WHERE id=?")
    assert "GREATEST(y-1,0)" in got


def test_aggregate_max_untouched():
    got, _, _ = translate_sql("SELECT a.student_id, MAX(a.score) FROM exam_attempts a GROUP BY a.id")
    assert "MAX(a.score)" in got


def test_pragmas():
    assert translate_sql("PRAGMA foreign_keys=ON")[1] == "read"
    got, _, po = translate_sql("PRAGMA table_info(\"students\")")
    assert po == ("students",)
    got, _, po = translate_sql('PRAGMA foreign_key_list("tickets")')
    assert po == ("tickets",)
    got, _, _ = translate_sql("PRAGMA defer_foreign_keys=ON")
    assert got == "SET CONSTRAINTS ALL DEFERRED"


def test_sqlite_master_variants():
    got, _, _ = translate_sql("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?")
    assert "information_schema.tables" in got
    got, _, _ = translate_sql("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    assert "table_name AS name" in got
    got, _, _ = translate_sql("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sqlite_sequence'")
    assert "WHERE FALSE" in got


def test_begin_commit_rollback():
    assert translate_sql("BEGIN IMMEDIATE")[1] == "begin"
    assert translate_sql("COMMIT")[1] == "commit"
    assert translate_sql("ROLLBACK")[1] == "rollback"


def test_vacuum():
    assert translate_sql("VACUUM")[1] == "vacuum"
    assert translate_sql("VACUUM ANALYZE")[1] == "vacuum"


def test_ddl_kind():
    assert translate_sql("CREATE INDEX IF NOT EXISTS idx ON t(a)")[1] == "ddl"


def test_outside_quotes_order_preserved():
    assert _outside_quotes_transform("a LIKE 'x y' b LIKE ?",
                                     lambda s: s.replace("LIKE", "ILIKE")) == "a ILIKE 'x y' b ILIKE ?"


def test_replace_qmarks_doubled_quote():
    assert _replace_qmarks("INSERT INTO t VALUES('a''b', ?)") == "INSERT INTO t VALUES('a''b', %s)"


def test_hybrid_row():
    r = HybridRow({"id": 7, "name": "x"})
    assert r["id"] == 7 and r[0] == 7 and r[1] == "x"


def test_install_requires_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert install() is False
