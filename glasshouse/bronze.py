"""Bronze: land each CSV as-is. Every column VARCHAR, nothing coerced, nothing rejected."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import duckdb

from glasshouse import config

log = logging.getLogger(__name__)


def ingest(con: duckdb.DuckDBPyConnection, data_dir: Path, batch_id: str, at: datetime) -> dict[str, int]:
    """Create bronze_<table> for each source file. Returns rows landed per table.

    _src_line is the 1-based data row (header excluded), so the physical file line is
    _src_line + 1. It relies on DuckDB keeping file order (preserve_insertion_order, on by default).
    """
    counts: dict[str, int] = {}
    for table, columns in config.LAYOUT.items():
        path = data_dir / f"{table}.csv"
        if not path.is_file():
            raise FileNotFoundError(
                f"{path} is missing, so nothing was loaded. "
                f"The data folder must hold {', '.join(t + '.csv' for t in config.LAYOUT)}."
            )
        started = datetime.now()
        literal = str(path).replace("'", "''")
        con.execute(
            f"""
            CREATE OR REPLACE TABLE bronze_{table} AS
            SELECT row_number() OVER () AS _row_id,
                   $src_file              AS _src_file,
                   row_number() OVER () AS _src_line,
                   $batch_id              AS _batch_id,
                   $at::TIMESTAMP         AS _ingested_at,
                   *
            FROM read_csv('{literal}', all_varchar = true, header = true)
            """,
            {"src_file": path.name, "batch_id": batch_id, "at": at},
        )
        present = {row[0] for row in con.execute(f"DESCRIBE bronze_{table}").fetchall()}
        missing = [c for c in columns if c not in present]
        if missing:
            raise ValueError(
                f"{path.name} lacks columns {missing}, so this folder does not have the expected layout. "
                f"Check the export against config.LAYOUT."
            )
        n = con.execute(f"SELECT count(*) FROM bronze_{table}").fetchone()[0]
        counts[table] = n
        log_run(con, batch_id, "bronze", f"bronze_{table}", n, n, 0, started)
        log.info("bronze_%s: %d rows", table, n)
    return counts


def log_run(
    con: duckdb.DuckDBPyConnection, batch_id: str, stage: str, table: str,
    rows_in: int, rows_out: int, rows_quarantined: int, started: datetime,
) -> None:
    """Append one run_log row. Fails loudly if rows do not reconcile."""
    status = "ok" if rows_in == rows_out + rows_quarantined else "mismatch"
    con.execute(
        "INSERT INTO run_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [batch_id, stage, table, rows_in, rows_out, rows_quarantined, started, datetime.now(), status],
    )
    if status != "ok":
        raise RuntimeError(
            f"{stage} {table}: {rows_in} rows in but {rows_out} out plus {rows_quarantined} quarantined. "
            "A row was lost without a record; the run stops here. Inspect run_log."
        )


def create_run_log(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        """CREATE TABLE IF NOT EXISTS run_log (
             batch_id VARCHAR, stage VARCHAR, table_name VARCHAR, rows_in BIGINT, rows_out BIGINT,
             rows_quarantined BIGINT, started_at TIMESTAMP, ended_at TIMESTAMP, status VARCHAR)"""
    )
