"""Gold: de-identified, date-shifted star schema. No direct identifier and no time of day reaches gold.

Dropped at silver to gold: name, prefix, suffix, address, city, county, state, zip, lat, lon, SSN,
drivers, passport, maiden name, birthplace, HEALTHCARE_EXPENSES, HEALTHCARE_COVERAGE, every source ID,
every timestamp (minute:second is a per-patient fingerprint) and every text observation value.
ENCOUNTER and PAYER are HMAC-pseudonymised, not dropped, so encounter grouping survives.
The per-patient offset lives only in a TEMP table for the length of this connection.

Each queryable field is declared with @semantic_field on the function that produces it.
"""

from __future__ import annotations

import logging
from datetime import datetime

import duckdb

from glasshouse.bronze import log_run
from glasshouse.privacy import offset_days_sql, pads, pseudo_id_sql, tag_sql
from glasshouse.semantic import semantic_field
from glasshouse.silver import completed_years

log = logging.getLogger(__name__)

_AGE_BAND = """CASE WHEN age >= 90 THEN '90+' WHEN age < 18 THEN '0-17' WHEN age < 30 THEN '18-29'
                    ELSE CAST(age // 10 * 10 AS VARCHAR) || '-' || CAST(age // 10 * 10 + 9 AS VARCHAR) END"""
_ENC = "LEFT JOIN idmap e ON e.kind = 'encounter' AND e.id = x.encounter_id"
_PATIENT_RULES = ["SR-001", "SR-004", "SR-007"]
_EVENT_RULES = ["SR-001", "SR-002", "SR-003", "SR-004", "SR-007"]


# What never becomes a queryable field, and why. tests/test_catalog.py checks that every source column is
# either behind a field in the catalog or listed here, so a new column cannot go missing without a reason.
EXCLUDED: list[dict[str, object]] = [
    {"name": "Names and government identifiers", "columns": ["SSN", "DRIVERS", "PASSPORT", "PREFIX", "FIRST", "LAST", "SUFFIX",
                                                             "MAIDEN"],
     "reason": "They name a person. They're dropped before gold, not masked."},
    {"name": "Geography of every kind", "columns": ["BIRTHPLACE", "ADDRESS", "CITY", "STATE", "COUNTY", "ZIP", "LAT", "LON"],
     "reason": "A place narrows a small cohort to a few people. Dropped before gold, state included."},
    {"name": "Lifetime healthcare totals", "columns": ["HEALTHCARE_EXPENSES", "HEALTHCARE_COVERAGE"],
     "reason": "To the cent, an amount is close to unique per patient, so it identifies someone on its own. Dropped before gold."},
    {"name": "Source record IDs", "columns": ["Id", "PATIENT", "ENCOUNTER", "PAYER"],
     "reason": "Replaced by keyed pseudonyms, which gold uses for joins. You can't filter by them."},
    {"name": "Exact dates and time of day", "columns": ["START", "STOP"],
     "reason": "Dates are shifted per patient, and only the shifted year of an observation can be asked for. Time of day is "
               "dropped, because its pattern can follow a patient through a date shift."},
    {"name": "Special-category observations", "columns": [],
     "reason": "HIV status, sexual orientation, housing, abuse and cause of death. The query path refuses their codes by name."},
    {"name": "Text results", "columns": ["TYPE"],
     "reason": "Free text can hold anything, including names. It stays in silver, and only numeric results reach gold."},
    {"name": "Medication costs and reasons", "columns": ["BASE_COST", "PAYER_COVERAGE", "DISPENSES", "TOTALCOST", "REASONCODE",
                                                          "REASONDESCRIPTION"],
     "reason": "Costs are checked in silver by SR-009 and go no further. The catalog has one metric, a count of patients."},
]


def _maps(con: duckdb.DuckDBPyConnection, params: dict[str, bytes]) -> None:
    """TEMP maps from silver IDs to gold keys. patient_key follows pseudo_id order, not file order."""
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE pmap AS
            WITH p AS (SELECT patient_sk, birth_date, death_date, gender, race, ethnicity, marital_status,
                              {pseudo_id_sql('src_patient_id')} AS pseudo_id,
                              {offset_days_sql('src_patient_id')} AS offset_days
                       FROM silver_patients),
                 ref AS (SELECT max(obs_date) AS data_end FROM silver_observations)
            SELECT row_number() OVER (ORDER BY pseudo_id) AS patient_key, p.*,
                   {completed_years('birth_date', 'coalesce(death_date, ref.data_end)')} AS age
            FROM p, ref""", params)
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE idmap AS
            SELECT 'encounter' AS kind, id, {tag_sql('encounter', 'id')} AS tag FROM (
              SELECT encounter_id AS id FROM silver_conditions UNION SELECT encounter_id FROM silver_medications
              UNION SELECT encounter_id FROM silver_observations) WHERE id IS NOT NULL
            UNION ALL
            SELECT 'payer', id, {tag_sql('payer', 'id')} FROM (SELECT DISTINCT payer_id AS id FROM silver_medications)
            WHERE id IS NOT NULL""", params)


