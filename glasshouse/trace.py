"""The execution record of every agent run: what ran, never model-written narration.

One row per step: each run_query call, each clarify count, the terminal action, any budget stop or
fallback. A protected number never enters a row: released_value and released_cells are written only for
counts that passed suppression and the guard, and no symmetric-difference size exists to be written.
"""

from __future__ import annotations

import json
import logging
import secrets
from datetime import UTC, datetime
from typing import Any

import duckdb

log = logging.getLogger(__name__)

COLUMNS = ["run_id", "step", "logged_at", "session_id", "question", "kind", "tool", "source", "spec_json", "sql",
           "rows_returned", "suppression", "guard", "guard_prior_question", "released_value", "released_cells",
           "terminal_action", "detail", "agent_version"]


def create(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS trace (
        run_id VARCHAR, step INTEGER, logged_at TIMESTAMP, session_id VARCHAR, question VARCHAR,
        kind VARCHAR,              -- query | clarify_count | terminal | budget | fallback
        tool VARCHAR, source VARCHAR, spec_json VARCHAR, sql VARCHAR, rows_returned INTEGER,
        suppression VARCHAR,       -- passed | suppressed
        guard VARCHAR,             -- allowed | refused | not_reached
        guard_prior_question VARCHAR,
        released_value BIGINT,     -- only a count that passed both gates
        released_cells VARCHAR,    -- JSON, only cells that passed both gates
        terminal_action VARCHAR,   -- answer | clarify | refuse | budget_exhausted
        detail VARCHAR, agent_version VARCHAR)""")


class Recorder:
    """Writes the steps of one run. step numbers start at 1 and never repeat within a run."""

    def __init__(self, con: duckdb.DuckDBPyConnection, session_id: str, question: str, agent_version: str) -> None:
        create(con)
        self.con, self.session_id, self.question, self.agent_version = con, session_id, question, agent_version
        self.run_id = "r-" + secrets.token_hex(6)
        self.step = 0

    def write(self, kind: str, **fields: Any) -> int:
        self.step += 1
        row = {c: None for c in COLUMNS} | {
            "run_id": self.run_id, "step": self.step, "logged_at": datetime.now(UTC).replace(tzinfo=None),
            "session_id": self.session_id, "question": self.question, "kind": kind, "agent_version": self.agent_version,
        } | fields
        if row["released_cells"] is not None and not isinstance(row["released_cells"], str):
            row["released_cells"] = json.dumps(row["released_cells"], default=str)
        self.con.execute(f"INSERT INTO trace ({', '.join(COLUMNS)}) VALUES ({', '.join('?' for _ in COLUMNS)})",
                         [row[c] for c in COLUMNS])
        return self.step


def fetch(con: duckdb.DuckDBPyConnection, run_id: str) -> list[dict[str, Any]]:
    create(con)
    rel = con.execute(f"SELECT {', '.join(COLUMNS)} FROM trace WHERE run_id = ? ORDER BY step", [run_id])
    return [dict(zip(COLUMNS, r, strict=True)) for r in rel.fetchall()]
