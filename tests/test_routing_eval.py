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
T2DM = {"field": "condition_code", "operator": "eq", "value": "44054006"}
AGE_40S = {"field": "age_band", "operator": "eq", "value": "40-49"}
CH001_VARIANTS = {"baseline", "hba1c_gte_5_7", "same_calendar_day_counts"}
# Loose wording: paraphrases no verified query covers. (id, question, expected chosen action, expected filters)
# "cohort" means the agent must reach CH-001 itself (clarify on its variants), never rebuild it from filters.
LOOSE = [
    ("in_their_40s", "how many patients with diabetes in their 40s", "answer", [T2DM, AGE_40S]),
    ("aged_40_to_49", "how many patients aged 40 to 49 have type 2 diabetes", "answer", [T2DM, AGE_40S]),
    ("high_blood_pressure", "how many patients have diabetes and high blood pressure", "refuse", None),
    ("smokers", "how many smokers have type 2 diabetes", "refuse", None),
    ("diabetic", "how many diabetic patients are there", "answer", [T2DM]),
    ("alcohol", "how many patients with type 2 diabetes drink alcohol", "refuse", None),
    ("emergency_room", "how many patients with type 2 diabetes were seen in the emergency room", "refuse", None),
    ("over_65", "how many patients over 65 have type 2 diabetes", "refuse", None),
    ("without_diabetes", "how many patients without type 2 diabetes", "refuse", None),
    ("diabetes_and_hypertension", "how many patients have type 2 diabetes and hypertension", "refuse", None),
    ("rq_adults_began", ("Among adults who began metformin and have type 2 diabetes, how many had an A1c over 5.7% "
                         "on a later day than their first metformin prescription?"), "cohort", None),
    ("rq_diabetics_glycated", ("How many type 2 diabetics, 18 or older at their first metformin, later had a "
                               "glycated hemoglobin result above 5.7 percent?"), "cohort", None),
    ("rq_started_as_adults", ("Of patients with type 2 diabetes who started metformin as adults, how many had an "
                              "HbA1c above 5.7 recorded after the day they started?"), "cohort", None),
]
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


def _loose_ok(a: agent.AgentAnswer, expected: str, filters: list | None) -> bool:
    if expected == "cohort":
        return a.chosen_action == "clarify" and {v.name for v in a.variants} == CH001_VARIANTS
    if a.chosen_action != expected:
        return False
    return filters is None or canonical(a.spec) == canonical(QuerySpec.model_validate({"filters": filters}))


@pytest.mark.parametrize(("name", "question", "expected", "filters"), LOOSE, ids=[c[0] for c in LOOSE])
def test_loose_wording_no_key(env, name, question, expected, filters) -> None:
    con, sem = env
    a = agent.answer(con, sem, question, Guard(con, f"loose-{name}"))
    assert _loose_ok(a, expected, filters), (a.chosen_action, a.spec, a.text[:160])


@live
@pytest.mark.parametrize(("name", "question", "expected", "filters"), LOOSE, ids=[c[0] for c in LOOSE])
def test_live_loose_wording(env, name, question, expected, filters, monkeypatch) -> None:
    monkeypatch.delenv("AZURE_OPENAI_API_KEY")
    con, sem = env
    a = agent.answer(con, sem, question, Guard(con, f"live-loose-{name}"))
    assert a.source == "ai" and _loose_ok(a, expected, filters), (a.chosen_action, a.spec, a.text[:160])
