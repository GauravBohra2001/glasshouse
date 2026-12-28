"""Server-side sessions: the differencing guard's memory and the visible thread survive a page reload.

The browser holds one opaque, HttpOnly cookie. The guard's log (guard_log) and the answers shown
(session_answers) are keyed by it. This closes the accidental path, a reload. It does not try to stop a
deliberate one, a cleared cookie or a second browser: that needs a persistent per-analyst query budget,
the differential-privacy answer, which is out of scope (docs/decisions.md D15).
"""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime
from typing import Any

import duckdb

COOKIE = "glasshouse_session"
MAX_AGE_S = 12 * 60 * 60
THREAD_SHOWN = 30


def new_id() -> str:
    return "s-" + secrets.token_hex(8)


def _create(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS session_answers (session_id VARCHAR, run_id VARCHAR, logged_at TIMESTAMP, "
                "answer_json VARCHAR)")


def save(con: duckdb.DuckDBPyConnection, session_id: str, answer: Any) -> None:
    """Keep what the user was shown. It holds only released numbers: the answer passed both gates."""
    _create(con)
    con.execute("INSERT INTO session_answers VALUES (?, ?, ?, ?)",
                [session_id, answer.run_id, datetime.now(UTC).replace(tzinfo=None), answer.model_dump_json()])


def thread(con: duckdb.DuckDBPyConnection, session_id: str) -> list[dict[str, Any]]:
    _create(con)
    rows = con.execute("SELECT answer_json FROM (SELECT * FROM session_answers WHERE session_id = ? "
                       "ORDER BY logged_at DESC LIMIT ?) ORDER BY logged_at", [session_id, THREAD_SHOWN]).fetchall()
    return [json.loads(r[0]) for r in rows]
