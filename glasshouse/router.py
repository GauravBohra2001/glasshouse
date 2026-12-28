"""Rule-based router: the model of last resort. Builds the same QuerySpec from the same semantic.yaml.

It fails closed. Every word of the question must be accounted for: matched to a whitelisted field or
value, part of a declared cohort's vocabulary, or a function word ("how", "many", "have"). Anything
left over makes it refuse and name that word. It never drops a word and answers a narrower question.
It also refuses what a QuerySpec cannot express: a negated diagnosis, drug or lab ("without diabetes"),
and two diagnoses, drugs or labs at once ("diabetes and hypertension"), since filters on one grain
share a row.

The lexicon below is parsing code for the no-key path, not a semantic-layer synonym list, and it is
never sent to a model.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel

from glasshouse.agent_spec import nearest
from glasshouse.query import Filter, QuerySpec

VERIFIED_MATCH = 0.9  # similarity at which a verified query is used as is


class Route(BaseModel):
    action: Literal["query", "clarify", "refuse"]
    spec: QuerySpec | None = None
    cohort: str | None = None
    missing: str | None = None
    verified: str | None = None


LEXICON: dict[str, dict[Any, list[str]]] = {
    "gender": {"F": ["women", "woman", "female", "females"], "M": ["men", "man", "male", "males"]},
    "ethnicity": {"nonhispanic": ["non-hispanic", "non hispanic"]},
    "marital_status": {"M": ["married"], "S": ["single", "unmarried"]},
    "deceased": {True: ["deceased", "dead", "died"], False: ["alive", "living", "not deceased"]},
    "age_band": {"0-17": ["under 18", "children"], "90+": ["90 and over", "90 or older", "over 90", "aged 90+"]},
    "condition_code": {"44054006": ["diabetic", "diabetics", "type 2 diabetic", "type 2 diabetics"]},
}
# Function words a question is built from. They carry no filter, so they may be left unmatched.
_STOP = frozenset("""how many number of count counts total patients patient people person persons individuals are is
    was were be been being there have has had having do does did with who whom whose that which and or the a an
    in on at to for by from among any ever all also currently they their them it its what as one if so far our
    my we here please show tell me give find get got test tests tested result results level levels value values
    reading readings measured recorded prescribed prescription taking take takes taken took diagnosed diagnosis
    condition medication drug lab observation total""".split())  # noqa: SIM905  a word list reads better as text
# Words that never cause a refusal alone but are named with the word next to them ("over 65", "heart disease").
_WEAK = frozenset("over under above below than more less greater higher lower least most disease diseases status".split())  # noqa: SIM905
_NOT_COUNT = r"\b(average|mean|median|sum|total cost|how much|percent of|percentage|ratio|rate of|trend|list)\b"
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
          "age_band": r"age band|age group|age", "deceased": r"vital status", "observation_year": r"year"}
_NEGATION = re.compile(r"(?:\bnot|\bnon|n't|\bwithout|\bexcluding)[\s-]*(?:aged)?$")
_PATIENT_FIELDS = ("gender", "race", "ethnicity", "marital_status", "age_band", "deceased")
_CODE_FIELDS = ("condition_code", "observation_code", "medication_code")


def _age_phrases(value: str) -> list[str]:
    """Plain forms of an age band such as 40-49: "aged 40 to 49", "in their 40s", "between 40 and 49"."""
    m = re.fullmatch(r"(\d+)-(\d+)", value)
    if not m:
        return []
    lo, hi = m.groups()
    out = [value, f"aged {value}", f"{lo} to {hi}", f"aged {lo} to {hi}", f"between {lo} and {hi}"]
    if int(lo) % 10 == 0 and int(hi) == int(lo) + 9:
        out.append(f"in their {lo}s")
    return out


def _phrases(field: dict[str, Any]) -> list[tuple[str, Any]]:
    out = [(p.lower(), v) for v, ps in LEXICON.get(field["name"], {}).items() for p in ps]
    for v in field.get("values", []):
        if field["name"] == "age_band":
            out += [(p, v["value"]) for p in _age_phrases(str(v["value"]))]
        for p in [*v.get("synonyms", []), *([v["label"]] if "label" in v else []), str(v["value"])]:
            raw = p == str(v["value"])
            if raw and (field["name"] not in _PATIENT_FIELDS or len(p) < 3):
                continue  # codes match by label, never by digits; single letters like F, M, S never match alone
            out.append((p.lower(), v["value"]))
    return sorted(set(out), key=lambda t: (-len(t[0]), str(t)))


def _find(text: str, phrase: str) -> re.Match[str] | None:
    return re.search(rf"(?<![\w-]){re.escape(phrase)}(?![\w])", text)


def _blank(q: str, start: int, end: int) -> str:
    return q[:start] + " " * (end - start) + q[end:]


def _words(text: str) -> set[str]:
    return {w.strip(".,'-%+?") for w in re.findall(r"[a-z0-9][a-z0-9.'+%-]*", text.lower())}


def _cohort(q: str, cohorts: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str | None]:
    for c in cohorts:
        terms = c.get("router_terms") or []
        named = any(_find(q, a.lower()) for a in c.get("router_aliases") or [])
        if named or (terms and all(any(_find(q, t.lower()) for t in group) for group in terms)):
            variant = next((v["name"] for v in c.get("variants") or []
                            if any(_find(q, t.lower()) for t in v.get("router_terms") or [])), None)
            return c, variant
    return None, None


def _cohort_vocabulary(c: dict[str, Any]) -> set[str]:
    """Words a question about this cohort may use without them becoming filters."""
    text = " ".join([c.get("description", ""), *c.get("router_aliases", []), *c.get("router_vocabulary", []),
                     *(t for g in c.get("router_terms", []) for t in g),
                     *(t for v in c.get("variants", []) for t in v.get("router_terms", []))])
    return _words(text)


def _leftover(rest: str, allowed: set[str]) -> list[str]:
    """Phrases of unmatched words that are neither function words nor allowed, in question order."""
    phrases: list[str] = []
    run: list[str] = []
    weak: list[str] = []
    for raw in re.findall(r"[a-z0-9][a-z0-9.'+%-]*", rest):
        w = raw.strip(".,'-%+?")
        if not w:
            continue
        if w in _WEAK:
            (run if run else weak).append(w)
        elif w in _STOP or w in allowed:
            if run:
                phrases.append(" ".join(run))
            run, weak = [], []
        else:
            run = [*run, w] if run else [*weak, w]
            weak = []
    if run:
        phrases.append(" ".join(run))
    return phrases


def route(question: str, semantic: dict[str, Any], use_verified: bool = True) -> Route:
    q = " ".join(question.lower().split())
    names = ", ".join(sorted(f["name"] for f in semantic["fields"]))
    if use_verified:
        best = nearest(question, semantic.get("verified_queries") or [], k=1)
        if best and best[0][0] >= VERIFIED_MATCH:
            v = best[0][1]
            spec = QuerySpec.model_validate(v["spec"])
            if v["expected"] == "clarify":
                return Route(action="clarify", cohort=spec.cohort, spec=spec, verified=v["name"])
            return Route(action="query", spec=spec, verified=v["name"])
    if re.search(_NOT_COUNT, q):
        return Route(action="refuse", missing="Only patient counts are available (metric patient_count): "
                                              "no averages, sums, rates, percentages or patient lists.")
    for label, pattern in _EXCLUDED.items():
        if re.search(pattern, q):
            return Route(action="refuse", missing=f"{label} is deliberately not exposed. Fields that exist: {names}.")

    def refuse(what: str) -> Route:
        return Route(action="refuse", missing=f"{what} Fields that exist: {names}.")

    fields = {f["name"]: f for f in semantic["fields"]}
    filters: list[Filter] = []
    group_by: list[str] = []
    for name, pattern in _GROUP.items():
        m = re.search(rf"\b(?:by|per|across|for each)\s+(?:{pattern})\b", q)
        if m and name in fields:
            group_by.append(name)
            q = _blank(q, m.start(), m.end())
    cohort, variant = _cohort(q, semantic.get("cohorts") or [])
    for name in (*_PATIENT_FIELDS, *_CODE_FIELDS):
        if name not in fields:
            continue
        hits: dict[Any, str] = {}
        for phrase, value in _phrases(fields[name]):
            m = _find(q, phrase)
            if not m:
                continue
            neg = _NEGATION.search(q[:m.start()].rstrip())
            if neg and name in _CODE_FIELDS:
                return refuse(f"'{q[neg.start():m.end()].strip()}': a count of patients without a diagnosis, drug "
                              "or lab is not supported.")
            hits.setdefault(value, "neq" if neg else "eq")
            q = _blank(q, neg.start() if neg else m.start(), m.end())
        if not hits or (cohort and name in _CODE_FIELDS):
            continue  # a cohort definition already holds its codes
        if name in _CODE_FIELDS and len(hits) > 1:
            return refuse(f"'{name}' was asked for {len(hits)} different values at once; ask about one at a time.")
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
                q = _blank(q, m.start(), m.end())
                break
    m = re.search(r"\b(?:in|during)\s+((?:19|20)\d\d)\b", q)
    if m and "observation_year" in fields:
        filters.append(Filter(field="observation_year", operator="eq", value=int(m.group(1))))
        q = _blank(q, m.start(), m.end())

    leftover = _leftover(q, _cohort_vocabulary(cohort) if cohort else set())
    if leftover:
        listed = ", ".join(f"'{p}'" for p in leftover)
        return refuse(f"{listed} {'does' if len(leftover) == 1 else 'do'} not map to any field, so the question "
                      "cannot be answered as asked.")
    cohort_id = cohort["id"] if cohort else None
    if cohort and variant is None and cohort.get("variants"):
        return Route(action="clarify", cohort=cohort_id, spec=QuerySpec(cohort=cohort_id, filters=filters, group_by=group_by))
    if not filters and not group_by and cohort is None:
        if re.fullmatch(r"\W*how many (?:patients|people)(?: are there| in total| total)?\W*", " ".join(question.lower().split())):
            return Route(action="query", spec=QuerySpec())
        stray = sorted(_words(q) & _WEAK)
        what = f"{', '.join(repr(w) for w in stray)} on its own" if stray else "The question"
        return refuse(f"{what} did not map to any field.")
    return Route(action="query", spec=QuerySpec(cohort=cohort_id, cohort_variant=variant, filters=filters, group_by=group_by))
