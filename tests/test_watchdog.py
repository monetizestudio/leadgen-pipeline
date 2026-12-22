import datetime as dt
from zoneinfo import ZoneInfo

from pipeline.watchdog import decide

PK = ZoneInfo("Asia/Karachi")


def at(h, m=17, day=22):
    return dt.datetime(2026, 12, day, h, m, tzinfo=PK)


def test_fresh_heartbeat_no_ping():
    assert decide(at(14, 0).isoformat(), "Sending", at(14, 17)) == ""


def test_stale_heartbeat_pings():
    msg = decide(at(13, 0).isoformat(), "Waiting for batch time", at(14, 17))
    assert "1 h 17 min" in msg and "run_hidden.vbs" in msg


def test_quiet_at_night_and_when_stopped_on_purpose():
    assert decide(at(1, 0).isoformat(), "Sending", at(3)) == ""
    assert decide(at(10, 0).isoformat(), "Stopped by you", at(15)) == ""


def test_long_outage_only_daily_reminder():
    beat = at(10, 0, day=21).isoformat()
    assert decide(beat, "Error", at(15)) == ""
    assert decide(beat, "Error", at(9)) != ""


def test_never_started():
    assert decide("", "", at(9)) != ""
    assert decide("", "", at(12)) == ""
