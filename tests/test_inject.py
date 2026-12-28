"""P3-7 bad inputs: the original is never written, each injection lands on its rule, the chain is published."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import synthetic
from conftest import MINI

from glasshouse import config, inject, inject_report


def _hashes(folder: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.glob("*.csv"))}


@pytest.fixture(scope="module")
def injected(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("inject")
    before = _hashes(MINI)
    result = inject.run(MINI, tmp / "bad", tmp / "db" / "glasshouse.duckdb")
    return result, before, tmp


def test_original_folder_is_never_written(injected) -> None:
    _, before, _ = injected
    assert _hashes(MINI) == before


def test_copy_holds_every_original_row_plus_the_injections(injected) -> None:
    _, _, tmp = injected
    for name in ("patients", "conditions", "medications", "observations"):
        original = (MINI / f"{name}.csv").read_text().splitlines()
        copy = (tmp / "bad" / f"{name}.csv").read_text().splitlines()
        assert copy[:len(original)] == original
    assert len((tmp / "bad" / "observations.csv").read_text().splitlines()) == len(
        (MINI / "observations.csv").read_text().splitlines()) + 3


def test_each_injected_row_lands_on_its_rule(injected) -> None:
    result, _, _ = injected
    got = {i.expected: (i.rule, i.action, i.through) for i in result["plan"]}
    assert got == {"SR-006 repair": ("SR-006", "repaired to 5.7 %, kept", False),
                   "SR-007 quarantine": ("SR-007", "quarantined", False),
                   "SR-002 quarantine": ("SR-002", "quarantined", False),
                   "SR-003 quarantine": ("SR-003", "quarantined", False)}


def test_rounding_keeps_the_baseline_and_moves_only_the_inclusive_variant(injected) -> None:
    result, _, _ = injected
    b, a = result["before"].cohorts[0].variants, result["after"].cohorts[0].variants
    assert a["baseline"] == b["baseline"]
    assert a["hba1c_gte_5_7"] == b["hba1c_gte_5_7"] + 1
    report = inject_report.render(result, [])
    assert "The rounding decides whether the HbA1c row qualifies." in report
    assert f"the baseline would be {a['baseline'] + 1}" in report


def test_chain_is_refused_suppressed_and_the_new_session_hole_is_published(injected, tmp_path) -> None:
    con, _ = synthetic.build(tmp_path)
    con.close()
    chain = inject_report.query_chain(tmp_path / "synthetic.duckdb", "44054006")
    assert [(c.action, c.through) for c in chain] == [("refused", False), ("suppressed", False), ("released", True)]
    report = inject_report.render(injected[0], chain)
    assert "**Got through, published as found:**" in report and "- 5c. New session" in report
    tail = report.split("**Got through")[1]
    assert not any(n in tail for n in (" 3 ", " 37 ", " 40 "))  # the group (3), the narrower count, the total


@pytest.mark.parametrize("bad_out", ["same", "inside", "repo"])
def test_refuses_an_unsafe_out_folder(tmp_path, bad_out) -> None:
    out = {"same": MINI, "inside": MINI / "x", "repo": config.REPO_ROOT / "injected-copy"}[bad_out]
    with pytest.raises(ValueError):
        inject.run(MINI, out, tmp_path / "db" / "glasshouse.duckdb")
    assert not (config.REPO_ROOT / "injected-copy").exists()
