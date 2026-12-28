"""Conditional disclosure: what is released is decided by the computed patient sets, not by cohort ID."""

from __future__ import annotations

import re

import pytest
import synthetic

from glasshouse import agent, trace
from glasshouse.guard import Guard

WIDE = "how many patients are in the wide cohort"
NARROW = "how many patients are in the narrow cohort"


@pytest.fixture()
def env(tmp_path):
    con, sem = synthetic.build(tmp_path)
    yield con, sem
    con.close()


def test_variants_more_than_min_cell_apart_are_all_released(env) -> None:
    con, sem = env
    a = agent.answer(con, sem, WIDE, Guard(con, "s"))
    assert a.action == "clarify"
    assert {v.name: (v.value, v.status) for v in a.variants} == {
        "baseline": (20, "released"), "looser": (45, "released"), "loosest": (70, "released")}


def test_variants_within_min_cell_release_the_baseline_alone(env) -> None:
    con, sem = env
    a = agent.answer(con, sem, NARROW, Guard(con, "s"))
    assert (a.chosen_action, a.action, a.result.value) == ("clarify", "answer", 20)
    assert a.text == ("20 patients, baseline definition. Two other defensible readings exist, one varying the boundary "
                      "and one varying the day rule, both landing within 10 patients of the baseline. "
                      "Whether that difference matters for your analysis is a judgement we do not make for you.")
    assert {v.status for v in a.variants if v.name != "baseline"} == {"within_baseline"}
    assert all(v.value is None for v in a.variants if v.name != "baseline")


def test_no_delta_and_no_withheld_count_leaves(env) -> None:
    con, sem = env
    a = agent.answer(con, sem, NARROW, Guard(con, "s"))
    rows = trace.fetch(con, a.run_id)
    assert {r["released_value"] for r in rows} - {None} == {20}
    for text in [a.text, *(r["detail"] or "" for r in rows)]:
        assert not re.search(r"(?<![\w.])(3|6|23|26)(?![\w.])", text), text  # the deltas and the hidden counts


def test_baseline_blocked_by_an_earlier_answer_releases_nothing(env) -> None:
    con, sem = env
    g = Guard(con, "s")
    agent.answer(con, sem, "how many patients are in the research cohort if an hba1c of exactly 5.7 also counts", g)  # 22
    a = agent.answer(con, sem, WIDE, g)  # its baseline (20) is within 10 of the 22 just released
    assert (a.action, a.chosen_action) == ("refuse", "clarify")
    assert a.variants == [] and "fewer than 10" in a.text


def test_far_variant_still_passes_the_guard_against_earlier_answers(env) -> None:
    con, sem = env
    g = Guard(con, "s")
    agent.answer(con, sem, "how many patients have type 2 diabetes", g)  # keys 1..40 released
    a = agent.answer(con, sem, WIDE, g)  # looser (1..45) is 25 from its baseline but 5 from that answer
    got = {v.name: v.status for v in a.variants}
    assert got == {"baseline": "released", "looser": "withheld", "loosest": "released"}
    assert "looser is withheld: it differs from an earlier answer in this session by fewer than 10 patients." in a.text
