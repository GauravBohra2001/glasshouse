"""The guard on grouped answers: the sum of the cells shown is a released number too, in either order."""

from __future__ import annotations

import pytest
import synthetic

from glasshouse import agent, trace
from glasshouse.guard import Guard

TOTAL = "how many patients have type 2 diabetes"
BY_AGE = "how many patients have type 2 diabetes by age band"
BY_GENDER = "how many patients have type 2 diabetes by gender"


@pytest.fixture()
def env(tmp_path):
    """40 diabetics: 17 aged 50-59, 20 aged 60-69, and 3 aged 18-29, which is suppressed. By gender, 20 and 20.

    Two bands are releasable, so no single cell is within 10 of the total: only their sum, 37, is.
    """
    con, sem = synthetic.build(tmp_path)
    con.execute("UPDATE gold_dim_patient SET age_band = '60-69' WHERE patient_key BETWEEN 21 AND 40")
    yield con, sem
    con.close()


@pytest.mark.parametrize(("first", "second"), [(TOTAL, BY_AGE), (BY_AGE, TOTAL), (BY_GENDER, BY_AGE)])
def test_two_answers_whose_sums_isolate_a_hidden_group_are_refused(env, first: str, second: str) -> None:
    con, sem = env
    guard = Guard(con, "s")
    assert agent.answer(con, sem, first, guard).action == "answer"
    a = agent.answer(con, sem, second, guard)
    assert a.action == "refuse" and a.result.refused
    assert a.result.prior_question.startswith(first + " [") and first in a.text
    assert (a.result.value, a.result.cells) == (None, [])  # the whole answer, not one more hidden group
    rows = trace.fetch(con, a.run_id)
    assert all(r["released_value"] is None and r["released_cells"] is None for r in rows)


def test_a_grouped_answer_with_no_suppressed_cell_is_released_after_the_total(env) -> None:
    con, sem = env
    guard = Guard(con, "s")
    agent.answer(con, sem, TOTAL, guard)
    a = agent.answer(con, sem, BY_GENDER, guard)
    assert a.action == "answer" and [c.value for c in a.result.cells] == [20, 20]


def test_a_grouped_answer_with_no_prior_total_is_released(env) -> None:
    con, sem = env
    a = agent.answer(con, sem, BY_AGE, Guard(con, "s"))
    assert a.action == "answer"
    assert {c.group["age_band"]: c.value for c in a.result.cells} == {"18-29": None, "50-59": 17, "60-69": 20}


def keys(a: int, b: int) -> set[int]:
    return set(range(a, b + 1))


@pytest.mark.parametrize(("prior", "new", "refused"), [
    ([keys(1, 40)], [keys(1, 20), keys(21, 37)], True),                      # 40 less 37
    ([keys(1, 40)], [keys(1, 20), keys(21, 30)], False),                     # 40 less 30: ten is releasable
    ([keys(1, 40), keys(50, 90)], [keys(1, 20), keys(21, 37)], True),        # one cell of an earlier grouped answer
    ([keys(5, 44)], [keys(1, 20), keys(21, 37)], False),                     # neither holds the other
    ([keys(1, 50)], [keys(1, 30), keys(20, 45)], False),                     # overlapping cells add up past the total
])
def test_the_sum_rule(env, prior: list[set[int]], new: list[set[int]], refused: bool) -> None:
    con, _ = env
    for i, (a, b) in enumerate([(prior, new), (new, prior)]):  # the same in either order
        guard = Guard(con, f"rule-{i}")
        guard.record("earlier", a)
        assert guard.check(b) == ("earlier" if refused else None)


def test_two_sets_that_overlap_without_either_holding_the_other_are_refused(env) -> None:
    """Same size, three patients swapped: no sum gives this away, only the overlap does."""
    con, _ = env
    guard = Guard(con, "s")
    guard.record("earlier", [keys(1, 40)])
    assert guard.check([keys(4, 43)]) == "earlier"
