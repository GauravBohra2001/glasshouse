"""Calendar dates are the dates as written, whatever time zone the session or machine is in."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from conftest import MINI, pid

from glasshouse import bronze, silver
from glasshouse.db import connect


def test_connect_pins_utc() -> None:
    assert connect().execute("SELECT current_setting('TimeZone')").fetchone()[0] == "UTC"


@pytest.mark.parametrize("zone", ["America/New_York", "Asia/Tokyo", "UTC"])
def test_silver_dates_ignore_session_zone(zone: str) -> None:
    """P1's HbA1c is 2010-03-02T02:00:00Z: 2010-03-01 in New York. Silver must say 2010-03-02.
    This fails if silver derives dates through TIMESTAMPTZ, even with connect() pinning UTC removed."""
    con = connect()
    con.execute(f"SET TimeZone = '{zone}'")
    at = datetime.now(UTC).replace(tzinfo=None)
    bronze.create_run_log(con)
    bronze.ingest(con, MINI, "T", at)
    silver.build(con, "T", at.date(), at)
    obs_date, obs_ts = con.execute(
        "SELECT o.obs_date, o.obs_ts FROM silver_observations o JOIN silver_patients p USING (patient_sk) "
        "WHERE p.src_patient_id = ? AND o.code = '4548-4'", [pid(1)]).fetchone()
    assert obs_date == date(2010, 3, 2)
    assert obs_ts == datetime(2010, 3, 2, 2, 0, 0)
