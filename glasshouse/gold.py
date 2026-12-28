"""Gold: de-identified, date-shifted star schema. No direct identifier and no time of day reaches gold.

Dropped at silver to gold: every patients.csv column except the shifted birth date, an age band and a
deceased flag (so name, address, city, county, zip, lat, lon, SSN, drivers, passport, maiden name,
birthplace, HEALTHCARE_EXPENSES and HEALTHCARE_COVERAGE never arrive), every source ID, every
timestamp (minute:second is a per-patient fingerprint) and every text observation value.
ENCOUNTER and PAYER are HMAC-pseudonymised, not dropped, so encounter grouping survives.
The per-patient offset lives only in a TEMP table for the length of this connection.
"""

from __future__ import annotations

import logging
from datetime import datetime

import duckdb

from glasshouse.bronze import log_run
from glasshouse.privacy import offset_days_sql, pads, pseudo_id_sql, tag_sql
from glasshouse.silver import completed_years

log = logging.getLogger(__name__)

_AGE_BAND = """CASE WHEN age >= 90 THEN '90+' WHEN age < 18 THEN '0-17' WHEN age < 30 THEN '18-29'
                    ELSE CAST(age // 10 * 10 AS VARCHAR) || '-' || CAST(age // 10 * 10 + 9 AS VARCHAR) END"""


def build(con: duckdb.DuckDBPyConnection, key: bytes, batch_id: str) -> None:
    params = pads(key)
    started = datetime.now()

    # Patient keys are numbered in pseudo_id order, so a key says nothing about the source file order.
    # age_band uses true dates: age at death, or at the last observation in the data for the living.
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE pmap AS
            WITH p AS (
              SELECT patient_sk, birth_date, death_date,
                     {pseudo_id_sql('src_patient_id')} AS pseudo_id,
                     {offset_days_sql('src_patient_id')} AS offset_days
              FROM silver_patients),
            ref AS (SELECT max(obs_date) AS data_end FROM silver_observations)
            SELECT row_number() OVER (ORDER BY pseudo_id) AS patient_key, p.*,
                   {completed_years('birth_date', 'coalesce(death_date, ref.data_end)')} AS age
            FROM p, ref""",
        params,
    )
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE idmap AS
            SELECT 'encounter' AS kind, id, {tag_sql('encounter', 'id')} AS tag FROM (
              SELECT encounter_id AS id FROM silver_conditions UNION SELECT encounter_id FROM silver_medications
              UNION SELECT encounter_id FROM silver_observations) WHERE id IS NOT NULL
            UNION ALL
            SELECT 'payer', id, {tag_sql('payer', 'id')} FROM (SELECT DISTINCT payer_id AS id FROM silver_medications)
            WHERE id IS NOT NULL""",
        params,
    )
    con.execute(
        f"""CREATE OR REPLACE TABLE gold_dim_patient AS
            SELECT patient_key, pseudo_id, birth_date + offset_days AS birth_date_shifted,
                   {_AGE_BAND} AS age_band, death_date IS NOT NULL AS deceased
            FROM pmap ORDER BY patient_key"""
    )
    enc = "LEFT JOIN idmap e ON e.kind = 'encounter' AND e.id = x.encounter_id"
    con.execute(
        f"""CREATE OR REPLACE TABLE gold_fact_condition AS
            SELECT m.patient_key, e.tag AS encounter_key, x.code, x.description,
                   x.start_date + m.offset_days AS start_date_shifted, x.stop_date + m.offset_days AS stop_date_shifted,
                   x._src_file, x._src_line
            FROM silver_conditions x JOIN pmap m USING (patient_sk) {enc}"""
    )
    # age_at_start is carried from silver, where it was computed from true dates. Never recompute it here.
    con.execute(
        f"""CREATE OR REPLACE TABLE gold_fact_medication AS
            SELECT m.patient_key, e.tag AS encounter_key, y.tag AS payer_key, x.code, x.description,
                   x.start_date + m.offset_days AS start_date_shifted, x.stop_date + m.offset_days AS stop_date_shifted,
                   x.age_at_start, x._src_file, x._src_line
            FROM silver_medications x JOIN pmap m USING (patient_sk) {enc}
            LEFT JOIN idmap y ON y.kind = 'payer' AND y.id = x.payer_id"""
    )
    con.execute(
        f"""CREATE OR REPLACE TABLE gold_fact_observation AS
            SELECT m.patient_key, e.tag AS encounter_key, x.code, x.description, x.value_num, x.units,
                   x.obs_date + m.offset_days AS obs_date_shifted, x._src_file, x._src_line
            FROM silver_observations x JOIN pmap m USING (patient_sk) {enc}"""
    )
    for silver, gold in (("silver_patients", "gold_dim_patient"), ("silver_conditions", "gold_fact_condition"),
                         ("silver_medications", "gold_fact_medication"), ("silver_observations", "gold_fact_observation")):
        rows_in = con.execute(f"SELECT count(*) FROM {silver}").fetchone()[0]
        rows_out = con.execute(f"SELECT count(*) FROM {gold}").fetchone()[0]
        log_run(con, batch_id, "gold", gold, rows_in, rows_out, 0, started)
        log.info("%s: %d rows", gold, rows_out)
