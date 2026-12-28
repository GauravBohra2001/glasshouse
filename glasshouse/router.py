"""Rule-based fallback: builds the same QuerySpec from the same semantic.yaml, with no model.

It matches value labels and synonyms listed in semantic.yaml, longest phrase first, so it can only
ever name fields and values that the whitelist exposes. Known limit: words it cannot map are ignored
once at least one filter matched, so an unusual qualifier can be dropped silently. The AI path
does not have that limit; this one exists so the product runs with no key.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from glasshouse.query import Filter, QuerySpec


class Proposal(BaseModel):
    answerable: bool
    missing: str | None = None
    query: QuerySpec | None = None


_NOT_COUNT = r"\b(average|mean|median|sum|total cost|how much|percent|percentage|ratio|rate of|trend)\b"
_EXCLUDED = {
    "Geography (state, county, city, zip, address)":
        r"\b(state|county|city|cities|town|zip|zipcode|postcode|address|street|neighbou?rhood|massachusetts|"
        r"boston|worcester|springfield|lives? in|living in|located)\b",
    "Names and identifiers": r"\b(name|names|ssn|social security|passport|driver'?s licen[cs]e|phone|email)\b",
    "Special-category data (HIV status, sexual orientation, housing, abuse, cause of death)":
        r"\b(hiv|sexual orientation|gay|lesbian|bisexual|homeless|housing|abuse|cause of death|died of|died from)\b",
}
_COMPARE = [(r"(?:at least|>=|no less than)", "gte"), (r"(?:at most|<=|no more than)", "lte"),
            (r"(?:above|over|greater than|more than|higher than|exceeding|>)", "gt"),
            (r"(?:below|under|less than|lower than|<)", "lt")]
_GROUP = {"gender": r"gender|sex", "race": r"race", "ethnicity": r"ethnicity", "marital_status": r"marital status",
          "age_band": r"age band|age group|age", "deceased": r"vital status|deceased", "observation_year": r"year"}
_NEGATION = re.compile(r"(?:\bnot|\bnon|n't|\bwithout|\bexcluding)[\s-]*(?:aged\s+)?$")
_PATIENT_FIELDS = ("gender", "race", "ethnicity", "marital_status", "age_band", "deceased")
_CODE_FIELDS = ("condition_code", "observation_code", "medication_code")


def _phrases(field: dict[str, Any]) -> list[tuple[str, Any]]:
    out = []
    for v in field.get("values", []):
        for p in [*v.get("synonyms", []), *([v["label"]] if "label" in v else [])]:
            out.append((p.lower(), v["value"]))
    return sorted(out, key=lambda t: -len(t[0]))


def _find(text: str, phrase: str) -> re.Match[str] | None:
    return re.search(rf"(?<![\w-]){re.escape(phrase)}(?![\w])", text)


def route(question: str, semantic: dict[str, Any]) -> Proposal:
    q = " ".join(question.lower().split())
    names = sorted(f["name"] for f in semantic["fields"])
    if re.search(_NOT_COUNT, q):
        return Proposal(answerable=False, missing="Only patient counts are available (metric patient_count): "
                                                  "no averages, sums, rates or percentages.")
    for label, pattern in _EXCLUDED.items():
        if re.search(pattern, q):
            return Proposal(answerable=False, missing=f"{label} is deliberately not exposed. Fields that exist: "
                                                      f"{', '.join(names)}.")
    fields = {f["name"]: f for f in semantic["fields"]}
    filters: list[Filter] = []
    group_by: list[str] = []

    for name, pattern in _GROUP.items():
        m = re.search(rf"\b(?:by|per|across|for each)\s+(?:{pattern})\b", q)
        if m and name in fields:
            group_by.append(name)
            q = q[:m.start()] + " " * (m.end() - m.start()) + q[m.end():]

    cohort = None
    for c in semantic.get("cohorts", []):
        terms = c.get("router_terms") or []
        if terms and all(any(_find(q, t.lower()) for t in group) for group in terms):
            cohort = c["id"]

    for name in (*_PATIENT_FIELDS, *_CODE_FIELDS):
        if name not in fields:
            continue
        hits: dict[Any, str] = {}
        for phrase, value in _phrases(fields[name]):
            m = _find(q, phrase)
            if not m:
                continue
            negated = bool(_NEGATION.search(q[:m.start()].rstrip())) and name in _PATIENT_FIELDS
            hits.setdefault(value, "neq" if negated else "eq")
            q = q[:m.start()] + " " * (m.end() - m.start()) + q[m.end():]
        if not hits:
            continue
        if cohort and name in _CODE_FIELDS:
            continue  # the cohort definition already holds its codes
        eq = [v for v, op in hits.items() if op == "eq"]
        filters += [Filter(field=name, operator="neq", value=v) for v, op in hits.items() if op == "neq"]
        if len(eq) == 1:
            filters.append(Filter(field=name, operator="eq", value=eq[0]))
        elif eq:
            filters.append(Filter(field=name, operator="in", value=eq))

    if any(f.field == "observation_code" for f in filters):
        for pattern, op in _COMPARE:
            m = re.search(rf"{pattern}\s*(\d+(?:\.\d+)?)", q)
            if m:
                filters.append(Filter(field="observation_value", operator=op, value=float(m.group(1))))
                break
    m = re.search(r"\b(?:in|during)\s+((?:19|20)\d\d)\b", q)
    if m and "observation_year" in fields:
        filters.append(Filter(field="observation_year", operator="eq", value=int(m.group(1))))

    if not filters and not group_by and cohort is None:
        if re.fullmatch(r"\W*how many (?:patients|people)(?: are there| in total| total)?\W*", q):
            return Proposal(answerable=True, query=QuerySpec())
        return Proposal(answerable=False, missing="The question did not map to any field. Fields that exist: "
                                                  f"{', '.join(names)}.")
    return Proposal(answerable=True, query=QuerySpec(cohort=cohort, filters=filters, group_by=group_by))
