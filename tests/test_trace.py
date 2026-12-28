"""The trace: complete, replayable, reachable by run_id over the API, and free of protected numbers."""

from __future__ import annotations

import json
import re

import pytest
import synthetic
from fastapi.testclient import TestClient

from glasshouse import agent, query, trace
from glasshouse.api import app
from glasshouse.guard import Guard
from glasshouse.query import QuerySpec


@pytest.fixture()
def env(tmp_path):
    con, sem = synthetic.build(tmp_path)
    yield con, sem, tmp_path
    con.close()


def test_one_run_is_complete(env) -> None:
    con, sem, _ = env
    a = agent.answer(con, sem, "how many patients have type 2 diabetes", Guard(con, "s"))
    rows = trace.fetch(con, a.run_id)
    assert [r["kind"] for r in rows] == ["query", "terminal"]
    q, t = rows
    assert q["tool"] == "run_query" and q["spec_json"] and q["sql"] and q["rows_returned"] == 1
    assert (q["suppression"], q["guard"], q["released_value"]) == ("passed", "allowed", 40)
    assert (t["terminal_action"], t["released_value"]) == ("answer", 40)
    assert all(r["agent_version"].startswith("agent v") for r in rows)


def test_trace_replays_to_the_same_sql_and_counts(env) -> None:
    con, sem, _ = env
    a = agent.answer(con, sem, "how many women have type 2 diabetes", Guard(con, "s"))
    for row in trace.fetch(con, a.run_id):
        if row["kind"] != "query":
            continue
        spec = query.validate(QuerySpec.model_validate_json(row["spec_json"]), sem)
        sql, params = query.compile_sql(spec)
        assert sql == row["sql"]
        keys = con.execute(sql, params).fetchone()[0]
        assert len(keys) == row["released_value"]


def test_no_protected_number_in_any_trace_row(env) -> None:
    con, sem, _ = env
    g = Guard(con, "attack")
    runs = [agent.answer(con, sem, q, g).run_id for q in (
        "how many patients have type 2 diabetes",                              # 40, released
        "how many patients have type 2 diabetes and are not aged 18-29",       # 37: differs by 3, refused
        "how many deceased patients have type 2 diabetes",                     # 5: suppressed
        ("how many patients aged 18+ when they started metformin, with type 2 diabetes, had at least one HbA1c "
         "above 5.7% taken after their first metformin date?"),                 # gte 22: differs by 2, withheld
    )]
    rows = [r for run in runs for r in trace.fetch(con, run)]
    assert {r["released_value"] for r in rows} - {None} <= {40, 20, 35}
    protected = re.compile(r"(?<![\w.:-])(37|22|5|3|2)(?![\w.:-])")
    for r in rows:
        for col in ("question", "detail", "released_cells", "guard_prior_question", "terminal_action"):
            text = re.sub(r"\[r-\w+ step \d+\]", "", r[col] or "")  # run references
            for literal in ("type 2", "18+", "5.7%", "18-29"):  # numbers the user wrote in the question
                text = text.replace(literal, "")
            assert not protected.search(text), (col, r[col])
        if r["released_cells"]:
            assert all(c["value"] is not None for c in json.loads(r["released_cells"]))


def test_api_returns_run_id_and_serves_the_trace(env, monkeypatch) -> None:
    _, _, tmp = env
    monkeypatch.setenv("GLASSHOUSE_DB", str(tmp / "synthetic.duckdb"))
    client = TestClient(app)
    body = client.post("/ask", json={"question": "how many patients have type 2 diabetes"}).json()
    assert body["run_id"].startswith("r-") and body["result"]["value"] == 40
    steps = client.get(f"/trace/{body['run_id']}").json()
    assert [s["kind"] for s in steps] == ["query", "terminal"]
    assert client.get("/trace/r-missing").status_code == 404
