"""One run: bronze, silver, flags, gold, then every cohort in cohorts/."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from glasshouse import agent_spec, bronze, cohort, config, flags, gold, semantic, silver
from glasshouse.db import connect

log = logging.getLogger(__name__)


def semantic_path(db_path: Path) -> Path:
    """semantic.yaml lives next to the database it describes."""
    return db_path.with_name("semantic.yaml")


@dataclass
class RunResult:
    batch_id: str
    bronze_rows: dict[str, int]
    layer_rows: list[tuple[str, str, int, int, int]]  # stage, table, in, out, quarantined
    rule_counts: list[tuple[str, str, int]]
    cohorts: list[cohort.CohortResult]


def run(data_dir: Path, db_path: Path, key: bytes | None = None, cohort_dir: Path = config.COHORT_DIR) -> RunResult:
    """Run the whole pipeline on a data folder. Overwrites the tables in db_path, never the data folder."""
    data_dir = data_dir.resolve()
    if not data_dir.is_dir():
        raise FileNotFoundError(f"{data_dir} is not a folder, so nothing ran. Pass --data with the CSV folder.")
    cohort_files = sorted(cohort_dir.glob("*.yaml"))
    if not cohort_files:
        raise FileNotFoundError(f"No cohort YAML in {cohort_dir}, so there is nothing to compute.")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    key = key if key is not None else config.deid_key()

    at = datetime.now(UTC).replace(tzinfo=None)
    batch_id = at.strftime("B%Y%m%dT%H%M%S")
    con = connect(db_path)
    try:
        con.execute("DROP TABLE IF EXISTS run_log")
        bronze.create_run_log(con)
        bronze_rows = bronze.ingest(con, data_dir, batch_id, at)
        silver.build(con, batch_id, at.date(), at)
        flags.write(con, batch_id, at)
        counts = flags.count(con, batch_id)
        gold.build(con, key, batch_id)
        con.execute("CREATE OR REPLACE TABLE run_info AS SELECT ? AS batch_id, ? AS release, ?::TIMESTAMP AS ran_at, "
                    "(SELECT count(*) FROM gold_dim_patient) AS patients", [batch_id, data_dir.name, at])
        specs = [cohort.load(p) for p in cohort_files]
        results = [cohort.run(con, s) for s in specs]
        gold.cohort_membership(con, [(s.id, v.name, k) for s in specs for v in s.sensitivity
                                     for k in cohort.members(con, cohort.apply_variant(s, v))])
        con.execute("DROP TABLE IF EXISTS guard_log")  # patient keys may change with the key; old sessions are void
        con.execute("DROP TABLE IF EXISTS session_answers")  # and a thread must never outlive the guard memory behind it
        semantic.emit(con, semantic_path(db_path), batch_id, [
            {"id": s.id, "name": s.name, "version": s.version, "description": s.description.strip(),
             "variants": [{"name": v.name, "description": v.description, "baseline": v.override is None,
                           "varies": v.varies_text(), "router_terms": v.router_terms} for v in s.sensitivity],
             "router_terms": s.router_terms, "router_aliases": s.router_aliases,
             "router_vocabulary": s.router_vocabulary} for s in specs],
            agent_spec.load_verified().model_dump(mode="json", exclude_defaults=False))
        layer_rows = con.execute(
            "SELECT stage, table_name, rows_in, rows_out, rows_quarantined FROM run_log "
            "WHERE batch_id = ? ORDER BY started_at, table_name", [batch_id]).fetchall()
    finally:
        con.close()
    return RunResult(batch_id, bronze_rows, layer_rows, counts, results)
