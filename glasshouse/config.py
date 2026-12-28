"""Paths, thresholds, source layout and environment. Every constant lives here."""

from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

log = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = REPO_ROOT / "out" / "glasshouse.duckdb"
COHORT_DIR = REPO_ROOT / "cohorts"

# Query API: any count below this is refused (Slice 2).
MIN_CELL = 10

# Quarantine raw_row JSON: a single value longer than this is cut and marked.
RAW_VALUE_MAX_CHARS = 200

# The source layout. A data folder must hold these four files with at least these columns.
LAYOUT: dict[str, list[str]] = {
    "patients": [
        "Id", "BIRTHDATE", "DEATHDATE", "SSN", "DRIVERS", "PASSPORT", "PREFIX", "FIRST", "LAST",
        "SUFFIX", "MAIDEN", "MARITAL", "RACE", "ETHNICITY", "GENDER", "BIRTHPLACE", "ADDRESS",
        "CITY", "STATE", "COUNTY", "ZIP", "LAT", "LON", "HEALTHCARE_EXPENSES", "HEALTHCARE_COVERAGE",
    ],
    "conditions": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
    "medications": [
        "START", "STOP", "PATIENT", "PAYER", "ENCOUNTER", "CODE", "DESCRIPTION", "BASE_COST",
        "PAYER_COVERAGE", "DISPENSES", "TOTALCOST", "REASONCODE", "REASONDESCRIPTION",
    ],
    "observations": ["DATE", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"],
}

# SR-004: fields a row cannot be used without. Never ENCOUNTER, UNITS, STOP, DEATHDATE or REASON*,
# which are legitimately blank in the source (69,531 observation ENCOUNTERs are blank by design).
REQUIRED: dict[str, list[str]] = {
    "patients": ["Id", "BIRTHDATE"],
    "conditions": ["PATIENT", "START", "CODE"],
    "medications": ["PATIENT", "START", "CODE", "DESCRIPTION"],
    "observations": ["PATIENT", "DATE", "CODE", "VALUE"],
}

# SR-005 and SR-006: which observation is HbA1c, its plausible range, and the IFCC to NGSP equation
# (NGSP % = 0.0915 x IFCC mmol/mol + 2.15), rounded to 1 dp to match source precision.
HBA1C_CODE = "4548-4"
HBA1C_PCT_MIN = 2
HBA1C_PCT_MAX = 25
IFCC_SLOPE = "0.0915"
IFCC_INTERCEPT = "2.15"

# SR-016: literal strings that stand for a missing value. Read as NULL, never as 0.
SENTINELS = ("null",)

# SR-008: observation codes that carry no clinical measurement.
NON_CLINICAL_OBS_CODES = ("QALY", "DALY", "QOLS", "69453-9")

# SR-012: codes that legitimately carry several values at one instant.
MULTI_VALUED_OBS_CODES = ("75325-1", "21908-9", "29303009")

# Special-category observations (HIV status, sexual orientation, housing, abuse, cause of death).
# Never listed in semantic.yaml and refused by the query path.
SPECIAL_CATEGORY_OBS_CODES = ("55277-8", "76690-7", "71802-3", "28245-9", "69453-9")

# SR-015: brand forms stripped from a drug name, leaving the generic name: "[Epogen]" anywhere, "NDA020503 " in front.
BRAND_BRACKET = r"\s*\[[^\]]*\]"
NDA_PREFIX = r"^NDA\d+\s+"

# SR-017: (code, unit label as written, the code's own unit). Only where the code defines the unit: LOINC 33914-3
# is "Glomerular filtration rate/1.73 sq M.predicted", already per 1.73 m2, so mL/min is a label variant and
# no value changes. Globulin (10834-0) is deliberately absent: its g/L label contradicts values in the g/dL
# range, so relabelling or converting by label would corrupt 12,773 rows. SR-013 flags it instead.
UNIT_RELABELS = [("33914-3", "mL/min", "mL/min/{1.73_m2}")]

# SR-013: (code, unit label, plausible min, plausible max) for that label.
UNIT_MAGNITUDE_CHECKS = [("10834-0", "g/L", 10, 60)]


def deid_key() -> bytes:
    """The HMAC de-identification key. PHI-equivalent: never logged, never written."""
    load_dotenv(REPO_ROOT / ".env")
    key = os.environ.get("GLASSHOUSE_DEID_KEY", "")
    if not key or key == "replace-me":
        log.warning(
            "GLASSHOUSE_DEID_KEY is not set, so this run uses a one-off random key. "
            "Pseudo IDs will differ between runs; the cohort count will not. Set it in .env to fix."
        )
        return secrets.token_bytes(32)
    return key.encode()
