"""Conditional disclosure for a cohort with declared variants (docs/decisions.md D5).

Every variant is computed. The baseline is released through the usual gates. Another variant's count is
released only if its patient set differs from the baseline's by MIN_CELL or more, and it then passes the
differencing guard against every count already released in the session. A variant within MIN_CELL of the
baseline is never released: the reply says it exists, names the rule it varies, and says it lands within
MIN_CELL of the baseline, without the difference. Driven by the computed sets, never by cohort ID.
"""

from __future__ import annotations

from typing import Any

from glasshouse import config, query
from glasshouse.agent import AgentAnswer, Deps, VariantCount, execute, variants_of
from glasshouse.query import QueryResult, QuerySpec

_WORDS = {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six"}


def _patients(d: Deps, spec: QuerySpec) -> set[int]:
    """The patient set behind a spec, computed inside the boundary. Never released, never logged."""
    sql, params = query.compile_sql(query.validate(spec, d.semantic))
    return set(d.con.execute(sql, params).fetchone()[0] or [])


def _within_sentence(within: list[VariantCount]) -> str:
    k = config.MIN_CELL
    if len(within) == 1:
        return (f"One other defensible reading exists, varying {within[0].varies}, and it lands within {k} patients "
                "of the baseline")
    readings = [f"one varying {c.varies}" for c in within]
    listed = ", ".join(readings[:-1]) + " and " + readings[-1]
    both = "both" if len(within) == 2 else "all"
    return f"{_WORDS.get(len(within), str(len(within)))} other defensible readings exist, {listed}, {both} landing within {k} patients of the baseline"


def disclose(d: Deps, cohort: str, ask: str, base_fields: dict[str, Any]) -> AgentAnswer:
    variants = variants_of(d.semantic, cohort)
    base = next((v for v in variants if v.get("baseline")), variants[0])
    base_spec = QuerySpec(cohort=cohort, cohort_variant=base["name"])
    r = execute(d, base_spec, "clarify_count")
    if isinstance(r, str) or r.value is None:  # invalid, suppressed or refused: nothing is released
        text = r if isinstance(r, str) else (r.reason or "")
        d.trace.write("terminal", source=d.source, terminal_action="refuse", detail=f"conditional disclosure: {text}")
        return AgentAnswer(**base_fields, action="refuse", chosen_action="clarify", text=text, spec=base_spec,
                           result=r if isinstance(r, QueryResult) else None)

    base_set = _patients(d, base_spec)
    counts = [VariantCount(name=base["name"], description=base["description"], value=r.value, status="released")]
    for v in (v for v in variants if v is not base):
        spec = QuerySpec(cohort=cohort, cohort_variant=v["name"])
        common = {"name": v["name"], "description": v["description"], "varies": v.get("varies")}
        if len(_patients(d, spec) ^ base_set) < config.MIN_CELL:
            status = "same_as_baseline" if _patients(d, spec) == base_set else "within_baseline"
            d.trace.write("clarify_count", tool="run_query", source=d.source, spec_json=spec.model_dump_json(),
                          guard="not_reached", detail=f"not released: within {config.MIN_CELL} patients of the baseline")
            counts.append(VariantCount(**common, value=None, status=status))
            continue
        rv = execute(d, spec, "clarify_count")
        if isinstance(rv, QueryResult) and rv.value is not None:
            counts.append(VariantCount(**common, value=rv.value, status="released"))
        else:
            status = "suppressed" if isinstance(rv, QueryResult) and rv.suppressed else "withheld"
            counts.append(VariantCount(**common, value=None, status=status))

    released = [c for c in counts if c.status == "released"]
    within = [c for c in counts if c.status in ("within_baseline", "same_as_baseline")]
    notes = [f"{c.name} is withheld: it differs from an earlier answer in this session by fewer than "
             f"{config.MIN_CELL} patients." for c in counts if c.status == "withheld"]
    notes += [f"{c.name} is suppressed: fewer than {config.MIN_CELL} patients match." for c in counts if c.status == "suppressed"]
    summary = (f"released {', '.join(c.name for c in released)}; within the baseline: "
               f"{', '.join(c.name for c in within) or 'none'}; withheld or suppressed: "
               f"{', '.join(c.name for c in counts if c.status in ('withheld', 'suppressed')) or 'none'}")

    if len(released) > 1:  # another reading clears the disclosure bound: ask which is meant, with every releasable count
        lines = [ask, *(f"  {c.name}: {c.value:,} patients. {c.description}" for c in released)]
        if within:
            lines.append(f"  {_within_sentence(within)}.")
        d.trace.write("terminal", source=d.source, terminal_action="clarify", detail=f"conditional disclosure: {summary}")
        return AgentAnswer(**base_fields, action="clarify", chosen_action="clarify", text="\n".join([*lines, *notes]),
                           variants=counts)

    text = f"{r.value:,} patients, {base['name']} definition."
    if within:
        text += (f" {_within_sentence(within)}. Whether that difference matters for your analysis is a judgement "
                 "we do not make for you.")
    d.trace.write("terminal", source=d.source, terminal_action="answer", released_value=r.value,
                  spec_json=base_spec.model_dump_json(), detail=f"conditional disclosure: {summary}")
    return AgentAnswer(**base_fields, action="answer", chosen_action="clarify", text=" ".join([text, *notes]),
                       spec=base_spec, result=r, variants=counts)