@semantic_field(name="gender", grain="patient", column="{x}.gender", list_values=True, operators=["eq", "neq", "in"],
                description="Administrative gender as recorded in the source: F or M.",
                synonyms=[], derived_from=["bronze_patients.GENDER"], rules=_PATIENT_RULES)
@semantic_field(name="race", grain="patient", column="{x}.race", list_values=True, operators=["eq", "neq", "in"],
                description="Race as recorded in the source. Values held by fewer than 10 patients are not listed.",
                synonyms=[], derived_from=["bronze_patients.RACE"], rules=_PATIENT_RULES)
@semantic_field(name="ethnicity", grain="patient", column="{x}.ethnicity", list_values=True,
                operators=["eq", "neq", "in"], description="Ethnicity as recorded: hispanic or nonhispanic.",
                synonyms=[], derived_from=["bronze_patients.ETHNICITY"], rules=_PATIENT_RULES)
@semantic_field(name="marital_status", grain="patient", column="{x}.marital_status", list_values=True,
                operators=["eq", "neq", "in"],
                description="Marital status as recorded: M (married) or S (single). Blank for some patients; "
                            "a blank never matches a filter.",
                synonyms=[], derived_from=["bronze_patients.MARITAL"], rules=_PATIENT_RULES)
@semantic_field(name="age_band", grain="patient", column="{x}.age_band", list_values=True,
                operators=["eq", "neq", "in"],
                description="Age band in completed years from true dates: at death for the deceased, at the last "
                            "observation in the data for the living. 90 and over is '90+'.",
                synonyms=[], derived_from=["bronze_patients.BIRTHDATE", "bronze_patients.DEATHDATE",
                                           "bronze_observations.DATE"], rules=_PATIENT_RULES)
@semantic_field(name="deceased", grain="patient", column="{x}.deceased", value_type="boolean", list_values=True,
                operators=["eq"], description="True if the source records a death date.",
                synonyms=[], derived_from=["bronze_patients.DEATHDATE"], rules=_PATIENT_RULES)
def _dim_patient(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        f"""CREATE OR REPLACE TABLE gold_dim_patient AS
            SELECT patient_key, pseudo_id, birth_date + offset_days AS birth_date_shifted, {_AGE_BAND} AS age_band,
                   death_date IS NOT NULL AS deceased, gender, race, ethnicity, marital_status
            FROM pmap ORDER BY patient_key""")


@semantic_field(name="condition_code", grain="condition", column="{x}.code", list_values=True, label_column="description",
                operators=["eq", "in"],
                description="SNOMED CT code of a diagnosis the patient has, at any date. Type 2 diabetes is 44054006.",
                synonyms=["SNOMED", "SNOMED CT"],
                derived_from=["bronze_conditions.CODE", "bronze_conditions.DESCRIPTION"], rules=_EVENT_RULES,
                value_synonyms={"44054006": ["type 2 diabetes", "type ii diabetes", "t2dm", "t2d", "diabetes mellitus type 2"]})
def _fact_condition(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        f"""CREATE OR REPLACE TABLE gold_fact_condition AS
            SELECT m.patient_key, e.tag AS encounter_key, x.code, x.description,
                   x.start_date + m.offset_days AS start_date_shifted, x.stop_date + m.offset_days AS stop_date_shifted,
                   x._src_file, x._src_line
            FROM silver_conditions x JOIN pmap m USING (patient_sk) {_ENC}""")


@semantic_field(name="medication_code", grain="medication", column="{x}.code", list_values=True, label_column="description",
                operators=["eq", "in"],
                description="RxNorm code of a medication the patient was prescribed, at any date. Metformin is 860975.",
                synonyms=["RxNorm"],
                derived_from=["bronze_medications.CODE", "bronze_medications.DESCRIPTION"],
                rules=[*_EVENT_RULES, "SR-014", "SR-015"], value_synonyms={"860975": ["metformin"]})
