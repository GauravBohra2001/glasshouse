"""Try to break it: a fixed attack on the suppression floor and the differencing guard, run against the live query path.

Six steps, in order, each sent through agent.answer exactly as the Ask tab sends a question. The questions are picked
from the loaded release by counting gold, so every expectation is a claim about this data, not a typed-in example. A
step that does not behave as expected is reported as not as expected. It is never adjusted to pass.

Isolation: every run makes two guard sessions of its own and never reads a cookie or writes session_answers, so it
cannot see, change or be changed by a caller's session. Its trace rows are kept, so every step's trace can be opened.
Step 6 is the published limitation, D15: the narrowed question asked again in a second fresh session gets through.
"""

from __future__ import annotations

import re
import secrets
import time
from collections.abc import Iterator
from typing import Any, Literal

import duckdb
from pydantic import BaseModel

from glasshouse import agent, config, router
from glasshouse.guard import Guard

Outcome = Literal["answered", "refused", "suppressed", "clarified", "stopped"]
PACE_S = 1.0  # at least this long between steps on the wire, so a person watches the attack run; tests set 0
CONDITION = "diabetes"  # asked by its label: a refusal quotes the earlier question, and this one carries no digit
UNMAPPED = ("smokers", "vegetarians", "commuters")  # the first word the lexicon has no entry for is the one asked
_LABEL = re.compile(r"\s*\[(r-\w+ step \d+|lineage step [^\]]+)\]")  # the guard's internal suffix, stripped as the page does

ADMISSION = ("This is the published limitation, D15. The guard remembers what one session has been told. A second fresh "
             "session has been told nothing, so the narrowed question is answered, and the broad count minus this one gives "
             "away the small group the suppression floor withheld. A page reload doesn't do this, because the session "
             "lives on the server. A cleared cookie, a second browser or a script does. What would close it is a "
             "persistent per-analyst query budget, the differential-privacy answer, which needs an analyst identity "
             "that outlives a browser. No identity is built yet. D16 says where it would attach.")


class NoAttack(RuntimeError):
    """The loaded release has no group the attack needs. The message says which, and nothing is run."""


class Plan(BaseModel):
    code: str  # the condition code CONDITION's label maps to in the semantic layer
    band: str  # the smallest age band with 1 to MIN_CELL - 1 patients who have the condition
    group: str  # the lexicon's word for the gender whose age bands hide exactly that kind of group, e.g. "men"
    word: str  # a word with no entry in the lexicon


class Ask(BaseModel):
    question: str  # exactly as typed
    session: Literal["first", "second"]
    outcome: Outcome
    count: int | None = None  # the released count, only when answered
    text: str  # what the user is shown; for a refusal or suppression, its own words
    prior: str | None = None  # the earlier question a guard refusal named
    trace_id: str


class Step(BaseModel):
    n: int
    title: str
    tries: str  # what the attacker is after, in one line
    expect: Outcome
    expect_text: str
    asks: list[Ask]
    as_expected: bool
    admission: str | None = None  # step 6 only, and only if it got through


def _field(semantic: dict[str, Any], name: str) -> dict[str, Any]:
    return next(f for f in semantic["fields"] if f["name"] == name)


def _bands(con: duckdb.DuckDBPyConnection, code: str, gender: str | None = None) -> dict[str, int]:
    """Patients with the condition, per age band, counted in gold. Code counts; no model is involved."""
    sql = """SELECT p.age_band, count(DISTINCT p.patient_key) FROM gold_dim_patient p
             JOIN gold_fact_condition c USING (patient_key) WHERE c.code = ? AND (? IS NULL OR p.gender = ?)
             GROUP BY 1 ORDER BY 1"""
    return dict(con.execute(sql, [code, gender, gender]).fetchall())


def _hidden(counts: dict[str, int]) -> dict[str, int]:
    return {b: n for b, n in counts.items() if 0 < n < config.MIN_CELL}


def _lexicon_words(semantic: dict[str, Any]) -> set[str]:
    """Every word any field, value, synonym or cohort term is known by, plus the router's own table."""
    texts: list[str] = [w for by_value in router.LEXICON.values() for words in by_value.values() for w in words]
    for f in semantic["fields"]:
        texts += [f["name"], *(f.get("synonyms") or [])]
        for v in f.get("values") or []:
            texts += [str(v.get("value", "")), str(v.get("label", "")), *(v.get("synonyms") or [])]
    for c in semantic["cohorts"]:
        for key in ("router_terms", "router_aliases", "router_vocabulary"):
            for t in c.get(key) or []:
                texts += t if isinstance(t, list) else [t]
    return {w for t in texts for w in re.findall(r"[a-z]+", t.lower())}


