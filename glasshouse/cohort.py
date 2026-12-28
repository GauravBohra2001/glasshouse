"""Load a cohort YAML, validate it, and compile it to SQL over gold.

No SQL is read from the YAML. Field names are checked against the real gold columns and every
value is bound as a query parameter, so a cohort file can only choose among known fields and operators.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Literal

import duckdb
import yaml
from pydantic import BaseModel

Operator = Literal["eq", "neq", "gt", "gte", "lt", "lte", "icontains", "gt_day", "gte_day"]
_SQL_OP = {"eq": "=", "neq": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "gt_day": ">", "gte_day": ">="}
ENTRY_FIELDS = {"entry_date", "age_at_entry"}


class Match(BaseModel):
    field: str
    operator: Operator
    value: str | int | float


class SecondaryMatch(BaseModel):
    match: list[Match]
    note: str


class EntryEvent(BaseModel):
    name: str
    label: str | None = None  # in words, for people: "first metformin prescription"
    table: str
    match: list[Match]
    date_field: str
    aggregate: Literal["min"]
    age_field: str
    secondary_match: SecondaryMatch | None = None


class Criterion(BaseModel):
    id: str
    name: str
    label: str | None = None  # in words, for people: "age 18 or over"
    table: str | None = None  # None: the criterion tests the entry row itself
    match: list[Match]
    note: str | None = None


class Override(BaseModel):
    criterion: str
    field: str
    operator: Operator


class Variant(BaseModel):
    name: str
    description: str
    override: Override | None = None
    router_terms: list[str] = []  # fallback router: a phrase that names this variant
    varies: str | None = None  # the rule this variant changes, in plain words, for disclosure text

    def varies_text(self) -> str:
        if self.varies:
            return self.varies
        o = self.override
        return f"{o.criterion} {o.field} ({o.operator})" if o else "nothing"  # derived, never blank


class CohortSpec(BaseModel):
    id: str
    name: str
    version: int
    description: str
    entry_event: EntryEvent
    inclusion_criteria: list[Criterion]
    exit_criterion: dict[str, object]
    sensitivity: list[Variant] = []
    router_terms: list[list[str]] = []  # fallback router: every group must have one term in the question
    router_aliases: list[str] = []  # fallback router: any one of these names the cohort
    router_vocabulary: list[str] = []  # fallback router: words a question about the cohort may use freely


class StepCount(BaseModel):
    step: str
    patients: int


class CohortResult(BaseModel):
    cohort_id: str
    steps: list[StepCount]
    variants: dict[str, int]
    secondary_entry_patients: int | None
    secondary_entry_disagreements: int | None


def load(path: Path) -> CohortSpec:
    return CohortSpec.model_validate(yaml.safe_load(path.read_text()))


def _columns(con: duckdb.DuckDBPyConnection, table: str) -> set[str]:
    rows = con.execute("SELECT column_name FROM information_schema.columns WHERE table_name = ?", [table]).fetchall()
    if not rows:
        raise ValueError(f"Cohort names table {table!r}, which does not exist in gold.")
    return {r[0] for r in rows}


def _condition(m: Match, alias: str, allowed: set[str], params: list[object]) -> str:
    if m.field not in allowed:
        raise ValueError(f"Cohort field {m.field!r} does not exist. Known fields: {sorted(allowed)}.")
    col = f'{alias}."{m.field}"'
    if m.operator in ("gt_day", "gte_day"):
        if m.value != "entry_date":
            raise ValueError(f"{m.operator} compares a date with entry_date, not {m.value!r}.")
        return f"{col} {_SQL_OP[m.operator]} e.entry_date"
    if m.operator == "icontains":
        params.append(str(m.value))
        return f"{col} ILIKE '%' || ? || '%'"
    params.append(Decimal(str(m.value)) if isinstance(m.value, float) else m.value)  # exact decimal compare
    return f"{col} {_SQL_OP[m.operator]} ?"


def _entry_ctes(con: duckdb.DuckDBPyConnection, ev: EntryEvent, match: list[Match], params: list[object]) -> str:
    cols = _columns(con, ev.table)
    for f in (ev.date_field, ev.age_field):
        if f not in cols:
            raise ValueError(f"Entry field {f!r} is not a column of {ev.table}.")
    first = " AND ".join(_condition(m, "x", cols, params) for m in match)
    again = " AND ".join(_condition(m, "x", cols, params) for m in match)
    return f"""entry AS (
                 SELECT x.patient_key, min(x."{ev.date_field}") AS entry_date
                 FROM {ev.table} x WHERE {first} GROUP BY 1),
               s0 AS (
                 SELECT en.patient_key, en.entry_date, max(x."{ev.age_field}") AS age_at_entry
                 FROM entry en JOIN {ev.table} x
                   ON x.patient_key = en.patient_key AND x."{ev.date_field}" = en.entry_date AND {again}
                 GROUP BY 1, 2)"""


def _chain(con: duckdb.DuckDBPyConnection, spec: CohortSpec) -> tuple[list[str], list[object], list[str]]:
    """CTEs s0 (entry) to sN (after the last criterion), their parameters, and a name per step."""
    params: list[object] = []
    ctes = [_entry_ctes(con, spec.entry_event, spec.entry_event.match, params)]
    names = ["patients in gold", spec.entry_event.name]
    for i, c in enumerate(spec.inclusion_criteria, start=1):
        if c.table is None:
            where = " AND ".join(_condition(m, "e", ENTRY_FIELDS, params) for m in c.match)
        else:
            inner = " AND ".join(_condition(m, "x", _columns(con, c.table), params) for m in c.match)
            where = f"EXISTS (SELECT 1 FROM {c.table} x WHERE x.patient_key = e.patient_key AND {inner})"
        ctes.append(f"s{i} AS (SELECT * FROM s{i - 1} e WHERE {where})")
        names.append(f"{c.id} {c.name}")
    return ctes, params, names


def compile_steps(con: duckdb.DuckDBPyConnection, spec: CohortSpec) -> tuple[str, list[object], list[str]]:
    """SQL returning one row: total patients, entry patients, then the count after each criterion."""
    ctes, params, names = _chain(con, spec)
    counts = ", ".join(f"(SELECT count(*) FROM s{i})" for i in range(len(spec.inclusion_criteria) + 1))
    return f"WITH {', '.join(ctes)} SELECT (SELECT count(*) FROM gold_dim_patient), {counts}", params, names


def members(con: duckdb.DuckDBPyConnection, spec: CohortSpec) -> list[int]:
    """patient_key of every member of the baseline definition."""
    ctes, params, _ = _chain(con, spec)
    last = f"s{len(spec.inclusion_criteria)}"
    return [r[0] for r in con.execute(f"WITH {', '.join(ctes)} SELECT patient_key FROM {last} ORDER BY 1", params).fetchall()]


def step_members(con: duckdb.DuckDBPyConnection, spec: CohortSpec) -> list[set[int]]:
    """The patient_key set after the entry event, then after each inclusion criterion."""
    ctes, params, _ = _chain(con, spec)
    return [{r[0] for r in con.execute(f"WITH {', '.join(ctes)} SELECT patient_key FROM s{i}", params).fetchall()}
            for i in range(len(spec.inclusion_criteria) + 1)]


def evidence_sql(con: duckdb.DuckDBPyConnection, spec: CohortSpec, criterion: Criterion | None) -> tuple[str, list[object]]:
    """SQL for the source lines that put final members past one criterion, or past the entry event when None."""
    ctes, params, _ = _chain(con, spec)
    ev = spec.entry_event
    table, match = (ev.table, ev.match) if criterion is None else (criterion.table, criterion.match)
    where = " AND ".join(_condition(m, "x", _columns(con, table), params) for m in match)
    if criterion is None:
        where += f' AND x."{ev.date_field}" = e.entry_date'
    return (f"WITH {', '.join(ctes)} SELECT x._src_file, x._src_line FROM {table} x "
            f"JOIN s{len(spec.inclusion_criteria)} e USING (patient_key) WHERE {where}"), params


def match_text(match: list[Match]) -> str:
    """A criterion's rule in words, from the YAML: 'code 4548-4 · value above 5.7 · obs date on a later day than entry date'."""
    words = {"eq": "", "neq": "not ", "gt": "above ", "gte": "at or above ", "lt": "below ", "lte": "at or below ",
             "icontains": "contains ", "gt_day": "on a later day than ", "gte_day": "on or after "}
    return " · ".join(f"{m.field.replace('_shifted', '').replace('_num', '').replace('_', ' ')} {words[m.operator]}{str(m.value).replace('_', ' ')}" for m in match)


