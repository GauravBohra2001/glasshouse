"""The query path: whitelist validation, suppression, and the differencing guard."""

from __future__ import annotations

import pytest
import synthetic

from glasshouse import query
from glasshouse.guard import Guard
from glasshouse.query import Filter, QuerySpec

T2DM = Filter(field="condition_code", operator="eq", value="44054006")


@pytest.fixture()
def env(tmp_path):
    con, sem = synthetic.build(tmp_path)
    yield con, sem, Guard(con, "test-session")
    con.close()


def test_unknown_field_is_rejected_with_the_fields_that_exist(env) -> None:
    con, sem, guard = env
    with pytest.raises(query.UnknownField) as e:
        query.run(con, sem, QuerySpec(filters=[Filter(field="zip", operator="eq", value="01000")]), guard, "q")
    assert "Unknown field zip" in str(e.value)
    assert "Fields that exist:" in str(e.value) and "condition_code" in str(e.value)


def test_special_category_code_is_refused(env) -> None:
    con, sem, guard = env
    spec = QuerySpec(filters=[Filter(field="observation_code", operator="eq", value="55277-8")])
    with pytest.raises(query.InvalidQuery, match="special-category"):
        query.run(con, sem, spec, guard, "hiv")


def test_count_at_or_above_min_cell_is_released(env) -> None:
    con, sem, guard = env
    r = query.run(con, sem, QuerySpec(filters=[T2DM]), guard, "t2dm")
    assert (r.value, r.suppressed, r.refused) == (40, False, False)


def test_suppression_fires_below_ten_and_logs_nothing(env) -> None:
    con, sem, guard = env
    r = query.run(con, sem, QuerySpec(filters=[T2DM, Filter(field="deceased", operator="eq", value=True)]), guard, "dead")
    assert r.value is None and r.suppressed and "Fewer than 10" in r.reason
    assert "5" not in r.reason  # the suppressed count itself never appears
    assert con.execute("SELECT count(*) FROM guard_log").fetchone()[0] == 0


def test_differencing_pair_is_refused_and_names_the_first_question(env) -> None:
    con, sem, guard = env
    first = query.run(con, sem, QuerySpec(filters=[T2DM]), guard, "how many patients have type 2 diabetes")
    second = query.run(con, sem, QuerySpec(filters=[T2DM, Filter(field="age_band", operator="neq", value="18-29")]),
                       guard, "type 2 diabetes, not aged 18-29")
    assert first.value == 40
    assert second.refused and second.value is None
    assert '"how many patients have type 2 diabetes"' in second.reason
    assert "37" not in second.reason and "3 patients" not in second.reason


def test_unrelated_pair_and_identical_repeat_are_allowed(env) -> None:
    con, sem, guard = env
    query.run(con, sem, QuerySpec(filters=[T2DM]), guard, "t2dm")
    women = query.run(con, sem, QuerySpec(filters=[Filter(field="gender", operator="eq", value="F")]), guard, "women")
    again = query.run(con, sem, QuerySpec(filters=[T2DM]), guard, "t2dm again")
    assert (women.value, women.refused) == (50, False)
    assert (again.value, again.refused) == (40, False)


def test_guard_is_per_session(env) -> None:
    con, sem, guard = env
    query.run(con, sem, QuerySpec(filters=[T2DM]), guard, "t2dm")
    other = Guard(con, "another-session")
    narrower = QuerySpec(filters=[T2DM, Filter(field="age_band", operator="neq", value="18-29")])
    assert query.run(con, sem, narrower, other, "narrower").value == 37


def test_observation_filters_share_one_row(env) -> None:
    con, sem, guard = env
    spec = QuerySpec(filters=[Filter(field="observation_code", operator="eq", value="4548-4"),
                              Filter(field="observation_value", operator="gt", value=8.0)])
    assert query.run(con, sem, spec, guard, "a1c > 8").value == 20  # keys 31..50 have 5.0 + key/10 > 8.0


def test_grouped_cells_are_suppressed_individually(env) -> None:
    con, sem, guard = env
    r = query.run(con, sem, QuerySpec(filters=[T2DM], group_by=["age_band"]), guard, "t2dm by age")
    cells = {c.group["age_band"]: (c.value, c.suppressed) for c in r.cells}
    assert cells == {"18-29": (None, True), "50-59": (37, False)}
    assert r.value is None  # no total next to a suppressed cell


def test_cohort_membership_filter(env) -> None:
    con, sem, guard = env
    assert query.run(con, sem, QuerySpec(cohort="CH-001"), guard, "ch-001").value == 20  # no variant here means baseline
    other = Guard(con, "fresh")
    assert query.run(con, sem, QuerySpec(cohort="CH-001", cohort_variant="same_calendar_day_counts"), other, "sd").value == 35


def test_two_codes_on_one_grain_are_refused_not_zero(env) -> None:
    """Filters on one table share a row, so two condition codes could never both match: refuse, never answer 0."""
    con, sem, guard = env
    spec = QuerySpec(filters=[T2DM, Filter(field="condition_code", operator="eq", value="59621000")])
    with pytest.raises(query.InvalidQuery, match="appears more than once"):
        query.run(con, sem, spec, guard, "diabetes and hypertension")
