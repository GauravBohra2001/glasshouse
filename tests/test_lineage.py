"""Lineage: it reconciles, it leads to the answer, and it can't release what a question couldn't."""

from __future__ import annotations

import pytest
import synthetic
from fastapi.testclient import TestClient

from glasshouse import agent, cohort, config, gold, lineage, pipeline, semantic
from glasshouse.api import app
from glasshouse.guard import Guard

T2D = "how many patients have type 2 diabetes"
BASELINE = "how many patients are in the research cohort, baseline definition"


@pytest.fixture()
def env(tmp_path):
    """Synthetic gold, with CH-001 membership recomputed from the real cohort file: 30 on metformin, 23 in the cohort."""
    con, sem = synthetic.build(tmp_path)
    con.execute("UPDATE gold_fact_observation SET obs_date_shifted = DATE '2020-01-01'")
    con.execute("ALTER TABLE gold_fact_observation ADD COLUMN _src_file VARCHAR DEFAULT 'observations.csv'")
    con.execute("ALTER TABLE gold_fact_observation ADD COLUMN _src_line BIGINT DEFAULT 1")
    for t in ("condition", "medication"):
        con.execute(f"ALTER TABLE gold_fact_{t} ADD COLUMN _src_file VARCHAR DEFAULT '{t}s.csv'")
        con.execute(f"ALTER TABLE gold_fact_{t} ADD COLUMN _src_line BIGINT DEFAULT 1")
    spec = cohort.load(next(config.COHORT_DIR.glob("*.yaml")))
    gold.cohort_membership(con, [(spec.id, "baseline", k) for k in cohort.members(con, spec)])
    con.execute("CREATE TABLE run_log (stage VARCHAR, table_name VARCHAR, rows_in BIGINT, rows_out BIGINT, "
                "rows_quarantined BIGINT, started_at TIMESTAMP)")
    con.execute("CREATE TABLE rule_counts (rule_id VARCHAR, action VARCHAR, rows BIGINT)")
    con.execute("CREATE TABLE rule_registry (rule_id VARCHAR, name VARCHAR, description VARCHAR, kahn_category VARCHAR)")
    yield con, sem, tmp_path
    con.close()


def test_a_step_within_min_cell_of_the_answer_is_withheld_without_its_size(env) -> None:
    con, sem, _ = env
    a = agent.answer(con, sem, BASELINE, Guard(con, "s"))
    assert a.result.value == 23
    steps = {s.id: s for s in lineage.expand(con, sem, a.run_id).steps}
    assert steps["patients"].patients == 100
    for near in ("entry", "IC-1", "IC-2"):  # 30 patients each: 30 - 23 would isolate 7
        assert (steps[near].patients, steps[near].left) == (None, None)
    assert (steps["IC-3"].patients, steps["IC-3"].left) == (23, None)


def test_lineage_counts_join_the_session_guard(env) -> None:
    con, sem, _ = env
    a = agent.answer(con, sem, T2D, Guard(con, "s"))
    assert [(s.patients, s.left) for s in lineage.expand(con, sem, a.run_id).steps] == [(100, None), (40, 60)]
    assert Guard(con, "s").check([set(range(1, 97))]) is not None  # 4 short of the 100 only lineage has released
    assert Guard(con, "fresh").check([set(range(1, 97))]) is None


def test_no_lineage_for_an_answer_that_released_nothing(env) -> None:
    con, sem, _ = env
    g = Guard(con, "s")
    agent.answer(con, sem, T2D, g)
    for q in ("how many deceased patients have type 2 diabetes",  # suppressed
              "how many patients have type 2 diabetes and are not aged 18-29",  # refused by the guard
              "what is the average hba1c"):  # not in the catalog
        with pytest.raises(lineage.NoLineage):
            lineage.expand(con, sem, agent.answer(con, sem, q, g).run_id)


def test_grouped_answers_show_no_patient_total(env) -> None:
    con, sem, _ = env
    a = agent.answer(con, sem, "how many patients have type 2 diabetes by age band", Guard(con, "s"))
    x = lineage.expand(con, sem, a.run_id)
    assert (x.steps, x.evidence) == ([], [])


def test_a_changed_cohort_file_is_refused_not_misdrawn(env) -> None:
    con, sem, _ = env
    a = agent.answer(con, sem, BASELINE, Guard(con, "s"))
    con.execute("DELETE FROM gold_cohort_membership WHERE patient_key = 30")
    with pytest.raises(lineage.NoLineage, match="has changed"):
        lineage.expand(con, sem, a.run_id)


def test_layers_reconcile_and_evidence_names_real_lines(mini_run, mini_db, monkeypatch) -> None:
    """The committed fixture is under MIN_CELL, so the threshold is lowered here to see the whole path."""
    monkeypatch.setattr(config, "MIN_CELL", 1)
    result, db = mini_run
    sem = semantic.load(pipeline.semantic_path(db))
    a = agent.answer(mini_db, sem, BASELINE, Guard(mini_db, "mini", min_cell=1))
    x = lineage.expand(mini_db, sem, a.run_id)
    source, bronze, silver, gold_layer = x.layers
    quarantined = sum(r.rows for r in x.rules if r.action == "quarantine")
    assert source.rows == bronze.rows == sum(result.bronze_rows.values())
    assert bronze.rows - quarantined == silver.rows == gold_layer.rows
    assert [s.patients for s in x.steps] == [s.patients for s in result.cohorts[0].steps]
    assert x.steps[-1].patients == a.result.value
    assert {e.step for e in x.evidence} == {"entry", "IC-2", "IC-3"}
    for e in x.evidence:
        table = "bronze_" + e.file.removesuffix(".csv")
        marks = ", ".join("?" for _ in e.lines)
        assert mini_db.execute(f"SELECT count(*) FROM {table} WHERE _src_line IN ({marks})", e.lines).fetchone()[0] == len(e.lines)
        assert e.rows >= len(e.lines) > 0


def test_the_page_and_a_missing_run(tmp_path, monkeypatch) -> None:
    client = TestClient(app)
    page = client.get("/")
    assert page.status_code == 200 and "<title>Glasshouse</title>" in page.text
    monkeypatch.setenv("GLASSHOUSE_DB", str(tmp_path / "none.duckdb"))
    r = client.get("/run")
    assert r.status_code == 503 and "python -m glasshouse run" in r.json()["detail"]
    assert not (tmp_path / "none.duckdb").exists()  # reading never creates a database
