"""対象・資料種別の名前の CHECK（db/migrations/0008_classification_name_check.sql）が、API の形（`TARGET_PATTERN`）と同じことを確かめる。

本物の Postgres（`PG_TEST_URL`）があるときだけ動く。使い捨てのデータベースを作る（tests/test_history_pg_backend.py の `pg_url`）。
"""

import re

import psycopg
import pytest

from app.api.routes import TARGET_PATTERN
from tests.test_history_pg_backend import MIGRATIONS, needs_pg, pg_url  # noqa: F401 - pg_url は fixture

TABLES = ("document_targets", "document_types")
NAMES = (
    "zahard",
    "minato-coffee",
    "7",
    "a-",
    "a" * 40,
    "zahard_v2",
    "_a",
    "-a",
    "A",
    "学校",
    "",
    "a b",
    "a\n",
    "a" * 41,
)


def _insert(conn: psycopg.Connection, table: str, name: str) -> None:
    conn.execute(f"INSERT INTO {table} (name, label) VALUES (%s, 'x')", (name,))


def _accepts(conn: psycopg.Connection, table: str, name: str) -> bool:
    try:
        with conn.transaction(force_rollback=True):
            _insert(conn, table, name)
    except psycopg.errors.CheckViolation:
        return False
    return True


@needs_pg
@pytest.mark.parametrize("table", TABLES)
def test_the_database_accepts_exactly_the_names_the_api_accepts(pg_url, table):
    with psycopg.connect(pg_url, autocommit=True) as conn:
        accepted = {name for name in NAMES if _accepts(conn, table, name)}
    assert accepted == {name for name in NAMES if re.fullmatch(TARGET_PATTERN, name)}


@needs_pg
def test_the_migration_stops_with_counts_and_changes_nothing_when_a_name_does_not_fit(pg_url):
    with psycopg.connect(pg_url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")  # 0007 までの DB に作り直す
        for migration in MIGRATIONS:
            if migration.name < "0008":
                conn.execute(migration.read_text(encoding="utf-8"))
        for name in ("ok", "zahard_v2", "-draft"):
            _insert(conn, "document_targets", name)

        (sql,) = [m.read_text(encoding="utf-8") for m in MIGRATIONS if m.name.startswith("0008_")]
        with pytest.raises(psycopg.errors.CheckViolation) as error:
            conn.execute(sql)
        assert "document_targets: 2 row(s), document_types: 0 row(s)" in str(error.value)
        assert "zahard_v2" not in str(error.value)

        # どちらの表も、前の CHECK のまま（合わない行の無い document_types だけが変わることもない）
        assert [_accepts(conn, table, "a_b") for table in TABLES] == [True, True]
        assert conn.execute("SELECT count(*) FROM document_targets").fetchone() == (3,)

        conn.execute("DELETE FROM document_targets WHERE name IN ('zahard_v2', '-draft')")
        conn.execute(sql)  # 直したあとは通る
        assert [_accepts(conn, table, "a_b") for table in TABLES] == [False, False]
