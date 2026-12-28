"""Properties: the answer does not depend on the de-identification key, and age is completed years."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from conftest import MINI
from hypothesis import example, given, settings
from hypothesis import strategies as st

from glasshouse import pipeline
from glasshouse.db import connect
from glasshouse.silver import completed_years


@settings(max_examples=8, deadline=None)
@given(key=st.binary(min_size=1, max_size=100))
def test_cohort_invariant_under_any_key(mini_run, key: bytes) -> None:
    """Requirement 6: date shifting must not change the answer. Holds for every key, Feb 29 included,
    because age is computed in silver from true dates and every comparison is between dates of one patient."""
    expected = mini_run[0].cohorts[0]
    with TemporaryDirectory() as tmp:
        got = pipeline.run(MINI, Path(tmp) / "p.duckdb", key=key).cohorts[0]
    assert [s.patients for s in got.steps] == [s.patients for s in expected.steps]
    assert got.variants == expected.variants


_con = connect()


@settings(max_examples=300, deadline=None)
@example(birth=date(2000, 12, 31), at=date(2018, 1, 1))   # date_diff('year') says 18, the truth is 17
@example(birth=date(2000, 2, 29), at=date(2018, 2, 28))
@given(birth=st.dates(date(1900, 1, 1), date(2100, 12, 31)), at=st.dates(date(1900, 1, 1), date(2100, 12, 31)))
def test_completed_years_matches_interval_rule(birth: date, at: date) -> None:
    """age >= n exactly when birth + INTERVAL n YEAR <= at, checked at the year boundary where
    date_diff('year') goes wrong."""
    for n in {max(at.year - birth.year - 1, 0), max(at.year - birth.year, 0)}:
        age, rule = _con.execute(
            f"SELECT {completed_years('$b', '$a')}, $b + to_years(CAST($n AS INTEGER)) <= $a",
            {"b": birth, "a": at, "n": n}).fetchone()
        assert (age >= n) == rule, (birth, at, n, age)
