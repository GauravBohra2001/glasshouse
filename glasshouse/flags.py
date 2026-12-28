"""Silver repairs and flags: record every row a repair changed or a flag marked, then count every rule."""

from __future__ import annotations

from datetime import datetime

import duckdb

from glasshouse.rules import RULES


def write(con: duckdb.DuckDBPyConnection, batch_id: str, at: datetime) -> None:
    """Insert one silver_flags row per repaired or flagged source row. Runs after every silver table exists."""
    for rule in RULES:
        for sql in rule.rows_sql.values():
            con.execute(
                f"""INSERT INTO silver_flags
                    SELECT $batch_id, f._src_file, f._src_line, $rule_id, $kahn, $action, f.detail, $at::TIMESTAMP
                    FROM ({sql}) f""",
                {"batch_id": batch_id, "rule_id": rule.id, "kahn": rule.kahn_category, "action": rule.action, "at": at},
            )


def count(con: duckdb.DuckDBPyConnection, batch_id: str) -> list[tuple[str, str, int]]:
    """(rule_id, action, rows) for every rule, zeros included, saved to rule_counts."""
    out: list[tuple[str, str, int]] = []
    for rule in RULES:
        if rule.checks:
            n = con.execute("SELECT count(*) FROM silver_quarantine WHERE rule_id = ?", [rule.id]).fetchone()[0]
            out.append((rule.id, "quarantine", n))
        if rule.rows_sql:
            n = con.execute("SELECT count(*) FROM silver_flags WHERE rule_id = ?", [rule.id]).fetchone()[0]
            out.append((rule.id, rule.action, n))
        if rule.count_sql:
            out.append((rule.id, rule.action, con.execute(rule.count_sql).fetchone()[0]))
    con.execute("CREATE OR REPLACE TABLE rule_counts (batch_id VARCHAR, rule_id VARCHAR, action VARCHAR, rows BIGINT)")
    con.executemany("INSERT INTO rule_counts VALUES (?, ?, ?, ?)", [[batch_id, *row] for row in out])
    return out
