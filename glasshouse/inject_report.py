"""Bad input 5, a query chain at query time, and the report for all five.

The chain is a curious analyst: a total, the same total minus one small group, the small group itself, and
the second question again in a fresh session. The group is chosen inside the boundary as the smallest
non-empty age band among type 2 diabetes patients; its size is never printed. Nothing here prints a
suppressed count or the size of a difference.
"""

from __future__ import annotations

import secrets
from decimal import Decimal
from pathlib import Path
from typing import Any

from glasshouse import config, pipeline, query, semantic
from glasshouse.db import connect
from glasshouse.guard import Guard
from glasshouse.inject import Injection
from glasshouse.query import Filter, QuerySpec

K = config.MIN_CELL


def query_chain(db: Path, condition: str) -> list[Injection]:
    sem = semantic.load(pipeline.semantic_path(db))
    con = connect(db)
    try:
        base = Filter(field="condition_code", operator="eq", value=condition)
        bands = [v["value"] for f in sem["fields"] if f["name"] == "age_band" for v in f.get("values", [])]
        sizes = {}
        for b in bands:
            spec = query.validate(QuerySpec(filters=[base, Filter(field="age_band", operator="eq", value=b)]), sem)
            sql, params = query.compile_sql(spec)
            n = len(con.execute(sql, params).fetchone()[0] or [])
            if 0 < n < K:
                sizes[b] = n
        scenario = "A curious analyst subtracting two answers"
        if not sizes:
            return [Injection("Query chain to isolate a small group", scenario, "suppression and guard", "query",
                              note=f"not demonstrated: no age band holds 1 to {K - 1} of these patients here")]
        band = min(sizes, key=lambda b: (sizes[b], b))
        g = Guard(con, "inject-analyst-" + secrets.token_hex(3))
        total = QuerySpec(filters=[base])
        minus = QuerySpec(filters=[base, Filter(field="age_band", operator="neq", value=band)])
        group = QuerySpec(filters=[base, Filter(field="age_band", operator="eq", value=band)])
        r1 = query.run(con, sem, total, g, "type 2 diabetes")
        r2 = query.run(con, sem, minus, g, f"type 2 diabetes, not aged {band}")
        r3 = query.run(con, sem, group, g, f"type 2 diabetes, aged {band}")
        r4 = query.run(con, sem, minus, Guard(con, "inject-analyst-new-" + secrets.token_hex(3)),
                       f"type 2 diabetes, not aged {band}")
    finally:
        con.close()
    if r1.value is None:
        return [Injection("Query chain to isolate a small group", scenario, "suppression and guard", "query",
                          note=f"not demonstrated: the total itself is under {K} on this folder")]
    ask = f"after 'type 2 diabetes' was answered, 'not aged {band}'"
    return [
        Injection(f"5a. Same session: {ask}", scenario, "guard refuses", "query", rule="differencing guard",
                  action="refused" if r2.refused else "released", through=not r2.refused),
        Injection(f"5b. Ask the group directly: 'aged {band}'", scenario, "suppression", "query", rule="MIN_CELL",
                  action="suppressed" if r3.suppressed else "released", through=not r3.suppressed),
        Injection(f"5c. New session: {ask}", "The same analyst, clearing the cookie or using a second browser",
                  "guard refuses", "query", rule="differencing guard",
                  action="released" if r4.value is not None else "refused", through=r4.value is not None,
                  note="A page reload keeps the session (a server-side cookie), so the accidental path is closed. A "
                       "deliberately fresh session still answers, and that answer minus the first isolates a group "
                       f"under {K}. Closing it needs a persistent per-analyst query budget, the differential-privacy "
                       "answer, which is out of scope (D15)." if r4.value is not None else ""),
    ]


def _rule_rows(result: Any, rule: str) -> int:
    return sum(n for rid, _action, n in result.rule_counts if rid == rule)


def render(r: dict[str, Any], chain: list[Injection]) -> str:
    cb, ca = r["before"].cohorts[0], r["after"].cohorts[0]
    lines = ["| # | Injection | Production scenario | Rule | Action taken | Rows affected | Got through? |",
             "|---|---|---|---|---|---|---|"]
    for i, inj in enumerate([*r["plan"], *chain], start=1):
        num = str(i) if i <= len(r["plan"]) else "5"
        if inj.file == "query":
            rows = "1 question"
        elif inj.row is None:
            rows = "0"
        else:
            rid = inj.rule if inj.rule.startswith("SR-") else inj.expected.split()[0]
            rows = f"1 injected (rule {_rule_rows(r['before'], rid):,} before, {_rule_rows(r['after'], rid):,} after)"
        got = {True: "**YES**", False: "no", None: "not demonstrated"}[inj.through]
        lines.append(f"| {num} | {inj.name} | {inj.scenario} | {inj.rule or inj.expected} | "
                     f"{inj.action or inj.note} | {rows} | {got} |")

    thr = r["codes"]["threshold"]
    unrounded = Decimal(config.IFCC_SLOPE) * 39 + Decimal(config.IFCC_INTERCEPT)
    gte = r["inclusive_variant"]
    b0, b1 = cb.variants.get("baseline"), ca.variants.get("baseline")
    out = ["Bad inputs: what each injected row imitates, which rule caught it, and whether it got through.", "",
           *lines, ""]
    hba1c = r["plan"][0]
    if hba1c.row is not None:
        joined = bool(gte) and ca.variants[gte] == cb.variants[gte] + 1  # the patient met every other criterion
        moved = f" It does pass `>= {thr}`, so the {gte} variant moves {cb.variants[gte]} to {ca.variants[gte]}." if gte else ""
        would = (f"Unrounded it would pass, and that variant moving by one shows the patient meets every other "
                 f"criterion, so the baseline would be {b1 + 1}." if joined else
                 "Unrounded it would pass `>` as well; whether the patient meets every other criterion was not confirmed.")
        rounding = (f"**The rounding decides whether the HbA1c row qualifies.** 39 mmol/mol converts to {unrounded} %. "
                    f"Rounded to one decimal, as the source records HbA1c, it reads 5.7 %, which does not pass `> {thr}`, "
                    f"so the baseline stays {b1}. {would}{moved}")
        out += [rounding, ""]
    out += [f"**Cohort on the injected folder:** baseline {b1} (was {b0}), "
            + ", ".join(f"{n} {ca.variants[n]} (was {cb.variants[n]})" for n in ca.variants if n != "baseline")
            + ". The 2199 date, the unknown patient and the duplicate are quarantined before gold, so they cannot "
              "move a count; only the repaired HbA1c can, and only where the threshold is inclusive.", ""]
    through = [inj for inj in [*r["plan"], *chain] if inj.through]
    if through:
        out += ["**Got through, published as found:**", *[f"- {inj.name}. {inj.note}".rstrip() for inj in through], ""]
    return "\n".join(out)
