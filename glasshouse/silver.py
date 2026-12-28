"""Silver: type, normalise, deduplicate and validate. Every rejected row goes to silver_quarantine.

For each table a staging table stg_<table> holds the bronze row plus typed helper columns, then the
quarantine checks from rules.py add _rule_id and _reason. Rows with no _rule_id become silver.
Helper columns the rule SQL relies on:
  birth_date, death_date   from silver_patients (children) or the row itself (patients)
  start_date, stop_date    DATE, from a YYYY-MM-DD string, or the first 10 characters of a timestamp
  start_ts, stop_ts, obs_ts  naive UTC TIMESTAMP via strict strptime
  _dup_rank, _dup_of       position among exact duplicates, and the lowest _src_line of the group
  value_src_num, value_num  numeric VALUE as written, and after the SR-006 conversion
  *_num                    typed costs (DuckDB names are case-insensitive, so base_cost would clash with BASE_COST)
  units_clean              UNITS with sentinels read as NULL
  _run_date                the date this batch ran
"""

from __future__ import annotations

import logging
from datetime import date, datetime

import duckdb

from glasshouse import config
from glasshouse.bronze import log_run
from glasshouse.rules import QUARANTINE_ORDER, RULES

log = logging.getLogger(__name__)

TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
DATE_PATTERN = r"\d{4}-\d{2}-\d{2}"


def completed_years(birth: str, at: str) -> str:
    """Age in completed years, consistent with the rule birth + INTERVAL n YEAR <= at.

    Never date_diff('year', ...), which counts year boundaries: it calls someone born
    2000-12-31 eighteen on 2018-01-01.
    """
    years = f"CAST(year({at}) - year({birth}) AS INTEGER)"
    return f"({years} - CASE WHEN {birth} + to_years({years}) > {at} THEN 1 ELSE 0 END)"


def _date(col: str) -> str:
    return f"CASE WHEN regexp_full_match(b.\"{col}\", '{DATE_PATTERN}') THEN TRY_CAST(b.\"{col}\" AS DATE) END"


def _ts(col: str) -> str:
    return f"try_strptime(b.\"{col}\", '{TS_FORMAT}')"


def _ts_date(col: str) -> str:
    return f"CASE WHEN {_ts(col)} IS NOT NULL THEN CAST(left(b.\"{col}\", 10) AS DATE) END"


def _dup(table: str) -> str:
    cols = ", ".join(f'b."{c}"' for c in config.LAYOUT[table])
    return (f"row_number() OVER (PARTITION BY {cols} ORDER BY b._src_line) AS _dup_rank, "
            f"min(b._src_line) OVER (PARTITION BY {cols}) AS _dup_of")


_PARENT = "LEFT JOIN silver_patients p ON p.src_patient_id = b.PATIENT"
_PARENT_COLS = "p.patient_sk, p.birth_date, p.death_date"


def _staging_sql(table: str) -> str:
    if table == "patients":
        return f"""SELECT b.*, {_date('BIRTHDATE')} AS birth_date, {_date('DEATHDATE')} AS death_date,
                   {_dup(table)}, $run_date::DATE AS _run_date FROM bronze_patients b"""
    if table == "conditions":
        return f"""SELECT b.*, {_PARENT_COLS}, {_date('START')} AS start_date, {_date('STOP')} AS stop_date,
                   {_dup(table)}, $run_date::DATE AS _run_date FROM bronze_conditions b {_PARENT}"""
    if table == "medications":
        return f"""WITH canon AS (
                     SELECT CODE, trim(regexp_replace(regexp_replace(first(DESCRIPTION ORDER BY n DESC, DESCRIPTION),
                                 '{config.BRAND_BRACKET}', '', 'g'), '{config.NDA_PREFIX}', '')) AS description_canon
                     FROM (SELECT CODE, DESCRIPTION, count(*) AS n FROM bronze_medications
                           WHERE DESCRIPTION IS NOT NULL GROUP BY ALL) GROUP BY CODE)
                   SELECT b.*, {_PARENT_COLS}, {_ts('START')} AS start_ts, {_ts('STOP')} AS stop_ts,
                          {_ts_date('START')} AS start_date, {_ts_date('STOP')} AS stop_date,
                          TRY_CAST(b.BASE_COST AS DECIMAL(18,2)) AS base_cost_num,
                          TRY_CAST(b.PAYER_COVERAGE AS DECIMAL(18,2)) AS payer_coverage_num,
                          TRY_CAST(b.DISPENSES AS BIGINT) AS dispenses_num,
                          TRY_CAST(b.TOTALCOST AS DECIMAL(18,2)) AS total_cost_num,
                          coalesce(c.description_canon, b.DESCRIPTION) AS description_canon,
                          {_dup(table)}, $run_date::DATE AS _run_date
                   FROM bronze_medications b {_PARENT} LEFT JOIN canon c ON c.CODE = b.CODE"""
    sentinels = ", ".join(f"'{s}'" for s in config.SENTINELS)
    convert = "lower(units_clean) = 'mmol/mol' AND _is_hba1c"
    relabel = " ".join(f"WHEN CODE = '{code}' AND units_clean = '{written}' THEN '{own}'"
                       for code, written, own in config.UNIT_RELABELS)
    return f"""SELECT *,
                 CASE WHEN {convert} THEN CAST(round({config.IFCC_SLOPE} * value_src_num + {config.IFCC_INTERCEPT}, 1)
                      AS DECIMAL(4,1)) ELSE value_src_num END AS value_num,
                 CASE WHEN {convert} THEN '%' {relabel} ELSE units_clean END AS units_out
               FROM (SELECT b.*, {_PARENT_COLS}, {_ts('DATE')} AS obs_ts, {_ts_date('DATE')} AS obs_date,
                            CASE WHEN b.UNITS IN ({sentinels}) THEN NULL ELSE b.UNITS END AS units_clean,
                            CASE WHEN b.TYPE = 'numeric' THEN TRY_CAST(b.VALUE AS DECIMAL(18,4)) END AS value_src_num,
                            b.CODE = '{config.HBA1C_CODE}' AS _is_hba1c,
                            {_dup(table)}, $run_date::DATE AS _run_date
                     FROM bronze_observations b {_PARENT})"""


