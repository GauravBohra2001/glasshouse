"""No identifier, source ID or time of day reaches gold; pseudonyms are stable per key."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import KEY_A, MINI

from glasshouse import pipeline, privacy
from glasshouse.db import connect

GOLD = ["gold_dim_patient", "gold_fact_condition", "gold_fact_medication", "gold_fact_observation"]
DENY = {"id", "patient", "src_patient_id", "ssn", "drivers", "passport", "prefix", "first", "last", "suffix", "maiden",
        "birthplace", "address", "city", "county", "zip", "lat", "lon", "healthcare_expenses", "healthcare_coverage",
        "encounter", "encounter_id", "payer", "payer_id", "birth_date", "death_date", "start_ts", "stop_ts", "obs_ts",
        "start_date", "obs_date", "value_text", "offset_days"}


@pytest.mark.parametrize("key", [b"k", b"x" * 64, b"long-key-" * 20])
def test_sql_hmac_matches_python(key: bytes) -> None:
    con = connect()
    ids = ["8b0484cd-3dbd-8b8d-1b72-a32f74a5a846", "aaaaaaaa-0000-0000-0000-000000000001", "Sáenz"]
    rows = con.execute(f"SELECT x, {privacy.pseudo_id_sql('x')}, {privacy.offset_days_sql('x')} "
                       f"FROM (SELECT unnest($ids) AS x)", {**privacy.pads(key), "ids": ids}).fetchall()
    assert len(rows) == len(ids)
    for x, pseudo, offset in rows:
        assert pseudo == privacy.pseudo_id(key, x)
        assert offset == privacy.offset_days(key, x)
        assert -365 <= offset <= 365


def test_no_identifier_or_time_column_in_gold(mini_db) -> None:
    for table in GOLD:
        cols = mini_db.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_name = ?",
                               [table]).fetchall()
        names = {c.lower() for c, _ in cols}
        assert not names & DENY, (table, names & DENY)
        assert not [c for c, t in cols if t.startswith("TIMESTAMP") or t == "TIME"], table


def test_no_source_id_value_in_gold(mini_db) -> None:
    source_ids = {r[0] for r in mini_db.execute(
        "SELECT Id FROM bronze_patients UNION SELECT ENCOUNTER FROM bronze_observations UNION "
        "SELECT ENCOUNTER FROM bronze_medications UNION SELECT PAYER FROM bronze_medications").fetchall()} - {None}
    for table in GOLD:
        cols = [c for c, t in mini_db.execute("SELECT column_name, data_type FROM information_schema.columns "
                                              "WHERE table_name = ?", [table]).fetchall() if t == "VARCHAR"]
        for c in cols:
            values = {r[0] for r in mini_db.execute(f'SELECT DISTINCT "{c}" FROM {table}').fetchall()}
            assert not values & source_ids, (table, c)


def test_pseudonyms_stable_per_key_and_differ_across_keys(mini_db, tmp_path: Path) -> None:
    first = {r[0] for r in mini_db.execute("SELECT pseudo_id FROM gold_dim_patient").fetchall()}
    pipeline.run(MINI, tmp_path / "a.duckdb", key=KEY_A)
    pipeline.run(MINI, tmp_path / "b.duckdb", key=b"another-key")
    again = {r[0] for r in connect(tmp_path / "a.duckdb").execute("SELECT pseudo_id FROM gold_dim_patient").fetchall()}
    other = {r[0] for r in connect(tmp_path / "b.duckdb").execute("SELECT pseudo_id FROM gold_dim_patient").fetchall()}
    assert again == first
    assert not other & first
