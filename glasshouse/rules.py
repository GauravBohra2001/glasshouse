"""The rule registry: the single source of truth for silver checks, the quarantine log and the docs.

Three kinds of SQL hang off a rule:
- checks:    table -> expression over stg_<table> that yields a reason string, or NULL if the row passes.
             Quarantine checks run in QUARANTINE_ORDER; a row is quarantined by the first it fails.
- rows_sql:  table -> query returning (_src_file, _src_line, detail) for every row a repair changed
             or a flag marked. Repairs read stg_<table>; flags read silver_<table>.
- count_sql: a query returning one number, for a repair applied to every row of a kind.
The helper columns these refer to (birth_date, _dup_rank, value_num ...) are built in silver.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from glasshouse import config

Action = Literal["quarantine", "repair", "flag"]


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    kahn_category: str
    action: Action
    description: str
    checks: dict[str, str] = field(default_factory=dict)
    rows_sql: dict[str, str] = field(default_factory=dict)
    count_sql: str | None = None


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def _blank(table: str) -> str:
    cols = config.REQUIRED[table]
    any_blank = " OR ".join(f'"{c}" IS NULL' for c in cols)
    names = ", ".join(f"CASE WHEN \"{c}\" IS NULL THEN '{c}' END" for c in cols)
    return f"CASE WHEN {any_blank} THEN 'required field blank: ' || concat_ws(', ', {names}) END"


def _malformed(pairs: list[tuple[str, str]]) -> str:
    """pairs of (raw column, parsed column). A present raw value that failed to parse is malformed."""
    bad = [f'("{raw}" IS NOT NULL AND {parsed} IS NULL)' for raw, parsed in pairs]
    names = ", ".join(
        f"CASE WHEN \"{raw}\" IS NOT NULL AND {parsed} IS NULL THEN '{raw}=' || left(\"{raw}\", 40) END"
        for raw, parsed in pairs
    )
    return f"CASE WHEN {' OR '.join(bad)} THEN 'value does not match its declared format: ' || concat_ws(', ', {names}) END"


_DUP = "CASE WHEN _dup_rank > 1 THEN 'exact duplicate of src_line ' || _dup_of END"
_ORPHAN = "CASE WHEN patient_sk IS NULL THEN 'PATIENT ' || PATIENT || ' not found among valid patients' END"
_HBA1C_UNIT_OK = "('%', 'mmol/mol')"


def _event_dates(col: str, label: str) -> str:
    return (
        f"CASE WHEN {col} < birth_date THEN '{label} ' || {col} || ' is before BIRTHDATE ' || birth_date "
        f"WHEN {col} > _run_date THEN '{label} ' || {col} || ' is after the run date' END"
    )


RULES: list[Rule] = [
    Rule("SR-004", "Required field blank", "Completeness, atemporal", "quarantine",
         "A field the row cannot be used without is blank. Required fields are listed per table in config.REQUIRED.",
         checks={t: _blank(t) for t in config.LAYOUT}),
    Rule("SR-001", "Value does not match its declared format", "Conformance, value", "quarantine",
         "Dates must be YYYY-MM-DD, timestamps YYYY-MM-DDTHH:MM:SSZ (strict strptime, never a lenient cast), "
         "and a numeric observation VALUE must parse as a number.",
         checks={
             "patients": _malformed([("BIRTHDATE", "birth_date"), ("DEATHDATE", "death_date")]),
             "conditions": _malformed([("START", "start_date"), ("STOP", "stop_date")]),
             "medications": _malformed([("START", "start_ts"), ("STOP", "stop_ts")]),
             "observations": "coalesce(" + _malformed([("DATE", "obs_ts")]) + ", CASE WHEN TYPE = 'numeric' "
             "AND VALUE IS NOT NULL AND value_src_num IS NULL THEN 'numeric VALUE does not parse: ' || left(VALUE, 40) END)",
         }),
    Rule("SR-003", "Exact duplicate row", "Plausibility, uniqueness", "quarantine",
         "Identical on every source column to an earlier row. The lowest _src_line is kept.",
         checks={t: _DUP for t in config.LAYOUT}),
    Rule("SR-002", "PATIENT not present in patients.csv", "Conformance, relational", "quarantine",
         "The row's PATIENT is not the Id of any valid patient.",
         checks={t: _ORPHAN for t in ("conditions", "medications", "observations")}),
    Rule("SR-006", "HbA1c not in %", "Conformance, value", "repair",
         "HbA1c in mmol/mol is converted to % (0.0915 x mmol/mol + 2.15, rounded to 1 dp, DECIMAL(4,1)). "
         "Any other unit, or none, cannot be converted and is quarantined.",
         checks={"observations": f"CASE WHEN _is_hba1c AND value_src_num IS NOT NULL AND coalesce(lower(units_clean), '') "
                 f"NOT IN {_HBA1C_UNIT_OK} THEN 'HbA1c unit ' || coalesce('''' || units_clean || '''', 'blank') "
                 f"|| ' is not % and cannot be converted' END"},
         rows_sql={"observations": "SELECT _src_file, _src_line, 'HbA1c ' || value_src_num || ' mmol/mol -> ' || value_num "
                   "|| ' %' AS detail FROM stg_observations WHERE _rule_id IS NULL AND _is_hba1c "
                   "AND lower(units_clean) = 'mmol/mol'"}),
    Rule("SR-005", "HbA1c outside 2 to 25 %", "Plausibility, atemporal", "quarantine",
         "An HbA1c, after any SR-006 conversion, outside the physiological range. Runs after SR-006.",
         checks={"observations": f"CASE WHEN _is_hba1c AND value_num IS NOT NULL AND (value_num < {config.HBA1C_PCT_MIN} "
                 f"OR value_num > {config.HBA1C_PCT_MAX}) THEN 'HbA1c ' || value_num || ' % is outside "
                 f"{config.HBA1C_PCT_MIN} to {config.HBA1C_PCT_MAX} %' END"}),
    Rule("SR-007", "Event before birth or after the run date", "Plausibility, temporal", "quarantine",
         "An event dated before the patient's birth, or after the date this batch ran. "
         "Events after death are SR-010, a flag, not this rule.",
         checks={
             "patients": "CASE WHEN birth_date > _run_date THEN 'BIRTHDATE is after the run date' "
                         "WHEN death_date < birth_date THEN 'DEATHDATE is before BIRTHDATE' "
                         "WHEN death_date > _run_date THEN 'DEATHDATE is after the run date' END",
             "conditions": _event_dates("start_date", "START"),
             "medications": _event_dates("start_date", "START"),
             "observations": _event_dates("obs_date", "DATE"),
         }),
    Rule("SR-014", "Timestamp normalised to UTC wall clock", "Conformance, value", "repair",
         "Source timestamps end in Z. They are parsed as naive UTC with strict strptime, and the calendar date "
         "is the first 10 characters as written. Never cast through TIMESTAMPTZ.",
         count_sql="SELECT (SELECT count(*) FROM silver_medications) + (SELECT count(*) FROM silver_observations)"),
    Rule("SR-015", "Drug name normalised to one generic name per RxNorm code", "Conformance, value", "repair",
         "Every row of an RxNorm code takes one generic name: the most frequent spelling for that code (so tall-man "
         "casing such as PACLitaxel collapses), with brand forms removed: a bracketed brand such as [Epogen] and an "
         "NDA prefix such as NDA020503.",
         rows_sql={"medications": "SELECT _src_file, _src_line, '''' || DESCRIPTION || ''' -> ''' || description_canon "
                   "|| '''' AS detail FROM stg_medications WHERE _rule_id IS NULL AND DESCRIPTION <> description_canon"}),
    Rule("SR-016", "Sentinel value read as NULL", "Conformance, value", "repair",
         f"A literal sentinel string ({_quoted(config.SENTINELS)}) stands for a missing value. It becomes NULL, never 0.",
         rows_sql={"observations": "SELECT _src_file, _src_line, 'UNITS ''' || UNITS || ''' -> NULL' AS detail "
                   f"FROM stg_observations WHERE _rule_id IS NULL AND UNITS IN ({_quoted(config.SENTINELS)})"}),
    Rule("SR-017", "Unit label normalised to the code's own unit", "Conformance, value", "repair",
         "Where one code carries two labels for the same unit, every row takes the unit the code defines. "
         "Applied only where the code itself defines the unit (eGFR, LOINC 33914-3, per 1.73 m2); never by label "
         "alone, so globulin stays flagged by SR-013 and unconverted. Values are not changed.",
         rows_sql={"observations": "SELECT _src_file, _src_line, CODE || ' UNITS ''' || units_clean || ''' -> ''' "
                   "|| units_out || '''' AS detail FROM stg_observations WHERE _rule_id IS NULL "
                   "AND units_out IS DISTINCT FROM units_clean AND NOT (_is_hba1c AND lower(units_clean) = 'mmol/mol')"}),
    Rule("SR-008", "Patient with no clinical observations", "Completeness, atemporal", "flag",
         "A valid patient whose only observations, if any, are QALY, DALY, QOLS or cause of death.",
         rows_sql={"patients": "SELECT p._src_file, p._src_line, 'no clinical observations' AS detail FROM silver_patients p "
                   "WHERE NOT EXISTS (SELECT 1 FROM silver_observations o WHERE o.patient_sk = p.patient_sk "
                   f"AND o.code NOT IN ({_quoted(config.NON_CLINICAL_OBS_CODES)}))"}),
    Rule("SR-009", "Medication cost does not reconcile", "Conformance, computational", "flag",
         "TOTALCOST must equal BASE_COST x DISPENSES within 0.01, and PAYER_COVERAGE must not exceed TOTALCOST.",
         rows_sql={"medications": "SELECT _src_file, _src_line, 'TOTALCOST ' || total_cost || ', BASE_COST x DISPENSES ' "
                   "|| (base_cost * dispenses) || ', PAYER_COVERAGE ' || payer_coverage AS detail FROM silver_medications "
                   "WHERE abs(base_cost * dispenses - total_cost) > 0.01 OR payer_coverage > total_cost"}),
    Rule("SR-010", "Event after death", "Plausibility, temporal", "flag",
         "An event dated after the patient's DEATHDATE. Kept, because the source does this routinely (1 day for "
         "medications, up to 15 days for cause-of-death records).",
         rows_sql={t: f"SELECT x._src_file, x._src_line, '{col} ' || x.{col} || ' is after DEATHDATE ' || p.death_date AS detail "
                   f"FROM silver_{t} x JOIN silver_patients p USING (patient_sk) WHERE x.{col} > p.death_date"
                   for t, col in (("conditions", "start_date"), ("medications", "start_date"), ("observations", "obs_date"))}),
    Rule("SR-011", "STOP before START", "Plausibility, temporal", "flag",
         "A medication or condition that stops before it starts. START is still usable.",
         rows_sql={"medications": "SELECT _src_file, _src_line, 'STOP ' || stop_ts || ' is before START ' || start_ts AS detail "
                   "FROM silver_medications WHERE stop_ts < start_ts",
                   "conditions": "SELECT _src_file, _src_line, 'STOP ' || stop_date || ' is before START ' || start_date "
                   "AS detail FROM silver_conditions WHERE stop_date < start_date"}),
    Rule("SR-012", "Conflicting values at the same instant", "Plausibility, uniqueness", "flag",
         "Same patient, encounter, code, description and timestamp, but different values. "
         "Codes that legitimately carry several values are exempt.",
         rows_sql={"observations": "SELECT _src_file, _src_line, 'one of ' || n || ' different values at ' || obs_ts AS detail "
                   "FROM (SELECT *, count(DISTINCT coalesce(CAST(value_num AS VARCHAR), value_text)) OVER "
                   "(PARTITION BY patient_sk, encounter_id, code, description, obs_ts) AS n FROM silver_observations "
                   f"WHERE code NOT IN ({_quoted(config.MULTI_VALUED_OBS_CODES)})) WHERE n > 1"}),
    Rule("SR-013", "Unit label contradicts magnitude", "Conformance, value", "flag",
         "A value outside the plausible range for its unit label, e.g. globulin labelled g/L with g/dL "
         "magnitudes. Flagged, never converted by label.",
         rows_sql={"observations": " UNION ALL ".join(
             f"SELECT _src_file, _src_line, '{code} ' || value_num || ' {unit} is outside {lo} to {hi} {unit}' AS detail "
             f"FROM silver_observations WHERE code = '{code}' AND units = '{unit}' AND (value_num < {lo} OR value_num > {hi})"
             for code, unit, lo, hi in config.UNIT_MAGNITUDE_CHECKS)}),
]

BY_ID: dict[str, Rule] = {r.id: r for r in RULES}
QUARANTINE_ORDER: list[Rule] = [r for r in RULES if r.checks]
