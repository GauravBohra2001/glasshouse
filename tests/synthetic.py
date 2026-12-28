"""A synthetic gold layer of 100 patients, big enough for counts above MIN_CELL. No real data.

patients 1..100; even keys are F; keys 1..5 deceased; keys 1..3 aged 18-29, the rest 50-59.
type 2 diabetes: keys 1..40. metformin: keys 1..30. HbA1c: keys 1..50, value 5.0 + key / 10.
CH-001 members: keys 1..20.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

from glasshouse import semantic
from glasshouse.db import connect

COHORTS = [{"id": "CH-001", "name": "test", "version": 1, "description": "test cohort",
            "router_terms": [["metformin"], ["hba1c", "a1c"], ["after", "later"]]}]


def build(tmp: Path) -> tuple[duckdb.DuckDBPyConnection, dict[str, Any]]:
    con = connect(tmp / "synthetic.duckdb")
    con.execute("""CREATE TABLE gold_dim_patient AS
        SELECT k AS patient_key, 'P-' || k AS pseudo_id, DATE '1970-01-01' AS birth_date_shifted,
               CASE WHEN k <= 3 THEN '18-29' ELSE '50-59' END AS age_band, k <= 5 AS deceased,
               CASE WHEN k % 2 = 0 THEN 'F' ELSE 'M' END AS gender, 'white' AS race, 'nonhispanic' AS ethnicity,
               'M' AS marital_status
        FROM range(1, 101) t(k)""")
    con.execute("""CREATE TABLE gold_fact_condition AS SELECT k AS patient_key, 'E' AS encounter_key, '44054006' AS code,
        'Diabetes' AS description, DATE '2010-01-01' AS start_date_shifted FROM range(1, 41) t(k)""")
    con.execute("""CREATE TABLE gold_fact_medication AS SELECT k AS patient_key, '860975' AS code,
        'metformin' AS description, DATE '2010-01-01' AS start_date_shifted, 50 AS age_at_start FROM range(1, 31) t(k)""")
    con.execute("""CREATE TABLE gold_fact_observation AS SELECT k AS patient_key, '4548-4' AS code,
        'Hemoglobin A1c/Hemoglobin.total in Blood' AS description, CAST(5.0 + k / 10 AS DECIMAL(18,4)) AS value_num,
        '%' AS units, DATE '2012-06-01' AS obs_date_shifted FROM range(1, 51) t(k)""")
    con.execute("CREATE TABLE gold_cohort_membership AS SELECT 'CH-001' AS cohort_id, k AS patient_key FROM range(1, 21) t(k)")
    return con, semantic.emit(con, tmp / "semantic.yaml", "TEST", COHORTS)
