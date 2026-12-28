"""The agent spec (agents/glasshouse-agent.yaml) and the verified queries, loaded and validated.

The orchestration and response instructions are versioned strings in that file, never inline prose in
code. Tests read them like any other code.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, field_validator

from glasshouse import config
from glasshouse.query import QuerySpec

AGENT_FILE = config.REPO_ROOT / "agents" / "glasshouse-agent.yaml"
VERIFIED_FILE = config.REPO_ROOT / "agents" / "verified_queries.yaml"


class Budget(BaseModel):
    iterations: int
    seconds: float
    tokens: int


class Instruction(BaseModel):
    version: int
    text: str


class SampleQuestion(BaseModel):
    question: str


class Instructions(BaseModel):
    orchestration: Instruction
    response: Instruction
    sample_questions: list[SampleQuestion]

    @field_validator("orchestration")
    @classmethod
    def _is_a_table(cls, v: Instruction) -> Instruction:
        rows = [line for line in v.text.splitlines() if re.match(r"\|\s*\d+\s*\|", line)]
        if len(rows) < 5:
            raise ValueError("orchestration instructions must be a lookup table with numbered rows")
        return v


class ToolSpec(BaseModel):
    name: Literal["run_query"]
    description: str

    @field_validator("description")
    @classmethod
    def _says_when_not(cls, v: str) -> str:
        if "Use when:" not in v or "Do not use when:" not in v:
            raise ValueError("the tool description must say both when to use it and when not to")
        return v


class Orchestration(BaseModel):
    budget: Budget


class AgentSpec(BaseModel):
    id: str
    version: int
    models: dict[str, str]
    orchestration: Orchestration
    instructions: Instructions
    tools: list[ToolSpec]

    @field_validator("tools")
    @classmethod
    def _one_tool(cls, v: list[ToolSpec]) -> list[ToolSpec]:
        if len(v) != 1:
            raise ValueError("the agent has exactly one tool; see docs/decisions.md")
        return v

    @property
    def tool(self) -> ToolSpec:
        return self.tools[0]

    @property
    def instructions_version(self) -> str:
        i = self.instructions
        return f"agent v{self.version}, orchestration v{i.orchestration.version}, response v{i.response.version}"


class VerifiedQuery(BaseModel):
    name: str
    question: str
    expected: Literal["answer", "clarify", "refuse"]
    spec: QuerySpec
    onboarding: bool = False
    chip: str | None = None  # short label for the page, when the question is too long to be one


class VerifiedSet(BaseModel):
    verified_by: str
    verified_at: str
    queries: list[VerifiedQuery]


def load_agent(path: Path = AGENT_FILE) -> AgentSpec:
    return AgentSpec.model_validate(yaml.safe_load(path.read_text()))


def load_verified(path: Path = VERIFIED_FILE) -> VerifiedSet:
    vs = VerifiedSet.model_validate(yaml.safe_load(path.read_text()))
    if not 10 <= len(vs.queries) <= 20:
        raise ValueError(f"{path.name} must hold 10 to 20 verified queries, not {len(vs.queries)}.")
    return vs


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9.+-]+", text.lower()))


def similarity(a: str, b: str) -> float:
    """Mean of token Jaccard and character ratio, 0 to 1. Cheap and deterministic."""
    ta, tb = _tokens(a), _tokens(b)
    jaccard = len(ta & tb) / len(ta | tb) if ta | tb else 0.0
    return (jaccard + SequenceMatcher(None, a.lower(), b.lower()).ratio()) / 2


def nearest(question: str, verified: list[dict], k: int = 3, exclude: str | None = None) -> list[tuple[float, dict]]:
    """The k verified queries most similar to the question, best first."""
    scored = [(similarity(question, v["question"]), v) for v in verified if v["name"] != exclude]
    return sorted(scored, key=lambda t: -t[0])[:k]
