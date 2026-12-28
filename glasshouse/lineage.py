"""Expand one released answer: rows from source to gold, patients from gold to the answer, and the source
lines behind it.

Every patient count here is a release like any other. Each step's patient set goes through the same
MIN_CELL gate and the same differencing guard, in the same session as the question, so expanding an answer
can never reveal what asking a second question would be refused. A step that fails is withheld, with no size.
"""

from __future__ import annotations

from typing import Any

import duckdb
from pydantic import BaseModel

from glasshouse import cohort, config, query, trace
from glasshouse.guard import Guard
from glasshouse.query import QuerySpec
from glasshouse.rules import BY_ID
from glasshouse.semantic import FIELDS, GRAIN_TABLE

LINES_SHOWN = 50


class NoLineage(LookupError):
    """There is nothing to expand. The message says why."""


class FileRows(BaseModel):
    file: str
    rows: int


class Layer(BaseModel):
    id: str
    note: str
    rows: int
    files: list[FileRows]


class RuleCount(BaseModel):
    rule_id: str
    name: str
    description: str
    kahn_category: str
    action: str
    rows: int
    listable: bool = True  # False for a rule applied to every row of a kind, which has no single-row list


class Step(BaseModel):
    id: str
    label: str
    rule: str
    patients: int | None  # None: withheld
    left: int | None  # how many patients the step removed, only when both neighbours are released


class Evidence(BaseModel):
    step: str
    file: str
    rows: int
    lines: list[int]  # the first LINES_SHOWN source lines


class Lineage(BaseModel):
    run_id: str
    batch_id: str
    question: str
    layers: list[Layer]
    rules: list[RuleCount]  # every rule that touched at least one row
    steps: list[Step]  # empty for a grouped answer: no total sits next to a suppressed group
    evidence: list[Evidence]
    min_cell: int


_NOTES = {
    "source": "The files as they arrived.",
    "bronze": "Every row lands as text, with its file and line number. Bronze rejects nothing.",
    "silver": "Rows are typed, checked and deduplicated. A row that fails a rule goes to quarantine, never to nowhere.",
    "gold": "IDs become pseudonyms and dates shift per patient. No row is dropped here.",
}


def rule_counts(con: duckdb.DuckDBPyConnection) -> list[RuleCount]:
    rows = con.execute("""SELECT c.rule_id, r.name, r.description, r.kahn_category, c.action, c.rows
                          FROM rule_counts c JOIN rule_registry r USING (rule_id) ORDER BY c.rule_id, c.action""").fetchall()
    return [RuleCount(**dict(zip(list(RuleCount.model_fields)[:6], r, strict=True)),
                      listable=bool(BY_ID[r[0]].checks or BY_ID[r[0]].rows_sql)) for r in rows]


def layers(con: duckdb.DuckDBPyConnection) -> list[Layer]:
    """Rows at the source and out of each layer, from run_log."""
    log = con.execute("SELECT stage, table_name, rows_in, rows_out FROM run_log ORDER BY started_at, table_name").fetchall()
    out = []
    for layer, note in _NOTES.items():
        stage, column = ("bronze", 2) if layer == "source" else (layer, 3)
        files = [FileRows(file=r[1].removeprefix("bronze_") + ".csv" if layer == "source" else r[1], rows=r[column])
                 for r in log if r[0] == stage]
        out.append(Layer(id=layer, note=note, rows=sum(f.rows for f in files), files=files))
    return out


def _evidence(con: duckdb.DuckDBPyConnection, step: str, sql: str, params: list[Any]) -> list[Evidence]:
    rows = con.execute(f"""SELECT _src_file, count(*), list(_src_line ORDER BY _src_line)[1:{LINES_SHOWN}]
                           FROM ({sql}) GROUP BY 1 ORDER BY 1""", params).fetchall()
    return [Evidence(step=step, file=f, rows=n, lines=lines) for f, n, lines in rows]


def _filter_evidence(con: duckdb.DuckDBPyConnection, spec: QuerySpec, keys: set[int]) -> list[Evidence]:
    """The fact rows that matched the filters, for the patients in the answer. Patient fields have no source line in gold."""
    out = []
    for grain in ("condition", "medication", "observation"):
        filters = [f for f in spec.filters if FIELDS[f.field].grain == grain]
        if filters:
            sql, params = query.fact_rows_sql(filters, GRAIN_TABLE[grain], sorted(keys))
            out += _evidence(con, "match", sql, params)
    return out


