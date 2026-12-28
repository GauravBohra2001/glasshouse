"""Run and Catalog: complete, and nothing true-dated or identifying leaves through a reason string."""

from __future__ import annotations

import json
import re

import pytest

from glasshouse import catalog, config, gold, pipeline, semantic
from glasshouse.privacy import redact
from glasshouse.rules import RULES
from glasshouse.semantic import FIELDS


def test_every_source_column_is_queryable_or_listed_as_excluded() -> None:
    source = {c for cols in config.LAYOUT.values() for c in cols}
    behind = {d.split(".")[1] for f in FIELDS.values() for d in f.derived_from if d.startswith("bronze_")}
    excluded = {c for e in gold.EXCLUDED for c in e["columns"]}
    assert source - behind - excluded == set()
    assert excluded - source == set()
    assert behind & excluded == set()


def test_run_summary_matches_the_run(mini_run, mini_db) -> None:
    result, _ = mini_run
    s = catalog.run_summary(mini_db)
    assert s["rows_in"] == sum(result.bronze_rows.values())
    assert s["rows_in"] - s["quarantined"] == s["rows_out"]
    assert {(r.rule_id, r.action, r.rows) for r in s["rules"]} == set(result.rule_counts)
    assert {r.rule_id for r in s["rules"]} == {r.id for r in RULES}


def test_no_rule_row_shows_a_date_or_an_id(mini_run, mini_db) -> None:
    result, _ = mini_run
    ids = {r[0] for r in mini_db.execute('SELECT "Id" FROM bronze_patients').fetchall()}
    seen = 0
    for rule_id, action, n in result.rule_counts:
        out = catalog.rule_rows(mini_db, rule_id, action)
        assert set(out["rows"][0] if out["rows"] else {"file", "line", "what", "reason"}) == {"file", "line", "what", "reason"}
        text = json.dumps(out["rows"])
        assert not re.search(r"\d{4}-\d{2}-\d{2}", text), (rule_id, text)
        assert not any(i in text for i in ids), rule_id
        seen += len(out["rows"])
    assert seen > 0


@pytest.mark.parametrize(("raw", "safe"), [
    ("start_date 1961-11-18 is after DEATHDATE 1961-11-17", "start_date [date] is after DEATHDATE [date]"),
    ("STOP 1973-08-21 23:52:32 is before START 1973-08-27 23:50:32", "STOP [date] is before START [date]"),
    ("PATIENT not-a-uuid 7 not found among valid patients", "PATIENT [id] not found among valid patients"),
    ("value does not match its declared format: BIRTHDATE=Jan 5, 1970, DEATHDATE=5/6/71",
     "value does not match its declared format: BIRTHDATE=[withheld], DEATHDATE=[withheld]"),
    ("numeric VALUE does not parse: Jane Roe", "numeric VALUE does not parse: [withheld]"),
    ("exact duplicate of src_line 307856", "exact duplicate of src_line 307856"),
    ("10834-0 2.0000 g/L is outside 10 to 60 g/L", "10834-0 2.0000 g/L is outside 10 to 60 g/L"),
])
def test_redact(raw: str, safe: str) -> None:
    assert redact(raw) == safe


def test_special_category_rows_are_not_named(mini_db) -> None:
    line = mini_db.execute("SELECT min(_src_line) FROM bronze_observations").fetchone()[0]
    code = mini_db.execute("SELECT CODE FROM bronze_observations WHERE _src_line = ?", [line]).fetchone()[0]
    assert catalog._what(mini_db, "observations.csv", [line])[line] != "special category, not shown"
    original, config.SPECIAL_CATEGORY_OBS_CODES = config.SPECIAL_CATEGORY_OBS_CODES, (code,)
    try:
        assert catalog._what(mini_db, "observations.csv", [line])[line] == "special category, not shown"
    finally:
        config.SPECIAL_CATEGORY_OBS_CODES = original


def test_catalog_never_carries_a_variant_count(mini_run) -> None:
    _, db = mini_run
    c = catalog.catalog(semantic.load(pipeline.semantic_path(db)))
    assert len(c["fields"]) == len(FIELDS) and all("row_count" in f and "values" not in f for f in c["fields"])
    assert c["cohorts"][0]["exit"]["specified"] is False and "does not specify" in c["cohorts"][0]["exit"]["note"]
    assert all(set(v) == {"name", "description"} for v in c["cohorts"][0]["variants"])
    # Its row count is the sum over every variant. Minus the released baseline, it isolates the withheld ones.
    assert next(f for f in c["fields"] if f["name"] == "cohort")["row_count"] is None


def test_suggestions_are_the_onboarding_questions() -> None:
    s = catalog.suggestions()
    assert len(s) == 3 and all(x["question"] and len(x["label"]) < 60 for x in s)