_SILVER_SELECT = {
    "patients": """row_number() OVER (ORDER BY _src_line) AS patient_sk, Id AS src_patient_id,
                   birth_date, death_date, GENDER AS gender, RACE AS race, ETHNICITY AS ethnicity,
                   MARITAL AS marital_status, _src_file, _src_line""",
    "conditions": """row_number() OVER (ORDER BY _src_line) AS condition_sk, patient_sk, ENCOUNTER AS encounter_id,
                     CODE AS code, DESCRIPTION AS description, start_date, stop_date, _src_file, _src_line""",
    "medications": f"""row_number() OVER (ORDER BY _src_line) AS medication_sk, patient_sk, ENCOUNTER AS encounter_id,
                      PAYER AS payer_id, CODE AS code, description_canon AS description, start_ts, start_date,
                      stop_ts, stop_date, base_cost_num AS base_cost, payer_coverage_num AS payer_coverage,
                      dispenses_num AS dispenses, total_cost_num AS total_cost,
                      {completed_years('birth_date', 'start_date')} AS age_at_start, _src_file, _src_line""",
    "observations": """row_number() OVER (ORDER BY _src_line) AS observation_sk, patient_sk, ENCOUNTER AS encounter_id,
                       CODE AS code, DESCRIPTION AS description, value_num,
                       CASE WHEN value_src_num IS NULL THEN VALUE END AS value_text, units_out AS units,
                       obs_ts, obs_date, _src_file, _src_line""",
}


def _raw_row_json(table: str) -> str:
    """json_object of the source columns, any value over RAW_VALUE_MAX_CHARS cut and marked."""
    cap = config.RAW_VALUE_MAX_CHARS
    parts = []
    for c in config.LAYOUT[table]:
        v = f's."{c}"'
        parts.append(f"'{c}', CASE WHEN length({v}) > {cap} THEN left({v}, {cap}) || ' [truncated from ' "
                     f"|| length({v}) || ' chars]' ELSE {v} END")
    return f"json_object({', '.join(parts)})"


def create_tables(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""CREATE OR REPLACE TABLE silver_quarantine (batch_id VARCHAR, src_file VARCHAR, src_line BIGINT,
                     rule_id VARCHAR, kahn_category VARCHAR, reason VARCHAR, raw_row JSON, quarantined_at TIMESTAMP)""")
    con.execute("""CREATE OR REPLACE TABLE silver_flags (batch_id VARCHAR, src_file VARCHAR, src_line BIGINT,
                     rule_id VARCHAR, kahn_category VARCHAR, action VARCHAR, detail VARCHAR, flagged_at TIMESTAMP)""")
    con.execute("CREATE OR REPLACE TABLE rule_registry (rule_id VARCHAR, name VARCHAR, kahn_category VARCHAR, "
                "action VARCHAR, description VARCHAR)")
    con.executemany("INSERT INTO rule_registry VALUES (?, ?, ?, ?, ?)",
                    [[r.id, r.name, r.kahn_category, r.action, r.description] for r in RULES])


def build_table(con: duckdb.DuckDBPyConnection, table: str, batch_id: str, run_date: date, at: datetime) -> None:
    """Stage, check, quarantine and publish one silver table. Patients must be built first."""
    started = datetime.now()
    checks = [(r.id, r.checks[table]) for r in QUARANTINE_ORDER if table in r.checks]
    rule_case = "CASE " + " ".join(f"WHEN ({expr}) IS NOT NULL THEN '{rid}'" for rid, expr in checks) + " END"
    reason = "coalesce(" + ", ".join(f"({expr})" for _, expr in checks) + ")"
    con.execute(f"CREATE OR REPLACE TEMP TABLE stg_{table} AS SELECT *, {rule_case} AS _rule_id, "
                f"{reason} AS _reason FROM ({_staging_sql(table)})", {"run_date": run_date})
    con.execute(f"""INSERT INTO silver_quarantine
                    SELECT s._batch_id, s._src_file, s._src_line, s._rule_id, r.kahn_category, s._reason,
                           {_raw_row_json(table)}, $at::TIMESTAMP
                    FROM stg_{table} s JOIN rule_registry r ON r.rule_id = s._rule_id
                    WHERE s._rule_id IS NOT NULL""", {"at": at})
    con.execute(f"CREATE OR REPLACE TABLE silver_{table} AS SELECT {_SILVER_SELECT[table]} "
                f"FROM stg_{table} WHERE _rule_id IS NULL")
    rows_in = con.execute(f"SELECT count(*) FROM bronze_{table}").fetchone()[0]
    rows_out = con.execute(f"SELECT count(*) FROM silver_{table}").fetchone()[0]
    rows_q = con.execute("SELECT count(*) FROM silver_quarantine WHERE src_file = ?", [f"{table}.csv"]).fetchone()[0]
    log_run(con, batch_id, "silver", f"silver_{table}", rows_in, rows_out, rows_q, started)
    log.info("silver_%s: %d in, %d out, %d quarantined", table, rows_in, rows_out, rows_q)


def build(con: duckdb.DuckDBPyConnection, batch_id: str, run_date: date, at: datetime) -> None:
    create_tables(con)
    for table in config.LAYOUT:  # patients first: children look their PATIENT up in silver_patients
        build_table(con, table, batch_id, run_date, at)
