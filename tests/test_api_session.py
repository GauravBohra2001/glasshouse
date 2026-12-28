"""The browser's session lives on the server: a reload keeps the guard's memory and the thread (D15)."""

from __future__ import annotations

import pytest
import synthetic
from fastapi.testclient import TestClient

from glasshouse import sessions
from glasshouse.api import app

Q1 = "how many patients have type 2 diabetes"
Q2 = "how many patients have type 2 diabetes and are not aged 18-29"  # differs from Q1 by 3 in the synthetic data


@pytest.fixture()
def db(tmp_path, monkeypatch):
    con, _ = synthetic.build(tmp_path)
    con.close()
    monkeypatch.setenv("GLASSHOUSE_DB", str(tmp_path / "synthetic.duckdb"))
    return tmp_path


def test_a_reload_keeps_the_guard(db) -> None:
    browser = TestClient(app)  # keeps its cookies between requests, as a browser does across a reload
    first = browser.post("/ask", json={"question": Q1})
    assert first.json()["result"]["value"] == 40 and sessions.COOKIE in first.cookies
    assert "httponly" in first.headers["set-cookie"].lower()
    again = browser.post("/ask", json={"question": Q2})
    assert again.json()["result"]["refused"] is True


def test_a_deliberately_fresh_session_is_not_defeated(db) -> None:
    TestClient(app).post("/ask", json={"question": Q1})
    other_browser = TestClient(app)  # a cleared cookie or a second browser: the published limitation
    assert other_browser.post("/ask", json={"question": Q2}).json()["result"]["value"] == 37


def test_the_thread_survives_a_reload(db) -> None:
    browser = TestClient(app)
    browser.post("/ask", json={"question": Q1})
    browser.post("/ask", json={"question": Q2})
    thread = browser.get("/session").json()
    assert [a["question"] for a in thread] == [Q1, Q2]
    assert thread[1]["result"]["refused"] and thread[1]["result"]["value"] is None
    assert TestClient(app).get("/session").json() == []  # nothing for a browser with no session


def test_refusal_no_longer_suggests_a_new_session(db) -> None:
    browser = TestClient(app)
    browser.post("/ask", json={"question": Q1})
    reason = browser.post("/ask", json={"question": Q2}).json()["result"]["reason"]
    assert "new session" not in reason and "fewer than 10" in reason
