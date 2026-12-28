"""QuerySpec to SQL, with suppression and the differencing guard as hard gates before any value leaves.

Every field name is validated against semantic.yaml (the whitelist) before compiling. The SQL is built
from the @semantic_field declarations in code, never from the YAML and never from a model. Every value
is bound as a query parameter.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal
from typing import Any, Literal

import duckdb
from pydantic import BaseModel

from glasshouse import config, gold  # noqa: F401  importing gold registers the field declarations
from glasshouse.guard import REFUSED, Guard
from glasshouse.semantic import FIELDS, GRAIN_TABLE, Field

Operator = Literal["eq", "neq", "gt", "gte", "lt", "lte", "in", "between", "icontains"]
_SQL_OP = {"eq": "=", "neq": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
SUPPRESSED = ("Suppressed. Fewer than {k} patients match, so the count is not shown. "
              "Widen a filter or drop one.")


class Filter(BaseModel):
    field: str
    operator: Operator
    value: bool | int | float | str | list[str | int | float]


class QuerySpec(BaseModel):
    """One patient count. The same model the agent emits and the SQL compiler consumes."""

    metric: Literal["patient_count"] = "patient_count"
    cohort: str | None = None  # a cohort id, e.g. CH-001
    cohort_variant: str | None = None  # one of the cohort's declared variants; None means baseline here
    filters: list[Filter] = []
    group_by: list[str] = []


class Cell(BaseModel):
    group: dict[str, Any]
    value: int | None
    suppressed: bool


class QueryResult(BaseModel):
    value: int | None
    suppressed: bool
    refused: bool
    reason: str | None
    cells: list[Cell]
    lineage_token: str
    sql: str
    fields_used: list[str]
    prior_question: str | None = None  # the earlier question the guard compared against, when refused


class InvalidQuery(ValueError):
    """The spec cannot run. The message says why and what would."""


class UnknownField(InvalidQuery):
    pass


def _coerce(f: Field, v: Any) -> Any:
    if isinstance(v, list):
        return [_coerce(f, x) for x in v]
    try:
        if f.value_type == "boolean":
            if isinstance(v, str):
                if v.lower() not in ("true", "false"):
                    raise ValueError(v)
                return v.lower() == "true"
            return bool(v)
        if f.value_type == "number":
            return Decimal(str(v))
        if f.value_type == "integer":
            return int(v)
    except (ValueError, ArithmeticError) as e:
        raise InvalidQuery(f"{f.name} needs a {f.value_type} value, not {v!r}.") from e
    return str(v)


def validate(spec: QuerySpec, semantic: dict[str, Any]) -> QuerySpec:
    """Check the spec against semantic.yaml. Returns a normalised copy, cohort folded into a filter."""
    allowed = {f["name"]: f for f in semantic["fields"]}
    named = [f.field for f in spec.filters] + spec.group_by
    unknown = sorted({n for n in named if n not in allowed})
    if unknown:
        raise UnknownField(f"Unknown field {', '.join(unknown)}. Fields that exist: {', '.join(sorted(allowed))}.")
    stale = [n for n in named if n not in FIELDS]
    if stale:
        raise InvalidQuery(f"semantic.yaml names {stale}, which the code does not declare. Rerun the pipeline.")
    filters = list(spec.filters)
    if spec.cohort is not None:
        filters.append(Filter(field="cohort", operator="eq", value=f"{spec.cohort}:{spec.cohort_variant or 'baseline'}"))
    out = []
    for flt in filters:
        f = FIELDS[flt.field]
        if flt.operator not in allowed[flt.field]["operators"]:
            raise InvalidQuery(f"{flt.field} allows {allowed[flt.field]['operators']}, not {flt.operator}.")
        if flt.operator in ("in", "between") and not isinstance(flt.value, list):
            raise InvalidQuery(f"{flt.operator} needs a list value.")
        if flt.operator == "between" and len(flt.value) != 2:  # type: ignore[arg-type]
            raise InvalidQuery("between needs exactly two values.")
        value = _coerce(f, flt.value)
        codes = value if isinstance(value, list) else [value]
        if flt.field == "observation_code" and set(map(str, codes)) & set(config.SPECIAL_CATEGORY_OBS_CODES):
            raise InvalidQuery("That observation is a special-category field and is deliberately not queryable.")
        if flt.field == "cohort":
            value = value if ":" in value else f"{value}:baseline"
            known = [f"{c['id']}:{v['name']}" for c in semantic["cohorts"] for v in c.get("variants") or [{"name": "baseline"}]]
            if value not in known:
                raise InvalidQuery(f"Unknown cohort or variant {value!r}. Known: {', '.join(known)}.")
        out.append(Filter(field=flt.field, operator=flt.operator, value=value))
    code_fields = [f.field for f in out if f.field in ("condition_code", "medication_code", "observation_code")]
    repeated = sorted({c for c in code_fields if code_fields.count(c) > 1})
    if repeated:  # filters on one grain share a row, so two codes on it can never both match
        raise InvalidQuery(f"{', '.join(repeated)} appears more than once. Filters on one table apply to the same row, "
                           "so two different codes can never both match. Ask about one at a time.")
    for g in spec.group_by:
        if not FIELDS[g].groupable:
            raise InvalidQuery(f"{g} cannot be grouped by.")
    fact_grains = {FIELDS[g].grain for g in spec.group_by} - {"patient"}
    if len(spec.group_by) > 2 or len(fact_grains) > 1:
        raise InvalidQuery("Group by at most two fields, and at most one of condition, medication or observation.")
    return QuerySpec(metric=spec.metric, filters=out, group_by=list(spec.group_by))


_WORDS = {"eq": "is", "neq": "is not", "gt": "is above", "gte": "is at or above", "lt": "is below", "lte": "is at or below",
          "in": "is one of", "between": "is between"}


def counted(spec: QuerySpec, semantic: dict[str, Any]) -> str:
    """What a count counts, in one sentence, from the spec and the labels in semantic.yaml. Written by code."""
    labels = {(f["name"], str(v["value"])): v["label"] for f in semantic["fields"] for v in f.get("values", []) if "label" in v}

    def phrase(f: Filter) -> str:
        shown = [f"{labels[f.field, str(v)]} ({v})" if (f.field, str(v)) in labels else str(v).lower() if isinstance(v, bool)
                 else str(v) for v in (f.value if isinstance(f.value, list) else [f.value])]
        return f"{f.field.replace('_', ' ')} {_WORDS[f.operator]} {(' and ' if f.operator == 'between' else ', ').join(shown)}"

    where = " and ".join(phrase(f) for f in spec.filters)
    by = f", by {' and '.join(g.replace('_', ' ') for g in spec.group_by)}" if spec.group_by else ""
    cohort = next((c for c in semantic["cohorts"] if c["id"] == spec.cohort), None)
    if cohort is None:
        return (f"Patients whose {where}" if where else "Every patient in the data") + by + "."
    variant = next((v for v in cohort.get("variants") or [] if v["name"] == spec.cohort_variant and not v.get("baseline")), None)
    parts = [" ".join(cohort["description"].split()), variant["description"] if variant else "", f"Also: {where}{by}." if where or by else ""]
    return " ".join(p for p in parts if p)


def _predicate(flt: Filter, alias: str, params: list[Any]) -> str:
    col = FIELDS[flt.field].column.format(x=alias)
    if flt.operator == "in":
        params.extend(flt.value)  # type: ignore[arg-type]
        return f"{col} IN ({', '.join('?' for _ in flt.value)})"  # type: ignore[union-attr]
    if flt.operator == "between":
        params.extend(flt.value)  # type: ignore[arg-type]
        return f"{col} BETWEEN ? AND ?"
    params.append(flt.value)
    return f"{col} {_SQL_OP[flt.operator]} ?"


def compile_sql(spec: QuerySpec) -> tuple[str, list[Any]]:
    """SQL returning the matched patient_key list, per group when grouped. Filters on one grain share a row."""
    params: list[Any] = []
    by_grain: dict[str, list[Filter]] = {}
    for flt in spec.filters:
        by_grain.setdefault(FIELDS[flt.field].grain, []).append(flt)
    where = []
    for grain, flts in by_grain.items():
        preds = " AND ".join(_predicate(f, "x", params) for f in flts)
        where.append(f"EXISTS (SELECT 1 FROM {GRAIN_TABLE[grain]} x WHERE x.patient_key = p.patient_key AND {preds})")
    base = f"SELECT p.patient_key FROM gold_dim_patient p WHERE {' AND '.join(where) or 'TRUE'}"
    if not spec.group_by:
        return f"SELECT list(patient_key ORDER BY patient_key) FROM ({base})", params

    joins, cols = [], []
    for i, g in enumerate(spec.group_by):
        f = FIELDS[g]
        if f.grain == "patient":
            cols.append(f"{f.column.format(x='d')} AS g{i}")
        else:
            preds = " AND ".join(_predicate(x, "x", params) for x in by_grain.get(f.grain, []))
            joins.append(f"JOIN (SELECT DISTINCT x.patient_key, {f.column.format(x='x')} AS v FROM {GRAIN_TABLE[f.grain]} x"
                         f"{' WHERE ' + preds if preds else ''}) f{i} ON f{i}.patient_key = b.patient_key")
            cols.append(f"f{i}.v AS g{i}")
    sql = (f"SELECT {', '.join(cols)}, list(DISTINCT b.patient_key) FROM ({base}) b "
           f"JOIN gold_dim_patient d ON d.patient_key = b.patient_key {' '.join(joins)} GROUP BY ALL ORDER BY ALL")
    return sql, params


def fact_rows_sql(filters: list[Filter], table: str, keys: list[int]) -> tuple[str, list[Any]]:
    """SQL for the source lines in one fact table that match the filters, for a set of patients."""
    params: list[Any] = []
    preds = " AND ".join(_predicate(f, "x", params) for f in filters)
    return (f"SELECT x._src_file, x._src_line FROM {table} x WHERE {preds} AND x.patient_key IN (SELECT unnest(?::BIGINT[]))",
            [*params, keys])


def run(con: duckdb.DuckDBPyConnection, semantic: dict[str, Any], spec: QuerySpec, guard: Guard, question: str) -> QueryResult:
    """Validate, compile, execute, then suppression and the guard. A value leaves only if both pass."""
    spec = validate(spec, semantic)
    sql, params = compile_sql(spec)
    rows = con.execute(sql, params).fetchall()
    if spec.group_by:
        groups = [(dict(zip(spec.group_by, r[:-1], strict=True)), set(r[-1])) for r in rows]
    else:
        groups = [({}, set(rows[0][0] or []))]
    token = hashlib.sha256(f"{semantic['batch_id']}|{spec.model_dump_json()}".encode()).hexdigest()[:16]
    used = sorted({f.field for f in spec.filters} | set(spec.group_by))

    def result(value: int | None, suppressed: bool, refused: bool, reason: str | None, cells: list[Cell],
               prior: str | None = None) -> QueryResult:
        return QueryResult(value=value, suppressed=suppressed, refused=refused, reason=reason, cells=cells,
                           lineage_token=token, sql=sql, fields_used=used, prior_question=prior)

    # Gate 1, query-set size: a set under MIN_CELL is never released.
    released = [keys for _, keys in groups if len(keys) >= config.MIN_CELL]
    if not released:
        return result(None, True, False, SUPPRESSED.format(k=config.MIN_CELL), [])
    # Gate 2, query-set overlap: refuse if this answer and an earlier one differ by 1 to MIN_CELL - 1 patients.
    prior = guard.check(released)
    if prior is not None:
        return result(None, False, True, REFUSED.format(prior=prior, k=config.MIN_CELL), [], prior)
    guard.record(question, released)
    if not spec.group_by:
        return result(len(released[0]), False, False, None, [])
    cells = [Cell(group=g, value=len(k) if len(k) >= config.MIN_CELL else None, suppressed=len(k) < config.MIN_CELL)
             for g, k in groups]
    return result(None, False, False, None, cells)
