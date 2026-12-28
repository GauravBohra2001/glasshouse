"""The semantic layer. Fields are declared with @semantic_field next to the gold transform that
produces them (gold.py); this module collects the declarations and emits semantic.yaml with live counts.

semantic.yaml is a strict whitelist: a field not declared here cannot be queried. No geography,
free text or special-category field is declared, so none can be asked for.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, TypeVar

import duckdb
import yaml

from glasshouse import config
from glasshouse.rules import BY_ID

Grain = Literal["patient", "condition", "medication", "observation", "cohort"]
ValueType = Literal["text", "number", "integer", "boolean"]

GRAIN_TABLE: dict[str, str] = {
    "patient": "gold_dim_patient",
    "condition": "gold_fact_condition",
    "medication": "gold_fact_medication",
    "observation": "gold_fact_observation",
    "cohort": "gold_cohort_membership",
}


@dataclass(frozen=True)
class Field:
    name: str
    grain: Grain
    column: str  # SQL over the grain's table, with {x} for its alias. Code only, never read from YAML.
    description: str
    synonyms: list[str]
    derived_from: list[str]
    rules: list[str]
    operators: list[str]
    value_type: ValueType = "text"
    groupable: bool = True
    list_values: bool = False  # emit the values held by at least MIN_CELL patients
    label_column: str | None = None
    value_synonyms: dict[str, list[str]] = field(default_factory=dict)


FIELDS: dict[str, Field] = {}
F = TypeVar("F", bound=Callable[..., Any])


def semantic_field(**kwargs: Any) -> Callable[[F], F]:
    """Declare a queryable field on the transform that produces it."""
    declared = Field(**kwargs)
    unknown = [r for r in declared.rules if r not in BY_ID]
    if unknown:
        raise ValueError(f"Field {declared.name} names rules {unknown} that are not in the registry.")

    def register(fn: F) -> F:
        if declared.name in FIELDS:
            raise ValueError(f"Field {declared.name} is declared twice.")
        FIELDS[declared.name] = declared
        return fn

    return register


METRICS = [{"name": "patient_count",
            "description": f"Distinct patients matching every filter. Any count below {config.MIN_CELL} is refused."}]


def _values(con: duckdb.DuckDBPyConnection, f: Field) -> list[dict[str, Any]]:
    table, col = GRAIN_TABLE[f.grain], f.column.format(x="x")
    label = f"min(x.{f.label_column})" if f.label_column else "NULL"
    rows = con.execute(
        f"""SELECT {col} AS v, {label} AS label FROM {table} x WHERE {col} IS NOT NULL GROUP BY 1
            HAVING count(DISTINCT x.patient_key) >= {config.MIN_CELL} ORDER BY 1""").fetchall()
    out = []
    for v, lab in rows:
        if f.name == "observation_code" and v in config.SPECIAL_CATEGORY_OBS_CODES:
            continue
        entry: dict[str, Any] = {"value": v}
        if lab is not None:
            entry["label"] = lab
        syn = f.value_synonyms.get(str(v).lower() if isinstance(v, bool) else str(v))
        if syn:
            entry["synonyms"] = syn
        out.append(entry)
    return out


def emit(con: duckdb.DuckDBPyConnection, path: Path, batch_id: str, cohorts: list[dict[str, Any]],
         verified: dict[str, Any] | None = None) -> dict[str, Any]:
    """Write semantic.yaml from the declarations, with a live row count per field.

    verified holds the verified queries; each spec is validated against the finished whitelist first,
    so a verified query naming a missing field fails the build instead of misleading the agent.
    """
    from glasshouse import gold  # noqa: F401  importing gold registers every declaration

    fields = []
    for f in FIELDS.values():
        table, col = GRAIN_TABLE[f.grain], f.column.format(x="x")
        entry: dict[str, Any] = {"name": f.name, "kind": "dimension", "grain": f.grain, "description": f.description}
        if f.synonyms:  # only domain terms and code systems carry synonyms; general ones cost tokens for nothing
            entry["synonyms"] = f.synonyms
        entry |= {"derived_from": f.derived_from, "rules": f.rules, "operators": f.operators, "value_type": f.value_type,
                  "groupable": f.groupable, "row_count": con.execute(f"SELECT count({col}) FROM {table} x").fetchone()[0]}
        if f.list_values:
            entry["values"] = _values(con, f)
        fields.append(entry)
    doc = {
        "generated_by": "glasshouse.semantic.emit, from the @semantic_field declarations in gold.py",
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "batch_id": batch_id,
        "min_cell": config.MIN_CELL,
        "metrics": METRICS,
        "cohorts": cohorts,
        "fields": fields,
    }
    if verified is not None:
        from glasshouse import query

        for v in verified["queries"]:
            query.validate(query.QuerySpec.model_validate(v["spec"]), doc)
        doc["verified_queries"] = [{**v, "verified_by": verified["verified_by"], "verified_at": verified["verified_at"]}
                                   for v in verified["queries"]]
    path.write_text(yaml.dump(doc, Dumper=_NoAliases, sort_keys=False, allow_unicode=True, width=120))
    return doc


class _NoAliases(yaml.SafeDumper):
    """Write repeated lists in full, so a reader never meets a YAML anchor."""

    def ignore_aliases(self, data: Any) -> bool:
        return True


def load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"{path} does not exist, so no question can be answered. Run the pipeline first.")
    return yaml.safe_load(path.read_text())
