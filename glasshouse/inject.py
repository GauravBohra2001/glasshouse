"""Bad inputs (P3-7): copy a data folder, append rows that imitate production failures, run the pipeline on
the copy, and report what each rule did. The original folder is only ever read.

Every injected row is appended, so its _src_line is known and its fate is checked directly in
silver_quarantine, silver_flags and silver. Every outcome is measured by the real pipeline; the tool only
chooses where to put the rows. Nothing it prints names a patient or a true date.
"""

from __future__ import annotations

import csv
import hashlib
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from glasshouse import cohort, config, pipeline
from glasshouse.db import connect

FILES = list(config.LAYOUT)


@dataclass
class Injection:
    name: str
    scenario: str
    expected: str
    file: str
    row: dict[str, str] | None = None
    src_line: int | None = None
    rule: str = ""
    action: str = ""
    through: bool | None = None  # None: not demonstrated
    note: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def _rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), list(reader)


def _guard_out(data: Path, out: Path) -> None:
    data, out = data.resolve(), out.resolve()
    if out == data or data in out.parents or out in data.parents:
        raise ValueError(f"--out {out} overlaps --data {data}. The original must never be written; pick another folder.")
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} already holds files, so nothing was written. Remove it or pick a new folder.")
    root = config.REPO_ROOT.resolve()
    if root in out.parents and not any(p in out.parents for p in (root / "data", root / "out")):
        raise ValueError(f"{out} is inside the repo where git can see it, and it would hold a copy of the data. "
                         "Use a folder under data/ or out/, or outside the repo.")


def _codes(spec: cohort.CohortSpec) -> dict[str, Any]:
    """The codes and thresholds of the cohort, read from its YAML rather than written here."""
    def match(table: str, fld: str) -> Any:
        return next(m.value for c in spec.inclusion_criteria if c.table == table for m in c.match if m.field == fld)
    return {"entry": next(m.value for m in spec.entry_event.match if m.field == "code"),
            "adult": next(m.value for c in spec.inclusion_criteria if c.table is None for m in c.match),
            "condition": match("gold_fact_condition", "code"), "lab": match("gold_fact_observation", "code"),
            "threshold": Decimal(str(match("gold_fact_observation", "value_num")))}


def _target(db: Path, k: dict[str, Any]) -> tuple[str, date] | None:
    """A patient who meets every CH-001 criterion except the HbA1c one, with no HbA1c at or above the threshold
    after entry, alive 30 days after entry. A repaired 5.7 can then only move the >= variant."""
    con = connect(db)
    try:
        row = con.execute(
            """WITH e AS (SELECT patient_sk, min(start_date) AS d FROM silver_medications WHERE code = $entry GROUP BY 1),
                    a AS (SELECT e.patient_sk, e.d FROM e JOIN silver_medications m ON m.patient_sk = e.patient_sk
                          AND m.code = $entry AND m.start_date = e.d GROUP BY ALL HAVING max(m.age_at_start) >= $adult)
               SELECT p.src_patient_id, a.d FROM a JOIN silver_patients p USING (patient_sk)
               WHERE EXISTS (SELECT 1 FROM silver_conditions c WHERE c.patient_sk = a.patient_sk AND c.code = $cond)
                 AND NOT EXISTS (SELECT 1 FROM silver_observations o WHERE o.patient_sk = a.patient_sk AND o.code = $lab
                                 AND o.value_num >= $thr AND o.obs_date > a.d)
                 AND (p.death_date IS NULL OR p.death_date > a.d + 30)
               ORDER BY p._src_line LIMIT 1""",
            {"entry": k["entry"], "adult": k["adult"], "cond": k["condition"], "lab": k["lab"], "thr": k["threshold"]},
        ).fetchone()
    finally:
        con.close()
    return (row[0], row[1]) if row else None