def apply_variant(spec: CohortSpec, variant: Variant) -> CohortSpec:
    if variant.override is None:
        return spec
    o = variant.override
    out = spec.model_copy(deep=True)
    hits = [m for c in out.inclusion_criteria if c.id == o.criterion for m in c.match if m.field == o.field]
    if len(hits) != 1:
        raise ValueError(f"Variant {variant.name!r} must name exactly one match; {o.criterion}.{o.field} found {len(hits)}.")
    hits[0].operator = o.operator
    return out


def run(con: duckdb.DuckDBPyConnection, spec: CohortSpec) -> CohortResult:
    sql, params, names = compile_steps(con, spec)
    row = con.execute(sql, params).fetchone()
    steps = [StepCount(step=n, patients=v) for n, v in zip(names, row, strict=True)]

    variants: dict[str, int] = {}
    for v in spec.sensitivity:
        vsql, vparams, _ = compile_steps(con, apply_variant(spec, v))
        variants[v.name] = con.execute(vsql, vparams).fetchone()[-1]

    sec_n = sec_diff = None
    if spec.entry_event.secondary_match is not None:
        p1: list[object] = []
        a = _entry_ctes(con, spec.entry_event, spec.entry_event.match, p1)
        p2: list[object] = []
        b = _entry_ctes(con, spec.entry_event, spec.entry_event.secondary_match.match, p2)
        sec_n = con.execute(f"WITH {b} SELECT count(*) FROM s0", p2).fetchone()[0]
        a_set = {r[0] for r in con.execute(f"WITH {a} SELECT patient_key FROM s0", p1).fetchall()}
        b_set = {r[0] for r in con.execute(f"WITH {b} SELECT patient_key FROM s0", p2).fetchall()}
        sec_diff = len(a_set ^ b_set)
    return CohortResult(cohort_id=spec.id, steps=steps, variants=variants,
                        secondary_entry_patients=sec_n, secondary_entry_disagreements=sec_diff)
