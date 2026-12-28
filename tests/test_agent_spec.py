"""The agent spec is code: its shape is tested like code."""

from __future__ import annotations

from glasshouse import agent_spec
from glasshouse.agent import AGENT


def test_two_separately_versioned_instruction_strings() -> None:
    spec = agent_spec.load_agent()
    i = spec.instructions
    assert i.orchestration.version >= 1 and i.response.version >= 1
    assert i.orchestration.text != i.response.text
    assert "| # | When | Do |" in i.orchestration.text  # a lookup table, not paragraphs
    assert len(i.sample_questions) >= 3


def test_one_tool_that_says_when_not_to_use_it() -> None:
    spec = agent_spec.load_agent()
    assert [t.name for t in spec.tools] == ["run_query"]
    assert "Do not use when:" in spec.tool.description
    assert list(AGENT._function_toolset.tools) == ["run_query"]


def test_budget_is_bounded() -> None:
    b = agent_spec.load_agent().orchestration.budget
    assert b.iterations == 3 and 0 < b.seconds <= 60 and 0 < b.tokens <= 50_000


def test_ten_to_twenty_verified_queries_with_unique_names() -> None:
    vs = agent_spec.load_verified().queries
    assert 10 <= len(vs) <= 20
    assert len({v.name for v in vs}) == len(vs)
    assert {v.expected for v in vs} >= {"answer", "clarify"}
