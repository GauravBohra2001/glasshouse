"""Differencing guard: query-set-overlap control, exact, per session.

Every answered query stores the patient_key set behind each released number. Before a new number is
released, its set is compared with every set already released in the session. If the symmetric
difference is above zero and below MIN_CELL, the two answers together would isolate fewer than
MIN_CELL people, so the new one is refused and the earlier question is named. Identical sets are
allowed: they reveal nothing new. With a few thousand patients this is exact, not approximate.

A grouped answer releases one more number than it shows: the sum of its cells. If a released count covers
the same patients and a few more, subtracting the sum gives a hidden group away. So the sum is compared
too, in either order, and a conflict refuses the whole answer. No further group is hidden (docs/decisions.md D11).

Limit: it compares two answers at a time. Arithmetic over three or more is not caught; see the one-pager.
"""

from __future__ import annotations

from datetime import UTC, datetime
from itertools import groupby

import duckdb

from glasshouse import config

REFUSED = ('Refused. This query differs from "{prior}" by fewer than {k} patients. '
           "Answering both would isolate them. Widen the filter or start a new session.")


Count = tuple[set[int], int]  # the patients a released number covers, and the number itself


def _counts(cells: list[set[int]]) -> list[Count]:
    """Every number one answer gives away: each cell, and for a grouped answer the sum of the cells."""
    each = [(c, len(c)) for c in cells]
    return each if len(cells) < 2 else [*each, (set().union(*cells), sum(map(len, cells)))]


def _sum_gap(a: Count, b: Count, k: int) -> bool:
    """True if one number covers all the other's patients and is larger by 1 to k - 1."""
    return (a[0] >= b[0] and 0 < a[1] - b[1] < k) or (b[0] >= a[0] and 0 < b[1] - a[1] < k)


class Guard:
    def __init__(self, con: duckdb.DuckDBPyConnection, session_id: str, min_cell: int = config.MIN_CELL) -> None:
        self.con, self.session_id, self.min_cell = con, session_id, min_cell
        con.execute("""CREATE TABLE IF NOT EXISTS guard_log (session_id VARCHAR, seq INTEGER, question VARCHAR,
                         cell INTEGER, patient_keys BIGINT[], logged_at TIMESTAMP)""")

    def _prior(self) -> list[tuple[str, list[set[int]]]]:
        """Each earlier answer in the session: its question and its released cells."""
        rows = self.con.execute("SELECT seq, question, patient_keys FROM guard_log WHERE session_id = ? ORDER BY seq, cell",
                                [self.session_id]).fetchall()
        return [(question, [set(r[2]) for r in answer]) for (_, question), answer in groupby(rows, key=lambda r: r[:2])]

    def check(self, released: list[set[int]]) -> str | None:
        """The earlier question that makes this answer unsafe, else None.

        Unsafe: a new set differs from an earlier one by 1 to MIN_CELL - 1 patients, or the numbers of the two
        answers, sums of cells included, subtract to that. Only the question is returned, never the size.
        """
        for question, cells in self._prior():
            if any(0 < len(new ^ old) < self.min_cell for new in released for old in cells):
                return question
            if any(_sum_gap(new, old, self.min_cell) for new in _counts(released) for old in _counts(cells)):
                return question
        return None

    def record(self, question: str, released: list[set[int]]) -> None:
        seq = self.con.execute("SELECT coalesce(max(seq), 0) + 1 FROM guard_log WHERE session_id = ?",
                               [self.session_id]).fetchone()[0]
        now = datetime.now(UTC).replace(tzinfo=None)
        self.con.executemany("INSERT INTO guard_log VALUES (?, ?, ?, ?, ?, ?)",
                             [[self.session_id, seq, question, i, sorted(keys), now] for i, keys in enumerate(released)])
