"""Offline checks for the laptop WhatsApp sender (no browser, no network)."""
import datetime as dt
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("wa_sender", Path(__file__).parent.parent / "sender" / "wa_sender.py")
ws = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ws)


def lead(**kw):
    base = {"id": "p1", "business": "Arc", "first_name": "", "niche": "Interior Design", "city": "Dubai",
            "country": "UAE", "status": "Queued", "touches": 0, "message": "Hi", "phone": "971501234567",
            "next": "", "last_touch": "", "region": "uae"}
    base.update(kw)
    return base


def test_gap_is_90_to_120_seconds():
    gaps = [ws.gap_seconds() for _ in range(500)]
    assert min(gaps) >= 90 and max(gaps) <= 120


def test_business_hours_per_region():
    # Thursday 4 Dec 2026 06:00 UTC = 10:00 Dubai (in), 06:00 London (out)
    now = dt.datetime(2026, 12, 4, 6, 0, tzinfo=dt.timezone.utc)
    assert ws.in_hours("uae", now) and not ws.in_hours("uk", now)
    sunday = dt.datetime(2026, 12, 6, 8, 0, tzinfo=dt.timezone.utc)
    assert not ws.in_hours("uae", sunday)


def test_followups_day_3_and_7_then_dead():
    today = dt.date(2026, 12, 10)
    assert ws.due_followup(lead(status="Contacted", touches=1, next="2026-12-10"), today) == 1
    assert ws.due_followup(lead(status="Contacted", touches=2, next="2026-12-09"), today) == 2
    assert ws.due_followup(lead(status="Contacted", touches=3, next="2026-12-10"), today) == "dead"
    assert ws.due_followup(lead(status="Contacted", touches=1, next="2026-12-11"), today) is None
    assert ws.due_followup(lead(status="Replied", touches=1, next="2026-12-01"), today) is None


def test_next_job_day_modes_and_100_cap():
    now = dt.datetime(2026, 12, 4, 6, 0, tzinfo=dt.timezone.utc)       # Dubai business hours, Karachi 4 Dec
    new = lead(id="n1")
    fu = lead(id="f1", status="Contacted", touches=1, next="2026-12-04")
    # a follow-up is due -> follow-up day: follow-ups only, no new leads all day
    st = {}
    assert ws.next_job([new, fu], st, now)[0] == "followup"
    assert ws.next_job([new], st, now) is None                         # follow-up day stays off for new leads
    # nothing due -> new-leads day, 25 per region
    assert ws.next_job([new], {}, now)[0] == "new"
    full = {"new": {"2026-12-04": {"uae": ws.NEW_PER_DAY}}}
    assert ws.next_job([new], full, now) is None
    assert ws.next_job([lead(region="uk")], {}, now) is None           # London still asleep
    # 100 messages sent today -> nothing more, whatever is due; Dead checks (no message) still run
    capped = {"sent": {"2026-12-04": ws.DAILY_CAP}}
    assert ws.next_job([new, fu], capped, now) is None
    dead = lead(id="d1", status="Contacted", touches=3, next="2026-12-04")
    assert ws.next_job([dead, fu], dict(capped), now)[0] == "dead"


def test_rhythm_is_3_new_3_fu1_3_fu2():
    """Simulated weeks: never over 100 a day, new leads never on a follow-up day."""
    leads, start, log = [], dt.date(2026, 12, 7), []
    for i in range(13):
        day = start + dt.timedelta(days=i)
        if day.weekday() == 6:
            continue
        st = {}
        mode = ws.day_mode(leads, st, day)
        if mode == "new":
            leads += [lead(id=f"{i}-{k}", status="Contacted", touches=1,
                           next=(day + dt.timedelta(days=3)).isoformat()) for k in range(100)]
            log.append("new")
        else:
            due = [l for l in leads if ws.due_followup(l, day) in (1, 2)][:ws.DAILY_CAP]
            log.append(f"fu{due[0]['touches']}")
            for l in due:
                l["next"] = (day + dt.timedelta(days=4 if l["touches"] == 1 else 3)).isoformat()
                l["touches"] += 1
    assert log[:9] == ["new"] * 3 + ["fu1"] * 3 + ["fu2"] * 3


def test_followup_text_and_auto_greeting():
    txt = ws.render(ws.FOLLOWUP[1], lead())
    assert "Hi there" in txt and "interior design" in txt and "Dubai" in txt and "{" not in txt
    assert ws.is_auto_reply(["Thank you for contacting Arc Interiors! We will get back to you shortly."])
    assert not ws.is_auto_reply(["Yes please, send details"])
    assert not ws.is_auto_reply(["Thanks for contacting us", "Can you share your portfolio?"])