def _plan(data: Path, before_db: Path, spec: cohort.CohortSpec) -> list[Injection]:
    k = _codes(spec)
    _, patients = _rows(data / "patients.csv")
    known = {p["Id"] for p in patients}
    _, obs = _rows(data / "observations.csv")
    _, meds = _rows(data / "medications.csv")
    lab_rows = [o for o in obs if o["CODE"] == k["lab"]]
    entry_rows = [m for m in meds if m["CODE"] == k["entry"]]
    plan = []

    target = _target(before_db, k)
    hba1c = Injection("HbA1c 39 mmol/mol", "Analyser swapped mid-feed, so units changed", "SR-006 repair", "observations.csv")
    if target and lab_rows:
        when = (target[1] + timedelta(days=30)).isoformat() + "T12:00:00Z"
        hba1c.row = {**lab_rows[0], "PATIENT": target[0], "DATE": when, "ENCOUNTER": "", "VALUE": "39", "UNITS": "mmol/mol"}
    plan.append(hba1c)

    future = Injection("Observation dated 2199-01-01", "Typo in a date field", "SR-007 quarantine", "observations.csv")
    future.row = {**obs[0], "DATE": "2199-01-01T00:00:00Z"} if obs else None
    plan.append(future)

    orphan_id = "ffffffff-0bad-4bad-8bad-" + hashlib.sha256(b"glasshouse-orphan").hexdigest()[:12]
    orphan = Injection("Medication for an unknown PATIENT", "Late-arriving or deleted parent record", "SR-002 quarantine",
                       "medications.csv")
    orphan.row = {**entry_rows[0], "PATIENT": orphan_id} if entry_rows and orphan_id not in known else None
    plan.append(orphan)

    dup = Injection("Exact duplicate observation", "At-least-once delivery", "SR-003 quarantine", "observations.csv")
    dup.row = dict(lab_rows[0]) if lab_rows else None
    plan.append(dup)
    return plan


def _write(data: Path, out: Path, plan: list[Injection]) -> None:
    """Copy, append, then rename into place, so a crash never leaves a half-written folder at --out."""
    partial = out.with_name(out.name + ".partial")
    if partial.exists():
        shutil.rmtree(partial)  # our own leftover from a crashed run, never user data
    partial.mkdir(parents=True)
    for name in FILES:
        shutil.copyfile(data / f"{name}.csv", partial / f"{name}.csv")
    for inj in plan:
        if inj.row is None:
            continue
        path = partial / inj.file
        header, existing = _rows(path)
        with path.open("a", newline="", encoding="utf-8") as fh:
            csv.DictWriter(fh, fieldnames=header, lineterminator="\n").writerow(inj.row)
        inj.src_line = len(existing) + 1
    if out.exists():
        out.rmdir()  # empty, checked by _guard_out
    partial.rename(out)


def _outcome(db: Path, inj: Injection) -> None:
    if inj.row is None:
        inj.through, inj.note = None, "not injected: this folder has no row to build it from"
        return
    con = connect(db)
    try:
        q = con.execute("SELECT rule_id FROM silver_quarantine WHERE src_file = ? AND src_line = ?",
                        [inj.file, inj.src_line]).fetchone()
        f = con.execute("SELECT rule_id, action FROM silver_flags WHERE src_file = ? AND src_line = ? AND action = 'repair' "
                        "AND rule_id = 'SR-006'", [inj.file, inj.src_line]).fetchone()
        value = con.execute("SELECT value_num, units FROM silver_observations WHERE _src_file = ? AND _src_line = ?",
                            [inj.file, inj.src_line]).fetchone() if inj.file == "observations.csv" else None
    finally:
        con.close()
    want = inj.expected.split()[0]
    if q:
        inj.rule, inj.action = q[0], "quarantined"
        inj.through = q[0] != want
    elif f and value:
        inj.rule, inj.action = f[0], f"repaired to {value[0].normalize()} {value[1]}, kept"
        inj.through = not (want == "SR-006" and value[0] == Decimal("5.7") and value[1] == "%")
    else:
        inj.rule, inj.action, inj.through = "none", "reached silver unchanged", True


def run(data: Path, out: Path, db: Path) -> dict[str, Any]:
    """Inject, run, and measure. Returns the material for the report."""
    _guard_out(data, out)
    specs = [cohort.load(p) for p in sorted(config.COHORT_DIR.glob("*.yaml"))]
    key = config.deid_key()
    with tempfile.TemporaryDirectory() as tmp:
        before_db = Path(tmp) / "before.duckdb"
        before = pipeline.run(data, before_db, key=key)  # reads data, writes only the temp DB
        plan = _plan(data, before_db, specs[0])
    _write(data, out, plan)
    after = pipeline.run(out, db, key=key)
    for inj in plan:
        _outcome(db, inj)
    inclusive = next((v.name for v in specs[0].sensitivity if v.override and v.override.field == "value_num"
                      and v.override.operator == "gte"), None)  # the variant where the threshold includes itself
    return {"plan": plan, "before": before, "after": after, "codes": _codes(specs[0]), "inclusive_variant": inclusive}
