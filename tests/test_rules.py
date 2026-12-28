"""Each rule fires on its crafted fixture row and on nothing clean."""

from __future__ import annotations

import json

from conftest import pid

from glasshouse.rules import BY_ID, QUARANTINE_ORDER, RULES


def test_registry_is_consistent() -> None:
    assert len(BY_ID) == len(RULES)
    assert [r.id for r in QUARANTINE_ORDER][:3] == ["SR-004", "SR-001", "SR-003"]
    assert QUARANTINE_ORDER.index(BY_ID["SR-006"]) < QUARANTINE_ORDER.index(BY_ID["SR-005"])  # convert before range
    for r in RULES:
        assert r.kahn_category.split(",")[0] in {"Conformance", "Completeness", "Plausibility"}
        assert r.checks or r.rows_sql or r.count_sql, r.id


def test_quarantine_counts(mini_db) -> None:
    got = dict(mini_db.execute("SELECT rule_id, count(*) FROM silver_quarantine GROUP BY 1").fetchall())
    assert got == {"SR-001": 2, "SR-002": 2, "SR-003": 1, "SR-004": 1, "SR-005": 1, "SR-006": 1, "SR-007": 1}


def test_flag_and_repair_counts(mini_db) -> None:
    got = dict(mini_db.execute("SELECT rule_id || ':' || action, count(*) FROM silver_flags GROUP BY 1").fetchall())
    assert got == {"SR-006:repair": 1, "SR-015:repair": 3, "SR-016:repair": 1, "SR-017:repair": 1, "SR-008:flag": 1,
                   "SR-009:flag": 1,
                   "SR-010:flag": 1, "SR-011:flag": 1, "SR-012:flag": 2, "SR-013:flag": 1}


def test_clean_patient_rows_never_quarantined_or_flagged(mini_db) -> None:
    rows = mini_db.execute("SELECT rule_id, raw_row FROM silver_quarantine").fetchall()
    p1 = [rule for rule, raw in rows if json.loads(raw).get("PATIENT") == pid(1)]
    assert p1 == ["SR-003"]  # only the planted duplicate copy
    flagged = mini_db.execute(
        "SELECT count(*) FROM silver_flags f JOIN silver_observations o ON o._src_line = f.src_line "
        "AND f.src_file = 'observations.csv' JOIN silver_patients p USING (patient_sk) WHERE p.src_patient_id = ?",
        [pid(1)]).fetchone()[0]
    assert flagged == 0


def test_duplicate_keeps_lowest_line(mini_db) -> None:
    reason = mini_db.execute("SELECT reason FROM silver_quarantine WHERE rule_id = 'SR-003'").fetchone()[0]
    assert reason == "exact duplicate of src_line 1"


def test_mmol_repair_rounds_to_one_decimal(mini_db) -> None:
    value, units, typ = mini_db.execute(
        "SELECT o.value_num, o.units, typeof(o.value_num) FROM silver_observations o JOIN silver_patients p USING "
        "(patient_sk) WHERE p.src_patient_id = ? AND o.code = '4548-4'", [pid(6)]).fetchone()
    assert (str(value), units) == ("5.7000", "%")
    assert typ.startswith("DECIMAL")


def test_raw_row_truncates_long_values(mini_db) -> None:
    raw = json.loads(mini_db.execute("SELECT raw_row FROM silver_quarantine WHERE rule_id = 'SR-007'").fetchone()[0])
    assert raw["VALUE"] == "A" * 200 + " [truncated from 300 chars]"


def test_sentinel_becomes_null_not_zero(mini_db) -> None:
    units = mini_db.execute("SELECT units FROM silver_observations WHERE code = '69453-9'").fetchone()[0]
    assert units is None


def test_layers_reconcile(mini_db) -> None:
    bad = mini_db.execute("SELECT count(*) FROM run_log WHERE status <> 'ok' OR rows_in <> rows_out + rows_quarantined")
    assert bad.fetchone()[0] == 0


def test_egfr_unit_label_is_normalised_and_the_value_is_untouched(mini_db) -> None:
    rows = mini_db.execute("SELECT units, value_num FROM silver_observations WHERE code = '33914-3'").fetchall()
    assert [(u, str(v)) for u, v in rows] == [("mL/min/{1.73_m2}", "71.0000")]


def test_globulin_is_flagged_never_relabelled(mini_db) -> None:
    units = mini_db.execute("SELECT DISTINCT units FROM silver_observations WHERE code = '10834-0'").fetchall()
    assert units == [("g/L",)]  # SR-013 flags it; converting by label would corrupt it


def test_drug_names_lose_brand_brackets_and_nda_prefixes(mini_db) -> None:
    names = dict(mini_db.execute("SELECT code, any_value(description) FROM silver_medications "
                                 "WHERE code IN ('865098', '2123111', '583214') GROUP BY 1").fetchall())
    assert names == {"865098": "Insulin Lispro 100 UNT/ML Injectable Solution",
                     "2123111": "200 ACTUAT Albuterol 0.09 MG/ACTUAT Metered Dose Inhaler",
                     "583214": "PACLitaxel 100 MG Injection"}
