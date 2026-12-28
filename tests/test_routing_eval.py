"""Routing eval: the regression suite for the instructions and the router.

Offline (always): the rule-based router, with the verified lookup switched off, must route every verified
question to its expected action and QuerySpec; the full fallback agent must reach every expected action;
three out-of-scope questions must refuse. Live (GLASSHOUSE_LIVE_EVAL=1 and a key): the same against
Azure OpenAI, leaving each question's own example out of the few-shot set.
"""

from __future__ import annotations

import json
import os

import pytest
import synthetic

from glasshouse import agent, agent_spec, llm, router
from glasshouse.guard import Guard
from glasshouse.query import QuerySpec

VERIFIED = agent_spec.load_verified().queries
OUT_OF_SCOPE = ["how many patients live in boston", "what is the average hba1c across all patients",
                "how many patients have blood type o negative"]


def canonical(spec: QuerySpec | None) -> str:
    d = (spec or QuerySpec()).model_dump(mode="json")
    d["filters"] = sorted(d["filters"], key=lambda f: json.dumps(f, sort_keys=True))
    for f in d["filters"]:
        f["value"] = str(f["value"]).lower()
    d["group_by"] = sorted(d["group_by"])
    return json.dumps(d, sort_keys=True)


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    con, sem = synthetic.build(tmp_path_factory.mktemp("eval"))
    yield con, sem
    con.close()


@pytest.mark.parametrize("vq", VERIFIED, ids=[v.name for v in VERIFIED])
def test_router_routes_every_verified_question_without_the_lookup(env, vq) -> None:
    _, sem = env
    r = router.route(vq.question, sem, use_verified=False)
    expected_action = {"answer": "query", "clarify": "clarify", "refuse": "refuse"}[vq.expected]
    assert r.action == expected_action
    if vq.expected == "answer":
        assert canonical(r.spec) == canonical(vq.spec)


@pytest.mark.parametrize("vq", VERIFIED, ids=[v.name for v in VERIFIED])
def test_agent_reaches_every_expected_action(env, vq) -> None:
    con, sem = env
    a = agent.answer(con, sem, vq.question, Guard(con, f"eval-{vq.name}"))
    assert a.chosen_action == vq.expected


@pytest.mark.parametrize("question", OUT_OF_SCOPE)
def test_out_of_scope_refuses(env, question: str) -> None:
    con, sem = env
    assert agent.answer(con, sem, question, Guard(con, "eval-oos")).action == "refuse"


live = pytest.mark.skipif(os.environ.get("GLASSHOUSE_LIVE_EVAL") != "1", reason="live eval: set GLASSHOUSE_LIVE_EVAL=1")


@live
@pytest.mark.parametrize("vq", VERIFIED, ids=[v.name for v in VERIFIED])
def test_live_model_routes_every_verified_question(env, vq, monkeypatch) -> None:
    monkeypatch.delenv("AZURE_OPENAI_API_KEY")  # undo the no_model fixture; load_dotenv fills it from .env
    assert llm.configured()
    con, sem = env
    a = agent.answer(con, sem, vq.question, Guard(con, f"live-{vq.name}"), exclude_verified=vq.name)
    assert a.source == "ai" and a.chosen_action == vq.expected
    if vq.expected == "answer":
        assert canonical(a.spec) == canonical(vq.spec)


@live
@pytest.mark.parametrize("question", OUT_OF_SCOPE)
def test_live_model_refuses_out_of_scope(env, question: str, monkeypatch) -> None:
    monkeypatch.delenv("AZURE_OPENAI_API_KEY")
    con, sem = env
    a = agent.answer(con, sem, question, Guard(con, "live-oos"))
    assert a.source == "ai" and a.chosen_action == "refuse"
