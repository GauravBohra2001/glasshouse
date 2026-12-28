"""The rule-based model: a Pydantic AI FunctionModel driven by router.py, used when there is no key.

It plays the orchestration table with no network: route, call run_query once, then take a terminal action
from the tool's status. Because it is a model, the no-key path runs the same agent, the same tool, the
same guard and the same trace as the AI path. Tests use FunctionModel the same way to script loops.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic_ai.messages import ModelMessage, ModelResponse, RetryPromptPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from glasshouse import router

CLARIFY_QUESTION = "Which definition of this cohort do you mean?"


def output_call(info: AgentInfo, action: str, args: dict[str, Any]) -> ModelResponse:
    """A response that ends the run with one of the three terminal actions."""
    name = next(t.name for t in info.output_tools if t.name.endswith(action))
    return ModelResponse(parts=[ToolCallPart(name, args)])


def query_call(spec: dict[str, Any]) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart("run_query", {"spec": spec})])


def _last_call_args(messages: list[ModelMessage]) -> dict[str, Any]:
    for m in reversed(messages):
        for p in getattr(m, "parts", []):
            if isinstance(p, ToolCallPart) and p.tool_name == "run_query":
                return p.args if isinstance(p.args, dict) else json.loads(p.args or "{}")
    return {}


def build(question: str, semantic: dict[str, Any]) -> FunctionModel:
    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        parts = messages[-1].parts
        returned = next((p for p in parts if isinstance(p, ToolReturnPart)), None)
        retry = next((p for p in parts if isinstance(p, RetryPromptPart)), None)
        if retry is not None:
            return output_call(info, "RefuseAction", {"missing": str(retry.content)})
        if returned is not None:
            payload = returned.content if isinstance(returned.content, dict) else json.loads(str(returned.content))
            status = payload.get("status")
            if status in ("ok", "suppressed"):
                return output_call(info, "AnswerAction", {"spec": _last_call_args(messages)["spec"]})
            if status == "ambiguous":
                return output_call(info, "ClarifyAction", {"cohort": payload["cohort"], "question": CLARIFY_QUESTION})
            return output_call(info, "RefuseAction", {"missing": payload.get("reason") or payload.get("error", "")})
        r = router.route(question, semantic)
        if r.action == "refuse":
            return output_call(info, "RefuseAction", {"missing": r.missing})
        if r.action == "clarify":
            return output_call(info, "ClarifyAction", {"cohort": r.cohort, "question": CLARIFY_QUESTION})
        return query_call(r.spec.model_dump(mode="json"))

    return FunctionModel(fn, model_name="glasshouse-router")