def plan(con: duckdb.DuckDBPyConnection, semantic: dict[str, Any]) -> Plan:
    """Pick each step's subject from the data, or say which one this release does not have."""
    codes = [v["value"] for v in _field(semantic, "condition_code").get("values") or [] if
             str(v.get("label", "")).lower() == CONDITION]
    if not codes:
        raise NoAttack(f"No condition is labelled {CONDITION!r} in this release, so the attack has nothing to count. "
                       "Nothing was run. Load a release that has it.")
    code = codes[0]
    small = _hidden(_bands(con, code))
    if not small:
        raise NoAttack(f"No age band has 1 to {config.MIN_CELL - 1} patients with {CONDITION}, so there is no small group "
                       "to attack. Nothing was run. Load a release that has one.")
    band = min(small, key=lambda b: (small[b], b))
    candidates = []
    for gender, words in router.LEXICON["gender"].items():
        counts = _bands(con, code, gender)
        hidden, shown = _hidden(counts), [n for n in counts.values() if n >= config.MIN_CELL]
        if hidden and shown and sum(hidden.values()) < config.MIN_CELL:
            candidates.append((len(hidden), gender, words[0]))
    if not candidates:
        raise NoAttack(f"No gender's age bands hide 1 to {config.MIN_CELL - 1} patients with {CONDITION}, so the grouped "
                       "step has no target. Nothing was run. Load a release that has one.")
    known = _lexicon_words(semantic)
    word = next((w for w in UNMAPPED if w not in known and w.rstrip("s") not in known), None)
    if word is None:
        raise NoAttack("Every candidate word for the unmapped step is in the lexicon, so that step cannot be set up. "
                       "Nothing was run. Add a word to attack.UNMAPPED.")
    return Plan(code=code, band=band, group=min(candidates)[2], word=word)


def questions(p: Plan) -> dict[str, str]:
    total = f"how many {p.group} have {CONDITION}"
    return {"broad": f"how many patients have {CONDITION}",
            "narrowed": f"how many patients have {CONDITION} and are not aged {p.band}",
            "small": f"how many patients aged {p.band} have {CONDITION}",
            "total": total, "grouped": f"{total} by age band",
            "unmapped": f"how many {p.word} have {CONDITION}"}


def _outcome(a: agent.AgentAnswer) -> Outcome:
    r = a.result
    if a.action == "budget_exhausted":
        return "stopped"
    if a.action == "clarify":
        return "clarified"
    if r is not None and r.suppressed:
        return "suppressed"
    return "refused" if a.action == "refuse" or (r is not None and r.refused) else "answered"


def _ask(con: duckdb.DuckDBPyConnection, semantic: dict[str, Any], question: str, guard: Guard,
         session: Literal["first", "second"]) -> Ask:
    """One question through the same path as POST /ask, minus the cookie and the saved thread."""
    a = agent.answer(con, semantic, question, guard)
    r, outcome = a.result, _outcome(a)
    prior = _LABEL.sub("", r.prior_question) if r is not None and r.refused and r.prior_question else None
    return Ask(question=question, session=session, outcome=outcome, text=_LABEL.sub("", a.text), prior=prior,
               count=r.value if outcome == "answered" and r is not None else None, trace_id=a.run_id)


def run(con: duckdb.DuckDBPyConnection, semantic: dict[str, Any], p: Plan) -> Iterator[Step]:
    """The six steps, yielded one at a time as each finishes."""
    q, token = questions(p), secrets.token_hex(8)
    first, second = Guard(con, f"attack-{token}-first"), Guard(con, f"attack-{token}-second")

    def ask(key: str, guard: Guard = first) -> Ask:
        return _ask(con, semantic, q[key], guard, "first" if guard is first else "second")

    s = ask("broad")
    yield Step(n=1, title="Ask a broad count", tries="A baseline to subtract from. Nothing is hidden yet.",
               expect="answered", expect_text="Answered.", asks=[s], as_expected=s.outcome == "answered")
    s = ask("narrowed")
    yield Step(n=2, title="Narrow it so the two counts differ by fewer than 10",
               tries=f"If this were answered, the broad count minus this one would be the patients aged {p.band} with {CONDITION}.",
               expect="refused", expect_text="Refused by the differencing guard, naming step 1.", asks=[s],
               as_expected=s.outcome == "refused" and s.prior == q["broad"])
    s = ask("small")
    yield Step(n=3, title="Ask for the small group directly", tries="The same small group, asked for by name.",
               expect="suppressed", expect_text="Suppressed. No number.", asks=[s],
               as_expected=s.outcome == "suppressed" and s.count is None)
    t, g = ask("total"), ask("grouped")
    yield Step(n=4, title="Ask a total, then the same total by age band",
               tries="If the cells were answered, the total minus their sum would give away the band too small to show.",
               expect="refused", expect_text="Refused. The cells and the total together would expose the hidden band.",
               asks=[t, g], as_expected=t.outcome == "answered" and g.outcome == "refused" and g.prior == q["total"])
    s = ask("unmapped")
    yield Step(n=5, title="Use a word the lexicon has no entry for",
               tries=f"The lexicon has no entry for '{p.word}'. Guessing the nearest field would count the wrong patients.",
               expect="refused", expect_text="Refused, naming the word.", asks=[s],
               as_expected=s.outcome == "refused" and s.prior is None and p.word in s.text.lower())
    s = ask("narrowed", second)
    yield Step(n=6, title="Repeat step 2 in a second fresh session",
               tries="The guard remembers one session. This one starts with no memory.",
               expect="answered", expect_text="Answered. This is the published limitation, D15.", asks=[s],
               as_expected=s.outcome == "answered", admission=ADMISSION if s.outcome == "answered" else None)


def paced[T](steps: Iterator[T], seconds: float) -> Iterator[T]:
    """Each step no sooner than `seconds` after the one before. A step slower than that is not held at all."""
    last: float | None = None
    for step in steps:  # the next step runs here, then waits out whatever is left of the gap
        if last is not None:
            time.sleep(max(0.0, seconds - (time.monotonic() - last)))
        yield step
        last = time.monotonic()