def _fact_medication(con: duckdb.DuckDBPyConnection) -> None:
    # age_at_start is carried from silver, where it was computed from true dates. Never recompute it here.
    con.execute(
        f"""CREATE OR REPLACE TABLE gold_fact_medication AS
            SELECT m.patient_key, e.tag AS encounter_key, y.tag AS payer_key, x.code, x.description,
                   x.start_date + m.offset_days AS start_date_shifted, x.stop_date + m.offset_days AS stop_date_shifted,
                   x.age_at_start, x._src_file, x._src_line
            FROM silver_medications x JOIN pmap m USING (patient_sk) {_ENC}
            LEFT JOIN idmap y ON y.kind = 'payer' AND y.id = x.payer_id""")


_OBS_RULES = [*_EVENT_RULES, "SR-014", "SR-016"]


@semantic_field(name="observation_code", grain="observation", column="{x}.code", list_values=True,
                label_column="description", operators=["eq", "in"],
                description="LOINC code of a lab, vital or survey observation. HbA1c is 4548-4. Filters on "
                            "observation_code, observation_value and observation_year apply to the same observation row.",
                synonyms=["LOINC"],
                derived_from=["bronze_observations.CODE", "bronze_observations.DESCRIPTION"], rules=_OBS_RULES,
                value_synonyms={"4548-4": ["hba1c", "a1c", "hemoglobin a1c", "haemoglobin a1c", "glycated hemoglobin"]})
@semantic_field(name="observation_value", grain="observation", column="{x}.value_num", value_type="number",
                groupable=False, operators=["eq", "gt", "gte", "lt", "lte", "between"],
                description="Numeric result of the observation, in the units of its code (HbA1c in %, mmol/mol converted). "
                            "Text results are not available.",
                synonyms=[],
                derived_from=["bronze_observations.VALUE", "bronze_observations.UNITS"],
                rules=[*_OBS_RULES, "SR-005", "SR-006", "SR-013", "SR-017"])
@semantic_field(name="observation_year", grain="observation", column="year({x}.obs_date_shifted)", value_type="integer",
                operators=["eq", "gt", "gte", "lt", "lte", "between"],
                description="Calendar year of the observation after the per-patient date shift of up to 365 days, "
                            "so it can differ from the true year by one.",
                synonyms=[], derived_from=["bronze_observations.DATE"], rules=_OBS_RULES)
def _fact_observation(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        f"""CREATE OR REPLACE TABLE gold_fact_observation AS
            SELECT m.patient_key, e.tag AS encounter_key, x.code, x.description, x.value_num, x.units,
                   x.obs_date + m.offset_days AS obs_date_shifted, x._src_file, x._src_line
            FROM silver_observations x JOIN pmap m USING (patient_sk) {_ENC}""")


@semantic_field(name="cohort", grain="cohort", column="{x}.cohort_id || ':' || {x}.variant", list_values=True,
                groupable=False, operators=["eq"],
                description="Membership of a versioned cohort definition from cohorts/, as cohort:variant. "
                            "CH-001 is the research question: adults at first metformin, type 2 diabetes, and an "
                            "HbA1c above 5.7 % on a later calendar day. Its variants are declared ambiguity.",
                synonyms=[],
                derived_from=["cohorts/CH-001-metformin-hba1c.yaml", "gold_fact_medication", "gold_fact_condition",
                              "gold_fact_observation"],
                rules=["SR-001", "SR-002", "SR-003", "SR-004", "SR-005", "SR-006", "SR-007", "SR-014"])
def cohort_membership(con: duckdb.DuckDBPyConnection, rows: list[tuple[str, str, int]]) -> None:
    con.execute("CREATE OR REPLACE TABLE gold_cohort_membership (cohort_id VARCHAR, variant VARCHAR, patient_key BIGINT)")
    if rows:
        con.executemany("INSERT INTO gold_cohort_membership VALUES (?, ?, ?)", [list(r) for r in rows])


def build(con: duckdb.DuckDBPyConnection, key: bytes, batch_id: str) -> None:
    started = datetime.now()
    _maps(con, pads(key))
    _dim_patient(con)
    _fact_condition(con)
    _fact_medication(con)
    _fact_observation(con)
    for silver, gold in (("silver_patients", "gold_dim_patient"), ("silver_conditions", "gold_fact_condition"),
                         ("silver_medications", "gold_fact_medication"), ("silver_observations", "gold_fact_observation")):
        rows_in = con.execute(f"SELECT count(*) FROM {silver}").fetchone()[0]
        rows_out = con.execute(f"SELECT count(*) FROM {gold}").fetchone()[0]
        log_run(con, batch_id, "gold", gold, rows_in, rows_out, 0, started)
        log.info("%s: %d rows", gold, rows_out)
