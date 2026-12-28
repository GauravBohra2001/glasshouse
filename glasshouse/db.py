"""The only place a DuckDB connection is opened."""

from __future__ import annotations

from pathlib import Path

import duckdb


def connect(path: Path | str = ":memory:") -> duckdb.DuckDBPyConnection:
    """Open a connection pinned to UTC.

    DuckDB otherwise uses the machine's zone, and a cast of '2003-04-27T03:01:56Z' to
    TIMESTAMPTZ then DATE gives 2003-04-26 in New York. That moved 16.4% of medication
    and 16.7% of observation rows to the previous day in the recon. Silver never casts
    through TIMESTAMPTZ, and this pin makes any accidental cast agree with CI.
    """
    con = duckdb.connect(str(path))
    con.execute("SET TimeZone = 'UTC'")
    return con
