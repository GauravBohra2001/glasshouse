"""semantic.yaml is emitted from the declarations and is a strict whitelist."""

from __future__ import annotations

from glasshouse import pipeline, semantic

WHITELIST = {"gender", "race", "ethnicity", "marital_status", "age_band", "deceased", "condition_code",
             "medication_code", "observation_code", "observation_value", "observation_year", "cohort"}


def test_whitelist_exactly(mini_run) -> None:
    doc = semantic.load(pipeline.semantic_path(mini_run[1]))
    assert {f["name"] for f in doc["fields"]} == WHITELIST
    assert [m["name"] for m in doc["metrics"]] == ["patient_count"]


def test_every_entry_carries_its_metadata_and_a_live_count(mini_run) -> None:
    doc = semantic.load(pipeline.semantic_path(mini_run[1]))
    for f in doc["fields"]:
        for key in ("name", "description", "derived_from", "rules", "row_count"):
            assert key in f, (f["name"], key)
        assert isinstance(f["row_count"], int) and f["row_count"] > 0, f["name"]
        assert f["description"] == semantic.FIELDS[f["name"]].description  # emitted, not hand-written


def test_no_geography_free_text_or_special_category(mini_run) -> None:
    text = pipeline.semantic_path(mini_run[1]).read_text().lower()
    for word in ("zip", "county", "city", "address", "lat", "lon", "birthplace", "hiv", "sexual", "homeless",
                 "abuse", "cause of death", "value_text", "ssn"):
        assert f"name: {word}" not in text and f"- {word}\n" not in text, word


def test_synonyms_only_for_domain_terms(mini_run) -> None:
    doc = semantic.load(pipeline.semantic_path(mini_run[1]))
    with_synonyms = {f["name"] for f in doc["fields"] if f.get("synonyms")}
    assert with_synonyms == {"condition_code", "medication_code", "observation_code"}  # SNOMED, RxNorm, LOINC
    value_synonyms = {s for f in semantic.FIELDS.values() for s in f.value_synonyms}
    assert value_synonyms == {"44054006", "860975", "4548-4"}  # type 2 diabetes, metformin, HbA1c
