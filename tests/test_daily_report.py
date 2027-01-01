import datetime as dt

from pipeline import config
from pipeline import daily_report as dr

DAY = dt.date(2026, 12, 29)


def page(phone="", **props):
    p = {"WhatsApp": {"type": "phone_number", "phone_number": phone}}
    for k, v in props.items():
        k = k.replace("_", " ")
        if isinstance(v, (int, float)):
            p[k] = {"type": "number", "number": v}
        elif k.startswith("Date") or k == "Last touch":
            p[k] = {"type": "date", "date": {"start": v}}
        elif k in ("Notes", "Run"):
            p[k] = {"type": "rich_text", "rich_text": [{"plain_text": v}]}
        else:
            p[k] = {"type": "select", "select": {"name": v}}
    return {"properties": p}


def fake_notion(monkeypatch, touched=(), replied=(), found=(), runs=(), due=(), emails=()):
    def query(db, f=None):
        s = str(f)
        if db == config.RUNS_DB:
            return list(runs)
        if "created_time" in s:
            return list(found)
        if "Next follow-up" in s:
            return list(due)
        if "Date replied" in s:
            return list(emails) if "'Email'" in s else list(replied)
        return list(touched)
    monkeypatch.setattr(dr.notion, "query", query)


def test_region_from_phone():
    assert dr.region("+971501234567") == "UAE" and dr.region("0300 1234567") == "Pakistan"
    assert dr.region("+447700900123") == "UK" and dr.region("", "Canada") == "US"


def test_report_text(monkeypatch):
    d, before = "2026-12-29", "2026-12-24"
    fake_notion(
        monkeypatch,
        touched=[page("+971501234567", Status="Contacted", Touches=1, Date_contacted=d, Last_touch=d),
                 page("+923001234567", Status="Contacted", Touches=2, Date_contacted=before, Last_touch=d),
                 page("+923001234568", Status="Replied", Touches=2, Date_contacted=before, Last_touch=d, Date_replied=d),
                 page("+971501234568", Status="Dead", Touches=0, Last_touch=d),
                 page("+971501234569", Status="Dead", Touches=4, Date_contacted=before, Last_touch=d)],
        replied=[page()], found=[page("+447700900123"), page("+447700900124", Source="Excel")],
        runs=[page(Channel="LinkedIn", Result="Done", Notes="Invites 15, new accepts 2, withdrawn 3, WhatsApp numbers 0. Pending invites 63 -> 25. Invites by country: US 6"),
              page(Channel="Directories send", Run="Send uk 2026-12-29", Done=7, Notes="UK"),
              page(Channel="Directories send", Run="Reply check 2026-12-29 10:00", Done=2, Notes="x"),
              page(Channel="Directories send", Run="Send na 2026-12-28", Done=5, Notes="NA"),
              page(Channel="WhatsApp", Result="Done", Notes="Sent 3. Waiting for Azeem: Ali, Shoe Co; Sana.")],
        emails=[page()], due=[page()] * 14)
    assert dr.build(DAY, private=True) == (
        "WhatsApp sent: 3 (Pakistan 2, UAE 1)\nFailed: 1 (UAE 1)\nReplies: 1\nNew leads found: 1 (UK 1)\n"
        "Emails sent: 12, 1 reply\nLinkedIn: 15 invites, 2 accepted\nWaiting for your reply: 2 (Ali, Shoe Co, Sana)\n\n"
        "Tomorrow: no WhatsApp")
    assert "Sana" not in dr.build(DAY) and "Waiting for your reply: 2" in dr.build(DAY)


def test_quiet_day(monkeypatch):
    fake_notion(monkeypatch, runs=[page(Channel="LinkedIn", Result="Failed", Notes="Invites 0. Reason: Chrome offline"),
                                   page(Channel="Directories find", Result="Failed", Notes="0/16")])
    assert dr.build(dt.date(2026, 12, 25)) == (
        "WhatsApp sent: 0\nReplies: 0\nNew leads found: 0 (the search failed)\n"
        "Emails sent: 0\nLinkedIn: didn't run, laptop was off\n\nTomorrow: no WhatsApp")


def test_search_that_ran_out_of_businesses_is_not_called_a_failure():
    from pipeline import find
    assert dr.search_note([page(Channel="Directories find", Result="Partial", Notes=find.RAN_DRY + ": add cities")]) \
        == " (no new businesses left to check)"


def test_plan():
    line = lambda d, due: dr.tomorrow_line(dt.date(2027, 1, d), due)  # noqa: E731
    assert line(2, 5) == line(5, 0) == line(7, 9) == line(9, 5) == "Tomorrow: 50 new people"
    assert line(4, 12) == line(6, 12) == line(8, 12) == "Tomorrow: 12 WhatsApp follow-ups"
    assert line(4, 500) == f"Tomorrow: {config.WA_FOLLOW_UPS_MAX} WhatsApp follow-ups"
    assert line(4, 0) == line(3, 12) == line(1, 12) == "Tomorrow: no WhatsApp"


def test_linkedin_days_off_have_no_line():
    saturday, sunday = dt.date(2027, 1, 2), dt.date(2027, 1, 3)
    assert dr.linkedin_line([], saturday) == "LinkedIn: didn't run" and dr.linkedin_line([], sunday) == ""
    two = [page(Channel="LinkedIn", Result="Done", Notes=f"Invites {n}, new accepts 2. Week total 70") for n in (35, 34)]
    assert dr.linkedin_line(two, saturday) == "LinkedIn: 69 invites, 4 accepted"


def test_start_times():
    at = lambda h, m=0: dt.datetime(2026, 12, 29, h, m, tzinfo=dr.HOME_TZ)  # noqa: E731
    assert dr.plan_start(at(10)) == (None, 0)
    assert dr.plan_start(at(17)) == (DAY, 4 * 3600)
    assert dr.plan_start(at(22)) == (DAY, 0)
    assert dr.plan_start(at(2)) == (dt.date(2026, 12, 28), 0)