def _cohort_spec(cohort_id: str, variant: str) -> cohort.CohortSpec:
    for path in sorted(config.COHORT_DIR.glob("*.yaml")):
        spec = cohort.load(path)
        if spec.id == cohort_id:
            return cohort.apply_variant(spec, next(v for v in spec.sensitivity if v.name == variant))
    raise NoLineage(f"No file in {config.COHORT_DIR.name}/ defines {cohort_id}, so its steps can't be shown. Rerun the pipeline.")


def _cohort_steps(con: duckdb.DuckDBPyConnection, spec: cohort.CohortSpec, variant: str
                  ) -> tuple[list[tuple[str, str, str, set[int]]], list[Evidence]]:
    sets = cohort.step_members(con, spec)
    stored = {r[0] for r in con.execute("SELECT patient_key FROM gold_cohort_membership WHERE cohort_id = ? AND variant = ?",
                                        [spec.id, variant]).fetchall()}
    if sets[-1] != stored:
        raise NoLineage(f"{spec.id} has changed since this batch ran, so its steps no longer lead to this answer. Rerun the pipeline.")
    ev = spec.entry_event
    steps = [("entry", ev.label or ev.name, cohort.match_text(ev.match), sets[0])]
    evidence = _evidence(con, "entry", *cohort.evidence_sql(con, spec, None))
    for criterion, members in zip(spec.inclusion_criteria, sets[1:], strict=True):
        steps.append((criterion.id, criterion.label or criterion.name, cohort.match_text(criterion.match), members))
        if criterion.table is not None:
            evidence += _evidence(con, criterion.id, *cohort.evidence_sql(con, spec, criterion))
    return steps, evidence


def _release(guard: Guard, question: str, steps: list[tuple[str, str, str, set[int]]]) -> list[Step]:
    """Gate every step's patient set. The answer was gated first, when it was given, so it is always allowed."""
    out: list[Step] = []
    for step_id, name, rule, members in steps:
        ok = len(members) >= config.MIN_CELL and guard.check([members]) is None
        if ok:
            guard.record(f"{question} [lineage step {step_id}]", [members])
        before = out[-1].patients if out else None
        value = len(members) if ok else None
        out.append(Step(id=step_id, label=name.replace("_", " "), rule=rule, patients=value,
                        left=before - value if before is not None and value is not None else None))
    return out


def expand(con: duckdb.DuckDBPyConnection, semantic: dict[str, Any], run_id: str) -> Lineage:
    """Lineage of the number released by one run. The trace says what ran and in which session."""
    rows = trace.fetch(con, run_id)
    if not rows:
        raise NoLineage(f"No run {run_id}. Run IDs come from POST /ask.")
    last = rows[-1]
    released = [r for r in rows if r["released_value"] is not None or r["released_cells"]]
    if last["terminal_action"] != "answer" or not released:
        raise NoLineage(f"Run {run_id} released no number, so there is nothing to expand.")
    raw = QuerySpec.model_validate_json(last["spec_json"])
    spec = query.validate(raw, semantic)
    steps: list[Step] = []
    evidence: list[Evidence] = []
    if not spec.group_by:
        sql, params = query.compile_sql(spec)
        answer = set(con.execute(sql, params).fetchone()[0] or [])
        everyone = {r[0] for r in con.execute("SELECT patient_key FROM gold_dim_patient").fetchall()}
        chain = [("patients", "every patient in the release", "one row per patient", everyone)]
        if raw.cohort is not None:
            variant = raw.cohort_variant or "baseline"
            more, evidence = _cohort_steps(con, _cohort_spec(raw.cohort, variant), variant)
            chain += more
        if chain[-1][3] != answer:
            chain.append(("match", "patients who match", query.counted(QuerySpec(filters=raw.filters), semantic), answer))
            evidence += _filter_evidence(con, spec, answer)
        steps = _release(Guard(con, last["session_id"], config.MIN_CELL), last["question"], chain)
    return Lineage(run_id=run_id, batch_id=semantic["batch_id"], question=last["question"], layers=layers(con),
                   rules=[r for r in rule_counts(con) if r.rows], steps=steps, evidence=evidence, min_cell=config.MIN_CELL)
