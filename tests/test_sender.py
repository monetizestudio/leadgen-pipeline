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
            "next": "", "last_touch": "", "region": "uae", "contacted": "", "score": 7}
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


def test_dead_rules():
    today = dt.date(2026, 12, 19)
    assert ws.is_dead(lead(status="Contacted", touches=1, contacted="2026-12-05"), today)          # 14 days, no FU
    assert not ws.is_dead(lead(status="Contacted", touches=1, contacted="2026-12-07"), today)
    assert ws.is_dead(lead(status="Contacted", touches=2, last_touch="2026-12-12"), today)         # 7 days after FU
    assert not ws.is_dead(lead(status="Contacted", touches=2, last_touch="2026-12-13"), today)
    assert not ws.is_dead(lead(status="Replied", touches=1, contacted="2026-11-01"), today)
    assert not ws.is_dead(lead(id="x", status="Contacted", touches=1, contacted="2026-12-05"), today, ["x"])


def test_new_leads_only_mon_wed_fri_10_per_region_best_score_first():
    wed = dt.datetime(2026, 12, 9, 6, 0, tzinfo=dt.timezone.utc)       # Wednesday 10:00 Dubai
    lo, hi = lead(id="lo", score=6), lead(id="hi", score=9)
    assert ws.next_job([lo, hi], {}, wed)[1]["id"] == "hi"
    full = {"new": {"2026-12-09": {"uae": ws.NEW_PER_REGION}}}
    assert ws.next_job([lo], full, wed) is None
    assert ws.next_job([lead(region="uk")], {}, wed) is None           # London still asleep
    for day in (8, 10, 13):                                            # Tuesday, Thursday, Sunday: nothing
        assert ws.next_job([lo], {}, wed.replace(day=day)) is None
    sat = wed.replace(day=12)
    assert ws.next_job([lo], {}, sat) is None                          # Saturday: no new leads


def test_saturday_50_followups_one_each_best_score_first():
    sat = dt.datetime(2026, 12, 12, 6, 0, tzinfo=dt.timezone.utc)      # Saturday 10:00 Dubai
    leads = [lead(id=f"c{i}", status="Contacted", touches=1, score=i % 10, contacted="2026-12-07")
             for i in range(80)]
    leads.append(lead(id="fri", status="Contacted", touches=1, score=10, contacted="2026-12-11"))   # too fresh
    leads.append(lead(id="done", status="Contacted", touches=2, score=10, contacted="2026-12-02",
                      last_touch="2026-12-10"))                                                       # had its one
    st = {}
    job = ws.next_job(leads, st, sat)
    assert job[0] == "followup" and job[2] == 1 and job[1]["score"] == 9
    pick = st["fu_pick"]["2026-12-12"]
    assert len(pick) == ws.FOLLOWUP_CAP and "fri" not in pick and "done" not in pick
    assert all(next(l for l in leads if l["id"] == i)["score"] >= 3 for i in pick)
    # a Saturday follow-up that isn't in the pick never goes out
    other = [l for l in leads if l["id"] not in pick and l["id"].startswith("c")]
    assert ws.next_job(other, st, sat) is None


def test_tuesday_is_a_followup_day_too():
    tue = dt.datetime(2026, 12, 15, 6, 0, tzinfo=dt.timezone.utc)      # Tuesday 10:00 Dubai
    fri_lead = lead(id="f", status="Contacted", touches=1, contacted="2026-12-11")
    mon_lead = lead(id="m", status="Contacted", touches=1, contacted="2026-12-14")    # 1 day old: waits for Sat
    st = {}
    assert ws.next_job([fri_lead, mon_lead, lead(id="q")], st, tue)[1]["id"] == "f"
    assert st["fu_pick"]["2026-12-15"] == ["f"]
    assert ws.followup_pick([], {}, dt.date(2026, 12, 15)) == []
    assert ws.FOLLOWUP_DAYS == {1, 5} and ws.FOLLOWUP_CAP == 50


def test_old_first_message_is_rebuilt_short_with_question():
    old = ("Hi Sara, Azeem here from Monetize Studio. Came across Arc Co. Ltd. Your marble kitchen in JBR looks "
           "great. We make project/property videos and run Meta ads for interior design businesses. Would you like "
           "an audit of how you could win more enquiries online? Just reply yes. (Not for you? Reply stop and I "
           "won't message again.)")
    msg = ws.first_message(lead(business="Arc Co. Ltd", first_name="Sara", message=old))
    assert msg.startswith("Hi Sara, Azeem here") and "Your marble kitchen in JBR looks great." in msg
    assert msg.endswith("?") and "reply yes" not in msg.lower()
    assert ws.first_message(lead(message="New style text?")) == "New style text?"


def test_followup_text_and_auto_greeting():
    txt = ws.render(ws.FOLLOWUP[1], lead())
    assert "Hi there" in txt and "Arc" in txt and txt.endswith("?") and "{" not in txt
    assert ws.is_auto_reply(["Thank you for contacting Arc Interiors! We will get back to you shortly."])
    assert not ws.is_auto_reply(["Yes please, send details"])
    assert not ws.is_auto_reply(["Thanks for contacting us", "Can you share your portfolio?"])
