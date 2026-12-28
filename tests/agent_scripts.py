"""FunctionModel scripts that play the agent's side of a loop, for tests. No network."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models.function import AgentInfo, FunctionModel

from glasshouse.fallback_model import output_call, query_call

T2DM = {"field": "condition_code", "operator": "eq", "value": "44054006"}


def scripted(steps: list[Callable[[AgentInfo], ModelResponse]], sleep: float = 0.0) -> FunctionModel:
    """Each model turn plays the next step; the last step repeats."""
    calls = {"n": 0}

    def fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if sleep:
            time.sleep(sleep)
        step = steps[min(calls["n"], len(steps) - 1)]
        calls["n"] += 1
        return step(info)

    return FunctionModel(fn, model_name="scripted")


def query(*filters: dict[str, Any]) -> Callable[[AgentInfo], ModelResponse]:
    return lambda info: query_call({"filters": list(filters)})


def answer(*filters: dict[str, Any]) -> Callable[[AgentInfo], ModelResponse]:
    return lambda info: output_call(info, "AnswerAction", {"spec": {"filters": list(filters)}})


def answer_spec(spec: dict[str, Any]) -> Callable[[AgentInfo], ModelResponse]:
    return lambda info: output_call(info, "AnswerAction", {"spec": spec})


def refuse(missing: str) -> Callable[[AgentInfo], ModelResponse]:
    return lambda info: output_call(info, "RefuseAction", {"missing": missing})
