"""Bring a current store back to an older schema, for the migration tests."""

import sqlite3
from contextlib import closing

from expnote.research import annotation_store as st


def as_v30(path, kinds=None):
    """The store at `path` as schema v30 wrote it: three kinds of methodology
    document (`kinds`: {doc id: kind}, else report) and one summary per round.
    A test of an older schema starts from here."""
    kinds = kinds or {}
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("PRAGMA legacy_alter_table=ON")
        ddl = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='discussion_docs'"
        ).fetchone()[0]
        old = ddl.replace("'document','plan'", "'summary','report','note','plan'")
        old = old.replace(
            "(doc_kind = 'document')", "(doc_kind IN ('summary','report','note'))"
        )
        assert old != ddl
        triggers = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='trigger' "
            "AND sql LIKE '%discussion_docs%'"
        ).fetchall()
        for name, _sql in triggers:
            conn.execute(f'DROP TRIGGER "{name}"')
        conn.execute("ALTER TABLE discussion_docs RENAME TO was")
        conn.execute(old)
        columns = [r[1] for r in conn.execute("PRAGMA table_info(was)")]
        for row in conn.execute("SELECT * FROM was").fetchall():
            row = dict(zip(columns, row, strict=True))
            if row["doc_kind"] == "document":
                row["doc_kind"] = kinds.get(row["doc_id"], "report")
            marks = ",".join("?" for _ in row)
            conn.execute(
                f"INSERT INTO discussion_docs VALUES ({marks})", tuple(row.values())
            )
        conn.execute("DROP TABLE was")
        conn.execute(
            "CREATE UNIQUE INDEX idx_one_summary_per_round ON "
            "discussion_docs(topic_id, round_no) WHERE doc_kind='summary'"
        )
        for _name, sql in triggers:
            conn.execute(sql)
        conn.execute("DROP TABLE writing_rules")
        conn.execute("UPDATE meta SET value='30' WHERE key='schema_version'")
    st.drain_migration_notices()
