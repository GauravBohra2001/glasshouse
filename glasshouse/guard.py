"""Differencing guard: query-set-overlap control, exact, per session.

Every answered query stores the patient_key set behind each released number. Before a new number is
released, its set is compared with every set already released in the session. If the symmetric
difference is above zero and below MIN_CELL, the two answers together would isolate fewer than
MIN_CELL people, so the new one is refused and the earlier question is named. Identical sets are
allowed: they reveal nothing new. With a few thousand patients this is exact, not approximate.

Limit: it compares pairs. Arithmetic over three or more answers is not caught; see the one-pager.
"""

from __future__ import annotations

from datetime import UTC, datetime

import duckdb

from glasshouse import config

REFUSED = ('Refused. This query differs from "{prior}" by fewer than {k} patients. '
           "Answering both would isolate them. Widen the filter or start a new session.")


class Guard:
    def __init__(self, con: duckdb.DuckDBPyConnection, session_id: str, min_cell: int = config.MIN_CELL) -> None:
        self.con, self.session_id, self.min_cell = con, session_id, min_cell
        con.execute("""CREATE TABLE IF NOT EXISTS guard_log (session_id VARCHAR, seq INTEGER, question VARCHAR,
                         cell INTEGER, patient_keys BIGINT[], logged_at TIMESTAMP)""")

    def _prior(self) -> list[tuple[str, set[int]]]:
        rows = self.con.execute("SELECT question, patient_keys FROM guard_log WHERE session_id = ? ORDER BY seq, cell",
                                [self.session_id]).fetchall()
        return [(q, set(keys)) for q, keys in rows]

    def check(self, released: list[set[int]]) -> str | None:
        """The earlier question if any new set differs from its set by 1 to MIN_CELL - 1 patients, else None.

        Only the question is returned, never the size of the difference.
        """
        for question, prior in self._prior():
            for new in released:
                if 0 < len(new ^ prior) < self.min_cell:
                    return question
        return None

    def record(self, question: str, released: list[set[int]]) -> None:
        seq = self.con.execute("SELECT coalesce(max(seq), 0) + 1 FROM guard_log WHERE session_id = ?",
                               [self.session_id]).fetchone()[0]
        now = datetime.now(UTC).replace(tzinfo=None)
        self.con.executemany("INSERT INTO guard_log VALUES (?, ?, ?, ?, ?, ?)",
                             [[self.session_id, seq, question, i, sorted(keys), now] for i, keys in enumerate(released)])
