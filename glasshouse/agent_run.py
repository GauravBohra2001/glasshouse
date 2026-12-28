"""One agent run, end to end: sanitize, pick the model, run the bounded loop, take the terminal action,
render the reply from query results, and trace every step under one run_id.
"""

from __future__ import annotations

import logging
from typing import Any

import duckdb
import openai
from pydantic_ai.exceptions import ModelAPIError, RunTimedOut, UnexpectedModelBehavior, UsageLimitExceeded
from pydantic_ai.models import Model

from glasshouse import config, disclosure, fallback_model, llm, query
from glasshouse.agent import (
    AGENT,
    NOTES,
    SPEC,
    AgentAnswer,
    AnswerAction,
    BudgetExhausted,
    ClarifyAction,
    Deps,
    RefuseAction,
    execute,
    sanitize,
    sanitize_parts,
)
from glasshouse.guard import Guard
from glasshouse.query import QueryResult
from glasshouse.trace import Recorder

log = logging.getLogger(__name__)


def _render(r: QueryResult) -> str:
    if r.refused or r.suppressed:
        return r.reason or ""
    if r.cells:
        return "\n".join(f"{c.group}: {c.value:,}" if c.value is not None
                         else f"{c.group}: suppressed (fewer than {config.MIN_CELL})" for c in r.cells)
    return f"{r.value:,} patients."


def _finish(d: Deps, out: AnswerAction | ClarifyAction | RefuseAction, source: str, note: str) -> AgentAnswer:
    base: dict[str, Any] = {"run_id": d.trace.run_id, "session_id": d.guard.session_id, "question": d.question,
                            "source": source, "note": note}
    blocked = next((r for r in d.executed.values() if r.refused), None)
    if isinstance(out, RefuseAction) and blocked is not None:  # the guard's own words, never the model's paraphrase
        d.trace.write("terminal", source=source, terminal_action="refuse", detail=blocked.reason)
        return AgentAnswer(**base, action="refuse", chosen_action="refuse", text=blocked.reason or "", result=blocked)
    if isinstance(out, RefuseAction):
        text = out.missing.strip()
        if not text.endswith("."):  # a bare phrase from the model: say what it is and what does exist
            names = ", ".join(sorted(f["name"] for f in d.semantic["fields"]))
            text = f"Not available: {text}. Fields that exist: {names}."
        d.trace.write("terminal", source=source, terminal_action="refuse", detail=text)
        return AgentAnswer(**base, action="refuse", chosen_action="refuse", text=text)
    if isinstance(out, ClarifyAction):
        return disclosure.disclose(d, out.cohort, out.question, base)
    r = execute(d, out.spec, "query")
    if isinstance(r, str):
        d.trace.write("terminal", source=source, terminal_action="refuse", detail=r)
        return AgentAnswer(**base, action="refuse", chosen_action="answer", text=r, spec=out.spec)
    action = "refuse" if r.refused else "answer"
    d.trace.write("terminal", source=source, terminal_action=action, spec_json=out.spec.model_dump_json(),
                  released_value=r.value if action == "answer" and not r.suppressed else None)
    return AgentAnswer(**base, action=action, chosen_action="answer", text=_render(r), spec=out.spec, result=r,
                       agent_note=out.note)


def _budget(d: Deps, which: str, source: str, note: str) -> AgentAnswer:
    d.trace.write("budget", source=source, terminal_action="budget_exhausted", detail=which)
    text = f"Stopped: the agent reached its {which} budget before a terminal action. Ask a narrower question."
    return AgentAnswer(run_id=d.trace.run_id, session_id=d.guard.session_id, question=d.question,
                       action="budget_exhausted", source=source, note=note, text=text)


def _loop(d: Deps, model: Model, source: str, note: str) -> AgentAnswer:
    b = SPEC.orchestration.budget
    d.source = source
    out = llm.run(AGENT, model, f"<question>{d.question}</question>", d, tokens=b.tokens, seconds=b.seconds,
                  request_limit=b.iterations + 3).output
    return _finish(d, out, source, note)


def answer(con: duckdb.DuckDBPyConnection, semantic: dict[str, Any], question: str, guard: Guard,
           model: Model | None = None, exclude_verified: str | None = None) -> AgentAnswer:
    """Answer one question. model overrides the choice (tests script loops with FunctionModel)."""
    clean, sanitized = sanitize(question)
    rec = Recorder(con, guard.session_id, question, SPEC.instructions_version)
    d = Deps(con=con, semantic=semantic, guard=guard, trace=rec, question=clean, source="fallback",
             exclude_verified=exclude_verified)
    if model is None and llm.configured():
        model, source, note = llm.azure_model(), "ai", f"Written by {llm.deployment()} on Azure OpenAI."
    elif model is None:
        model, source, note = fallback_model.build(clean, semantic), "fallback", NOTES["no_key"]
    else:
        source, note = "ai", f"Written by {llm.deployment() or 'a scripted model'} on Azure OpenAI."
    fallback_note = None
    try:
        result = _loop(d, model, source, note)
    except BudgetExhausted as e:
        result = _budget(d, e.which, source, note)
    except RunTimedOut:
        result = _budget(d, "seconds", source, note)
    except UsageLimitExceeded as e:
        result = _budget(d, "tokens" if "token" in str(e) else "requests", source, note)
    except UnexpectedModelBehavior as e:
        fallback_note = NOTES["unknown_field"] if d.unknown_field else NOTES["not_json" if "json" in str(e).lower() else "schema"]
    except (ModelAPIError, openai.OpenAIError):
        fallback_note = NOTES["error"]
    if fallback_note is not None:
        if source == "fallback":
            raise RuntimeError("The rule-based model failed, which should be impossible. See the trace.")
        log.warning("AI step failed (%s); falling back to the rule-based model", fallback_note)
        rec.write("fallback", source="fallback", detail=fallback_note)
        d.iterations = 0
        result = _loop(d, fallback_model.build(clean, semantic), "fallback", fallback_note)
    result.sanitized = sanitized
    result.asked, result.removed = question, sanitize_parts(question)[1]
    if result.action == "answer" and result.spec is not None:
        result.counted = query.counted(result.spec, semantic)
    return result
