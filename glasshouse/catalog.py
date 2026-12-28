"""What the Run and Catalog screens show: the last run's counts, the rows behind each rule, and the
reference listing. Everything is read from the run's own tables, semantic.yaml and the cohort files.
"""

from __future__ import annotations

from typing import Any

import duckdb

from glasshouse import agent_spec, cohort, config, lineage
from glasshouse.gold import EXCLUDED
from glasshouse.privacy import redact
from glasshouse.rules import BY_ID

ROWS_SHOWN = 50


def run_summary(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    layers = lineage.layers(con)
    batch_id, quarantined = con.execute("SELECT max(batch_id), sum(rows_quarantined) FROM run_log").fetchone()
    info = con.execute("SELECT release, ran_at, patients FROM run_info WHERE batch_id = ?", [batch_id]).fetchone() \
        if con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'run_info'").fetchone()[0] else None
    return {"batch_id": batch_id, "rows_in": layers[0].rows, "rows_out": layers[-1].rows, "quarantined": int(quarantined),
            "release": info[0] if info else None, "ran_at": f"{info[1].isoformat()}Z" if info else None,
            "patients": info[2] if info else None, "rule_count": len(BY_ID),
            "layers": layers, "rules": lineage.rule_counts(con)}


def _what(con: duckdb.DuckDBPyConnection, src_file: str, lines: list[int]) -> dict[int, str]:
    """The code's description for each source line, from bronze. Special-category codes are named only as such."""
    table = src_file.removesuffix(".csv")
    if table not in config.LAYOUT or "DESCRIPTION" not in config.LAYOUT[table]:
        return {}
    rows = con.execute(f"SELECT _src_line, CODE, DESCRIPTION FROM bronze_{table} WHERE _src_line IN "
                       f"({', '.join('?' for _ in lines)})", lines).fetchall()
    return {n: "special category, not shown" if code in config.SPECIAL_CATEGORY_OBS_CODES else desc or "" for n, code, desc in rows}


def rule_rows(con: duckdb.DuckDBPyConnection, rule_id: str, action: str, limit: int = ROWS_SHOWN) -> dict[str, Any]:
    """The first rows one rule quarantined, repaired or flagged. Reasons are redacted; the raw row never leaves."""
    if rule_id not in BY_ID:
        raise LookupError(f"No rule {rule_id}. Rules run from {min(BY_ID)} to {max(BY_ID)}.")
    source, reason = ("silver_quarantine", "reason") if action == "quarantine" else ("silver_flags", "detail")
    total = con.execute(f"SELECT count(*) FROM {source} WHERE rule_id = ?", [rule_id]).fetchone()[0]
    rows = con.execute(f"SELECT src_file, src_line, {reason} FROM {source} WHERE rule_id = ? ORDER BY src_file, src_line LIMIT ?",
                       [rule_id, min(limit, ROWS_SHOWN)]).fetchall()
    what = {f: _what(con, f, [r[1] for r in rows if r[0] == f]) for f in {r[0] for r in rows}}
    return {"rule_id": rule_id, "action": action, "total": total,
            "rows": [{"file": f, "line": n, "what": what[f].get(n, ""), "reason": redact(r)} for f, n, r in rows]}


def _definition(spec: cohort.CohortSpec) -> dict[str, Any]:
    ev = spec.entry_event
    return {"id": spec.id, "name": spec.name, "version": spec.version, "description": " ".join(spec.description.split()),
            "entry": {"name": ev.label or ev.name.replace("_", " "),
                      "rule": f"earliest {ev.date_field.replace('_', ' ')} · {cohort.match_text(ev.match)}"},
            "criteria": [{"id": c.id, "name": c.label or c.name.replace("_", " "), "rule": cohort.match_text(c.match)}
                         for c in spec.inclusion_criteria],
            "exit": {"specified": bool(spec.exit_criterion.get("specified")),
                     "note": " ".join(str(spec.exit_criterion.get("note", "")).split())},
            "variants": [{"name": v.name, "description": v.description} for v in spec.sensitivity]}


def catalog(semantic: dict[str, Any]) -> dict[str, Any]:
    fields = sorted(({k: v for k, v in f.items() if k != "values"} for f in semantic["fields"]), key=lambda f: f["name"])
    for f in fields:
        if f["grain"] == "cohort":  # the sum over every variant: minus the released baseline, it isolates the withheld ones
            f["row_count"] = None
    known = {c["id"] for c in semantic["cohorts"]}
    specs = [cohort.load(p) for p in sorted(config.COHORT_DIR.glob("*.yaml"))]
    return {"batch_id": semantic["batch_id"], "metrics": semantic["metrics"], "fields": fields,
            "verified_queries": semantic.get("verified_queries") or [],
            "cohorts": [_definition(s) for s in specs if s.id in known], "excluded": EXCLUDED}


def suggestions() -> list[dict[str, str]]:
    """The onboarding questions from agents/verified_queries.yaml."""
    return [{"question": v.question, "label": v.chip or v.question} for v in agent_spec.load_verified().queries if v.onboarding]
