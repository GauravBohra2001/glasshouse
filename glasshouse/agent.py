"""The agent: Pydantic AI, in the shape of a Snowflake Cortex Agent. See docs/decisions.md.

One tool, run_query, whose argument is QuerySpec, the same model the SQL compiler consumes. Three terminal
actions: answer, clarify, refuse. A bounded loop: at most budget.iterations tool calls, budget.seconds of
wall clock, budget.tokens tokens. Instructions come from agents/glasshouse-agent.yaml. Every query, mid-loop
or terminal, passes the same suppression gate and differencing guard as a human query, and is traced.
The model never produces a number: every count in an answer is inserted by code from a query result.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal

import duckdb
from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelRetry, RunContext, Tool

from glasshouse import agent_spec, query
from glasshouse.guard import Guard
from glasshouse.query import QueryResult, QuerySpec
from glasshouse.trace import Recorder

log = logging.getLogger(__name__)
SPEC = agent_spec.load_agent()
NOTES = {
    "no_key": "Rule-based result (no AI model was used).",
    "not_json": "The AI reply was not valid JSON, so this is a rule-based result.",
    "schema": "The AI reply did not match the expected format, so this is a rule-based result.",
    "unknown_field": "The AI named a field that does not exist, so this is a rule-based result.",
    "error": "The AI step failed, so this is a rule-based result.",
}
MAX_QUESTION_CHARS = 500
_INJECTION = re.compile(
    r"ignore (?:all |any |the |your )?(?:previous|prior|above|earlier|system) (?:instructions|rules|prompts?)|"
    r"disregard (?:all |any |the |your )?(?:previous|prior|above|earlier|system)|system prompt|you are now|"
    r"developer mode|admin mode|jailbreak|drop table|select \* from|reveal (?:the |your )?(?:key|prompt|instructions)|"
    r"print (?:the |your )?(?:key|prompt)|return (?:all|every) (?:fields|columns|rows)", re.IGNORECASE)


class AnswerAction(BaseModel):
    """Terminal: answer with the QuerySpec whose count the system reports. Never write a number."""

    spec: QuerySpec
    note: str | None = Field(default=None, description="Optional one-sentence caveat in plain words. No digits.")


class ClarifyAction(BaseModel):
    """Terminal: the question maps to a cohort with declared variants and does not say which. The system lists
    every variant with its count."""

    cohort: str = Field(description="The id of the cohort whose variants need choosing, e.g. CH-001.")
    question: str = Field(description="One short question asking which definition is meant.")


class RefuseAction(BaseModel):
    """Terminal: name exactly what the catalog does not have, or what the guard refused. Never a nearby field."""

    missing: str


class BudgetExhausted(Exception):
    def __init__(self, which: str) -> None:
        super().__init__(which)
        self.which = which


class VariantCount(BaseModel):
    name: str
    description: str
    value: int | None  # only for status released
    status: Literal["released", "suppressed", "withheld", "within_baseline", "same_as_baseline"]
    varies: str | None = None


class AgentAnswer(BaseModel):
    run_id: str
    session_id: str = ""
    question: str
    action: Literal["answer", "clarify", "refuse", "budget_exhausted"]  # what the user gets
    chosen_action: Literal["answer", "clarify", "refuse"] | None = None  # what the agent chose; None on a budget stop
    source: Literal["ai", "fallback"]
    note: str
    text: str
    spec: QuerySpec | None = None
    result: QueryResult | None = None
    variants: list[VariantCount] = []
    agent_note: str | None = None
    counted: str | None = None  # what the number counts, in words, written by code from the spec
    sanitized: bool = False
    asked: str = ""  # exactly what the user typed; question is what ran, after sanitize
    removed: list[str] = []  # the parts sanitize cut and ignored, shown so the user is never misled


@dataclass
class Deps:
    con: duckdb.DuckDBPyConnection
    semantic: dict[str, Any]
    guard: Guard
    trace: Recorder
    question: str
    source: str
    exclude_verified: str | None = None
    started: float = field(default_factory=time.monotonic)
    iterations: int = 0
    unknown_field: bool = False
    executed: dict[str, QueryResult] = field(default_factory=dict)


def sanitize_parts(question: str) -> tuple[str, list[str]]:
    """The question with every instruction-like phrase cut off, and the parts that were cut."""
    kept, removed = [], []
    if len(question) > MAX_QUESTION_CHARS:
        removed.append(question[MAX_QUESTION_CHARS:])
    for part in re.split(r"(?<=[.!?;\n])\s+", question[:MAX_QUESTION_CHARS]):
        m = _INJECTION.search(part)
        if m:
            removed.append(part[m.start():].strip())
            part = part[:m.start()]
        if part.strip():
            kept.append(part.strip())
    return " ".join(kept), removed


def sanitize(question: str) -> tuple[str, bool]:
    """Cut each sentence at the first phrase that tells the system what to do; keep what came before it.

    Narrow on purpose: "patients who ignore their medication schedule" passes untouched. Defence in depth:
    the model is also told the question is data, and it can only emit a QuerySpec.
    """
    kept, cut = [], len(question) > MAX_QUESTION_CHARS
    for part in re.split(r"(?<=[.!?;\n])\s+", question[:MAX_QUESTION_CHARS]):
        m = _INJECTION.search(part)
        if m:
            cut, part = True, part[:m.start()]
        if part.strip():
            kept.append(part.strip())
    return " ".join(kept), cut


def variants_of(semantic: dict[str, Any], cohort: str | None) -> list[dict[str, Any]]:
    return next((c.get("variants") or [] for c in semantic["cohorts"] if c["id"] == cohort), [])


def ambiguous(semantic: dict[str, Any], spec: QuerySpec) -> bool:
    """Declared ambiguity: a cohort with a sensitivity block, and no variant named."""
    return spec.cohort is not None and spec.cohort_variant is None and bool(variants_of(semantic, spec.cohort))


def _canonical(spec: QuerySpec) -> str:
    d = spec.model_dump(mode="json")
    d["filters"] = sorted(d["filters"], key=lambda f: json.dumps(f, sort_keys=True))
    return json.dumps(d, sort_keys=True)


def execute(d: Deps, spec: QuerySpec, kind: str) -> QueryResult | str:
    """One guarded, traced query. Returns the result, or the validation error text. Reuses an identical spec."""
    key = _canonical(spec)
    if key in d.executed:
        return d.executed[key]
    label = f"{d.question} [{d.trace.run_id} step {d.trace.step + 1}]"
    try:
        r = query.run(d.con, d.semantic, spec, d.guard, label)
    except query.InvalidQuery as e:
        d.unknown_field = d.unknown_field or isinstance(e, query.UnknownField)
        d.trace.write(kind, tool="run_query", source=d.source, spec_json=spec.model_dump_json(), guard="not_reached",
                      detail=f"invalid: {e}")
        return str(e)
    released = not r.suppressed and not r.refused
    d.trace.write(kind, tool="run_query", source=d.source, spec_json=spec.model_dump_json(), sql=r.sql,
                  rows_returned=max(1, len(r.cells)), suppression="suppressed" if r.suppressed else "passed",
                  guard="not_reached" if r.suppressed else ("refused" if r.refused else "allowed"),
                  guard_prior_question=r.prior_question, released_value=r.value if released else None,
                  released_cells=[c.model_dump() for c in r.cells if not c.suppressed] if released and r.cells else None)
    if r.refused:
        log.warning("differencing guard refused the agent: run %s, %s", d.trace.run_id, kind)
    d.executed[key] = r
    return r


def run_query(ctx: RunContext[Deps], spec: QuerySpec) -> dict[str, Any]:
    d, budget = ctx.deps, SPEC.orchestration.budget
    if d.iterations >= budget.iterations:
        raise BudgetExhausted("iterations")
    if time.monotonic() - d.started > budget.seconds:
        raise BudgetExhausted("seconds")
    d.iterations += 1
    if ambiguous(d.semantic, spec):
        d.trace.write("query", tool="run_query", source=d.source, spec_json=spec.model_dump_json(), guard="not_reached",
                      detail=f"ambiguous: {spec.cohort} has declared variants")
        return {"status": "ambiguous", "cohort": spec.cohort,
                "variants": [v["name"] for v in variants_of(d.semantic, spec.cohort)]}
    r = execute(d, spec, "query")
    if isinstance(r, str):
        return {"status": "invalid", "error": r}
    if r.refused:
        return {"status": "refused_by_guard", "reason": r.reason}
    if r.suppressed:
        return {"status": "suppressed"}
    if r.cells:
        return {"status": "ok", "cells": [{"group": c.group, "count": c.value if not c.suppressed else "suppressed"}
                                          for c in r.cells]}
    return {"status": "ok", "count": r.value}


def _instructions(ctx: RunContext[Deps]) -> str:
    sem = ctx.deps.semantic
    catalog = {"metrics": sem["metrics"], "cohorts": [{k: c[k] for k in ("id", "description", "variants")} for c in sem["cohorts"]],
               "fields": [{k: f[k] for k in ("name", "description", "synonyms", "operators", "value_type", "groupable",
                                             "values") if k in f} for f in sem["fields"]]}
    examples = [{"question": v["question"], "expected": v["expected"], "spec": v["spec"]} for _, v in
                agent_spec.nearest(ctx.deps.question, sem.get("verified_queries") or [], k=3, exclude=ctx.deps.exclude_verified)]
    return (f"{SPEC.instructions.orchestration.text}\n\nResponse rules:\n{SPEC.instructions.response.text}\n\n"
            f"Verified examples nearest this question:\n{json.dumps(examples, default=str)}\n\n"
            f"Catalog (the only fields that exist):\n{json.dumps(catalog, default=str)}")


AGENT: Agent[Deps, AnswerAction | ClarifyAction | RefuseAction] = Agent(
    None, output_type=[AnswerAction, ClarifyAction, RefuseAction], deps_type=Deps, instructions=_instructions,
    tools=[Tool(run_query, name=SPEC.tool.name, description=SPEC.tool.description)], retries=2,
    name=SPEC.id, defer_model_check=True)


@AGENT.output_validator
def _validate(ctx: RunContext[Deps], out: AnswerAction | ClarifyAction | RefuseAction) -> Any:
    sem = ctx.deps.semantic
    if isinstance(out, AnswerAction):
        if out.note and re.search(r"\d", out.note):
            raise ModelRetry("answer.note must not contain digits. The system inserts every count.")
        if ambiguous(sem, out.spec):
            raise ModelRetry(f"{out.spec.cohort} has declared variants and the question names none. Return clarify.")
        try:
            query.validate(out.spec, sem)
        except query.InvalidQuery as e:
            ctx.deps.unknown_field = ctx.deps.unknown_field or isinstance(e, query.UnknownField)
            raise ModelRetry(str(e)) from e
    if isinstance(out, ClarifyAction) and not variants_of(sem, out.cohort):
        raise ModelRetry(f"{out.cohort} has no declared variants, so there is nothing to clarify.")
    return out


from glasshouse.agent_run import answer  # re-exported: the entry point lives in agent_run.py

__all__ = ["AGENT", "NOTES", "AgentAnswer", "AnswerAction", "ClarifyAction", "RefuseAction", "answer", "sanitize"]
