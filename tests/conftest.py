"""Shared fixtures. Tests only ever touch tests/fixtures/mini and pytest's tmp_path, never data/."""

from __future__ import annotations

from pathlib import Path

import pytest

from glasshouse import pipeline
from glasshouse.db import connect

MINI = Path(__file__).parent / "fixtures" / "mini"
KEY_A = b"test-key-A"


def pid(n: int) -> str:
    return f"aaaaaaaa-0000-0000-0000-{n:012d}"


@pytest.fixture(autouse=True)
def no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test ever calls a model: a blank key makes llm.configured() false, and load_dotenv never overrides it."""
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "")


@pytest.fixture(scope="session")
def mini_run(tmp_path_factory: pytest.TempPathFactory) -> tuple[pipeline.RunResult, Path]:
    db = tmp_path_factory.mktemp("mini") / "mini.duckdb"
    return pipeline.run(MINI, db, key=KEY_A), db


@pytest.fixture()
def mini_db(mini_run: tuple[pipeline.RunResult, Path]):
    con = connect(mini_run[1])
    yield con
    con.close()
