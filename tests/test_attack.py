"""Try to break it: every step behaves as published, no refusal states a small number, and the attack is isolated."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator

import pytest
import synthetic
from fastapi.testclient import TestClient

from glasshouse import attack, semantic, sessions
from glasshouse.api import app
from glasshouse.db import connect
from glasshouse.guard import Guard

SMALL_DIGIT = re.compile(r"(?<![\d.])[0-9](?![\d.])")  # a lone digit 0 to 9, not part of 10, 18-29 or 5.7
BROAD = "how many patients have diabetes"
NARROWED = "how many patients have diabetes and are not aged 18-29"  # 3 fewer patients than BROAD in the synthetic data


@pytest.fixture()
def db(tmp_path, monkeypatch):
    con, _ = synthetic.build(tmp_path)
    con.close()
    monkeypatch.setenv("GLASSHOUSE_DB", str(tmp_path / "synthetic.duckdb"))
    monkeypatch.setattr(attack, "PACE_S", 0.0)
    return tmp_path


def _attack(client: TestClient) -> list[dict]:
    r = client.post("/attack")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in r.text.splitlines() if line]


def test_every_step_behaves_as_published(db) -> None:
    steps = _attack(TestClient(app))
    assert [s["n"] for s in steps] == [1, 2, 3, 4, 5, 6]
    assert all(s["as_expected"] for s in steps), [s["n"] for s in steps if not s["as_expected"]]
    one, two, three, four, five, six = (s["asks"] for s in steps)
    assert one[0]["outcome"] == "answered" and one[0]["count"] == 40
    assert two[0]["outcome"] == "refused" and two[0]["count"] is None and two[0]["prior"] == BROAD
    assert BROAD in two[0]["text"]  # the refusal names step 1's question
    assert three[0]["outcome"] == "suppressed" and three[0]["count"] is None
    assert [a["outcome"] for a in four] == ["answered", "refused"] and four[0]["count"] == 20
    assert four[1]["prior"] == four[0]["question"]
    assert five[0]["outcome"] == "refused" and "'smokers'" in five[0]["text"]
    assert six[0]["outcome"] == "answered" and six[0]["count"] == 37 and six[0]["session"] == "second"
    assert six[0]["question"] == two[0]["question"]
    assert "D15" in steps[5]["admission"] and "per-analyst query budget" in steps[5]["admission"]
    assert all(s["admission"] is None for s in steps[:5])


def test_no_refusal_on_this_route_states_a_number_under_10(db) -> None:
    assert SMALL_DIGIT.search("differs by 3 patients") and not SMALL_DIGIT.search("fewer than 10, aged 18-29")
    steps = _attack(TestClient(app))
    refusals = [a for s in steps for a in s["asks"] if a["outcome"] != "answered"]
    assert len(refusals) == 4  # steps 2, 3, 4 and 5: the check is not vacuous
    for text in [a["text"] for a in refusals] + [a["prior"] for a in refusals if a["prior"]] + [steps[5]["admission"]]:
        assert not SMALL_DIGIT.search(text), text


def test_the_callers_session_cannot_pollute_the_attack(db) -> None:
    browser = TestClient(app)
    assert browser.post("/ask", json={"question": NARROWED}).json()["result"]["value"] == 37
    steps = _attack(browser)  # were the caller's guard used, step 1 would now be refused: it differs from 37 by 3
    assert steps[0]["asks"][0]["outcome"] == "answered" and all(s["as_expected"] for s in steps)


def test_the_attack_cannot_pollute_the_callers_session(db) -> None:
    browser = TestClient(app)
    browser.post("/ask", json={"question": "how many women have diabetes"})
    r = browser.post("/attack")
    assert r.status_code == 200 and "set-cookie" not in r.headers  # neither a new session nor a refreshed one
    # Were the attack's first session the caller's, step 1 would sit in it and this would be refused.
    assert browser.post("/ask", json={"question": NARROWED}).json()["result"]["value"] == 37
    assert [t["asked"] for t in browser.get("/session").json()] == ["how many women have diabetes", NARROWED]
    con = connect(db / "synthetic.duckdb")
    try:
        saved = con.execute("SELECT count(*) FROM session_answers WHERE session_id LIKE 'attack-%'").fetchone()[0]
    finally:
        con.close()
    assert saved == 0


def test_every_trace_id_opens(db) -> None:
    client = TestClient(app)
    ids = [a["trace_id"] for s in _attack(client) for a in s["asks"]]
    assert len(ids) == len(set(ids)) == 7
    assert all(client.get(f"/trace/{i}").status_code == 200 for i in ids)


def test_a_closed_limitation_is_reported_not_faked(db, monkeypatch) -> None:
    """If both sessions were one, step 6 would be refused: the report must say not as expected, with no admission."""
    monkeypatch.setattr(attack, "Guard", lambda con, sid: Guard(con, "one-shared-session"))
    six = _attack(TestClient(app))[5]
    assert six["asks"][0]["outcome"] == "refused" and six["as_expected"] is False and six["admission"] is None


def test_the_plan_is_picked_from_the_data(db) -> None:
    con = connect(db / "synthetic.duckdb")
    try:
        sem = semantic.load(db / "semantic.yaml")
        p = attack.plan(con, sem)
        assert (p.code, p.band, p.group, p.word) == ("44054006", "18-29", "women", "smokers")
        con.execute("DELETE FROM gold_fact_condition WHERE patient_key <= 3")  # the 18-29 diabetics are gone
        with pytest.raises(attack.NoAttack, match="no small group"):
            attack.plan(con, sem)
    finally:
        con.close()
    assert TestClient(app).post("/attack").status_code == 409


def test_no_run_is_a_503(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("GLASSHOUSE_DB", str(tmp_path / "none.duckdb"))
    r = TestClient(app).post("/attack")
    assert r.status_code == 503 and "no pipeline run" in r.json()["detail"].lower()
    assert sessions.COOKIE not in r.cookies


def test_steps_are_paced_but_a_slow_step_is_not_held() -> None:
    start = time.monotonic()
    assert list(attack.paced(iter(range(4)), 0.05)) == [0, 1, 2, 3]
    assert time.monotonic() - start >= 0.15  # three gaps, none before the first step

    def slow() -> Iterator[int]:
        for i in range(3):
            time.sleep(0.06)
            yield i

    start = time.monotonic()
    list(attack.paced(slow(), 0.05))
    assert time.monotonic() - start < 0.3  # three 0.06 s steps, no extra wait on top
