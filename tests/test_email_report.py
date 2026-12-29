import datetime as dt

from pipeline import config
from pipeline import email_report as er
from tests.test_daily_report import page

UTC = dt.timezone.utc


def fake(monkeypatch, runs=(), replies=0):
    monkeypatch.setattr(er.notion, "query", lambda db, f=None: list(runs) if db == config.RUNS_DB else [page()] * replies)


def test_day_is_reported_once_new_york_has_closed():
    assert er.last_closed_day(dt.datetime(2026, 12, 29, 21, 0, tzinfo=UTC)) == dt.date(2026, 12, 28)
    assert er.last_closed_day(dt.datetime(2026, 12, 29, 22, 5, tzinfo=UTC)) == dt.date(2026, 12, 29)
    assert er.last_closed_day(dt.datetime(2027, 1, 3, 12, 0, tzinfo=UTC)) == dt.date(2026, 12, 31)    # holiday, weekend
    assert er.last_closed_day(dt.datetime(2026, 12, 28, 12, 0, tzinfo=UTC)) is None


def test_report_text(monkeypatch):
    fake(monkeypatch, [page(Run="Send uk 2026-12-31", Done=3, Notes="UK: 3 first emails, 0 follow-ups (up"),
                       page(Run="Send uk 2026-12-31", Done=5, Notes="UK: 3 first emails, 2 follow-ups (up"),
                       page(Run="Send na 2026-12-31", Done=12, Notes="NA: 12 first emails, 0 follow-ups (up"),
                       page(Run="Reply check 2026-12-31 04:13", Done=0, Notes="Bounced: 2.")], replies=1)
    assert er.build(dt.date(2026, 12, 31)) == (
        "20 emails sent, Thu 31 Dec",
        "UK 8\nUS and Canada 12\n2 of them were follow-ups\n2 addresses didn't work\n1 reply")


def test_day_without_emails_says_why(monkeypatch):
    fake(monkeypatch)
    assert er.build(dt.date(2026, 12, 29)) == ("No emails went out, Tue 29 Dec", "The sending didn't start.\nNo replies yet")
    fake(monkeypatch, [page(Run="Send uae 2026-12-29", Done=0, Notes="EMAILS PAUSED: too many bounced (8% of 25 in 7 days).")])
    assert er.build(dt.date(2026, 12, 29))[1].startswith("Stopped to protect the account")
