"""A synthetic gold layer of 100 patients, big enough for counts above MIN_CELL. No real data.

patients 1..100; even keys are F. type 2 diabetes: keys 1..40. metformin: 1..30. HbA1c: 1..50, value 5.0 + key/10.
age_band 18-29: keys 1..3 and 61..70 (so 3 diabetics); 40-49: keys 91..100 (no diabetics); the rest 50-59.
deceased: keys 1..5 and 81..90 (so 5 diabetics). hispanic: keys 41..55 (no diabetics).
CH-001 baseline: 1..20; hba1c_gte_5_7: 1..22 (within 10 of baseline); same_calendar_day_counts: 1..35 (15 away).
CH-900 "wide cohort": baseline 1..20, looser 1..45, loosest 1..70. Every pair differs by 25 or more.
CH-901 "narrow cohort": baseline 1..20, edge 1..23, sameday 1..26. Both within 10 of the baseline.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

from glasshouse import agent_spec, cohort, config, semantic
from glasshouse.db import connect


def _variant(name: str, varies: str | None = None, terms: list[str] | None = None) -> dict:
    return {"name": name, "description": f"{name} reading", "baseline": varies is None, "varies": varies or "nothing",
            "router_terms": terms or []}


VARIANTS = [_variant("baseline", None, ["baseline"]),
            _variant("hba1c_gte_5_7", "the 5.7 % boundary", ["exactly 5.7", "at least 5.7"]),
            _variant("same_calendar_day_counts", "the same-day rule", ["same day"])]
_CH001 = cohort.load(config.COHORT_DIR / "CH-001-metformin-hba1c.yaml")  # routing data as shipped
COHORTS = [{"id": "CH-001", "name": "test", "version": 1, "description": _CH001.description, "variants": VARIANTS,
            "router_terms": _CH001.router_terms, "router_aliases": _CH001.router_aliases,
            "router_vocabulary": _CH001.router_vocabulary},
           {"id": "CH-900", "name": "wide", "version": 1, "description": "variants far apart", "router_terms": [],
            "variants": [_variant("baseline"), _variant("looser", "the threshold"), _variant("loosest", "the window")],
            "router_aliases": ["wide cohort"]},
           {"id": "CH-901", "name": "narrow", "version": 1, "description": "variants close together", "router_terms": [],
            "variants": [_variant("baseline"), _variant("edge", "the boundary"), _variant("sameday", "the day rule")],
            "router_aliases": ["narrow cohort"]}]
MEMBERS = {("CH-001", "baseline"): 20, ("CH-001", "hba1c_gte_5_7"): 22, ("CH-001", "same_calendar_day_counts"): 35,
           ("CH-900", "baseline"): 20, ("CH-900", "looser"): 45, ("CH-900", "loosest"): 70,
           ("CH-901", "baseline"): 20, ("CH-901", "edge"): 23, ("CH-901", "sameday"): 26}


def build(tmp: Path) -> tuple[duckdb.DuckDBPyConnection, dict[str, Any]]:
    con = connect(tmp / "synthetic.duckdb")
    con.execute("""CREATE TABLE gold_dim_patient AS
        SELECT k AS patient_key, 'P-' || k AS pseudo_id, DATE '1970-01-01' AS birth_date_shifted,
               CASE WHEN k <= 3 OR k BETWEEN 61 AND 70 THEN '18-29' WHEN k BETWEEN 91 AND 100 THEN '40-49'
                    ELSE '50-59' END AS age_band,
               k <= 5 OR k BETWEEN 81 AND 90 AS deceased,
               CASE WHEN k % 2 = 0 THEN 'F' ELSE 'M' END AS gender, 'white' AS race,
               CASE WHEN k BETWEEN 41 AND 55 THEN 'hispanic' ELSE 'nonhispanic' END AS ethnicity,
               CASE WHEN k <= 5 THEN 'S' ELSE 'M' END AS marital_status
        FROM range(1, 101) t(k)""")
    con.execute("""CREATE TABLE gold_fact_condition AS SELECT k AS patient_key, 'E' AS encounter_key, '44054006' AS code,
        'Diabetes' AS description, DATE '2010-01-01' AS start_date_shifted FROM range(1, 41) t(k)""")
    con.execute("""CREATE TABLE gold_fact_medication AS SELECT k AS patient_key, '860975' AS code,
        'metformin' AS description, DATE '2010-01-01' AS start_date_shifted, 50 AS age_at_start FROM range(1, 31) t(k)""")
    con.execute("""CREATE TABLE gold_fact_observation AS SELECT k AS patient_key, '4548-4' AS code,
        'Hemoglobin A1c/Hemoglobin.total in Blood' AS description, CAST(5.0 + k / 10 AS DECIMAL(18,4)) AS value_num,
        '%' AS units, DATE '2019-06-01' AS obs_date_shifted FROM range(1, 51) t(k)""")
    con.execute("CREATE TABLE gold_cohort_membership (cohort_id VARCHAR, variant VARCHAR, patient_key BIGINT)")
    for (cohort_id, variant), n in MEMBERS.items():  # each variant is keys 1..n
        con.execute("INSERT INTO gold_cohort_membership SELECT ?, ?, k FROM range(1, ?) t(k)", [cohort_id, variant, n + 1])
    verified = agent_spec.load_verified().model_dump(mode="json")
    return con, semantic.emit(con, tmp / "semantic.yaml", "TEST", COHORTS, verified)
