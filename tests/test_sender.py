"""Offline checks for the laptop WhatsApp sender (no browser, no network)."""
import datetime as dt
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("wa_sender", Path(__file__).parent.parent / "sender" / "wa_sender.py")
ws = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ws)

UTC = dt.timezone.utc


@pytest.fixture(autouse=True)
def _no_repo_test_json(tmp_path, monkeypatch):
    """Tests never read the live sender/test.json (it may hold a test-only mode)."""
    monkeypatch.setattr(ws, "HERE", tmp_path)


def lead(**kw):
    base = {"id": "p1", "business": "Arc", "first_name": "", "niche": "Interior Design", "city": "Dubai",
            "country": "UAE", "status": "Queued", "touches": 0, "message": "Hi there?", "phone": "971501234567",
            "next": "", "last_touch": "", "region": "uae", "contacted": "", "score": 7, "source": "Scraped"}
    base.update(kw)
    return base


def test_gap_is_90_to_120_seconds():
    gaps = [ws.gap_seconds() for _ in range(500)]
    assert min(gaps) >= 90 and max(gaps) <= 120


def test_region_from_phone_number():
    assert ws.region_of("971501234567") == "uae"
    assert ws.region_of("447700900123") == "uk"
    assert ws.region_of("12125550123") == "na"
    assert ws.region_of("61412345678") == "australia"
    assert ws.region_of("923099222667") == "pk"
    assert ws.region_of("4915112345678") == "other"


def test_pakistani_local_number_is_fixed():
    page = {"id": "x", "properties": {"WhatsApp": {"type": "phone_number", "phone_number": "0309 9222667"},
                                      "Status": {"type": "select", "select": {"name": "Queued"}}}}
    l = ws.lead_from_page(page)
    assert l["phone"] == "923099222667" and l["region"] == "pk" and l["source"] == "Scraped"


def test_one_sending_window_a_day_in_recipient_time():
    # Monday 21 Dec 2026. 06:00 UTC = 10:00 Dubai: not yet
    assert ws.batch_open("uae", dt.datetime(2026, 12, 21, 6, 0, tzinfo=UTC)) == 0
    assert ws.batch_open("uae", dt.datetime(2026, 12, 21, 6, 30, tzinfo=UTC)) == 1     # 10:30 Dubai
    assert ws.batch_open("uae", dt.datetime(2026, 12, 21, 17, 59, tzinfo=UTC)) == 1    # 21:59 Dubai: still open
    assert ws.batch_open("uae", dt.datetime(2026, 12, 21, 18, 0, tzinfo=UTC)) == 0     # 22:00 Dubai: closed
    assert ws.batch_open("uae", dt.datetime(2026, 12, 20, 7, 0, tzinfo=UTC)) == 0      # Sunday


def test_ramp_20_35_50():
    st = {"first_day": "2026-12-21"}
    assert ws.ramp_today({}, dt.date(2026, 12, 21)) == 20
    assert ws.ramp_today(st, dt.date(2026, 12, 27)) == 20
    assert ws.ramp_today(st, dt.date(2026, 12, 28)) == 35
    assert ws.ramp_today(st, dt.date(2027, 1, 4)) == 50
    assert ws.ramp_today(st, dt.date(2027, 3, 1)) == 50


def test_day_plan_shares_the_ramp_between_regions_with_leads():
    leads = ([lead(id=f"u{i}", region="uae") for i in range(30)] + [lead(id=f"k{i}", region="uk") for i in range(30)]
             + [lead(id=f"n{i}", region="na") for i in range(2)] + [lead(id="li", region="na", source="LinkedIn")])
    plan = ws.day_plan(leads, {}, dt.date(2026, 12, 21))
    assert sum(plan.values()) == 20 and plan["na"] == 2 and plan["uae"] + plan["uk"] == 18


def test_whole_day_target_from_1030_until_done():
    leads = [lead(id=f"u{i}", score=i % 10) for i in range(40)]
    t = dt.datetime(2026, 12, 21, 6, 40, tzinfo=UTC)            # 10:40 Dubai
    st = {}
    job = ws.next_job(leads, st, t)
    assert job[0] == "new" and job[1]["score"] == 9
    assert ws.new_allowed("uae", leads, st, t) == 20           # 20 today, only region, no rounds
    st["new"] = {"2026-12-21": {"uae": 20}}
    assert ws.next_job(leads, st, t) is None                   # target done for the day


def test_auto_greetings_and_away_messages_are_not_replies():
    for t in ("Thank you for contacting ABC Interiors! How can we help you today?",
              "We are closed on Mondays. We will get back to you whenever possible.",
              "Hi, we're not available right now, our team will reply soon."):
        assert ws.is_auto_reply([t]), t
    assert not ws.is_auto_reply(["Yes please send the ideas"])
    assert not ws.is_auto_reply(["We are closed on Mondays.", "But yes, send them!"])


def test_excel_and_referral_go_before_scraped_and_linkedin_is_not_capped():
    b1 = dt.datetime(2026, 12, 21, 6, 40, tzinfo=UTC)
    leads = [lead(id="s", score=10), lead(id="r", source="Referral"), lead(id="e", source="Excel", score=1)]
    assert ws.next_job(leads, {}, b1)[1]["id"] == "e"
    full = {"new": {"2026-12-21": {"uae": 99}}}
    li = lead(id="li", source="LinkedIn", message="")
    assert ws.next_job(leads + [li], full, b1)[1]["id"] == "li"
    assert ws.next_job(leads + [li], full, dt.datetime(2026, 12, 21, 6, 10, tzinfo=UTC))[1]["id"] == "li"  # 10:10


def test_followups_day_2_5_10_then_dead_day_14():
    t = lambda **k: lead(status="Contacted", contacted="2026-12-01", **k)  # noqa: E731
    assert ws.followup_due(t(touches=1), dt.date(2026, 12, 2)) == 0
    assert ws.followup_due(t(touches=1), dt.date(2026, 12, 3)) == 1
    assert ws.followup_due(t(touches=2), dt.date(2026, 12, 5)) == 0
    assert ws.followup_due(t(touches=2), dt.date(2026, 12, 6)) == 2
    assert ws.followup_due(t(touches=3), dt.date(2026, 12, 11)) == 3
    assert ws.followup_due(t(touches=3, last_touch="2026-12-11"), dt.date(2026, 12, 11)) == 0   # 1 a day max
    assert ws.followup_due(t(touches=4), dt.date(2026, 12, 20)) == 0
    assert not ws.is_dead(t(touches=4), dt.date(2026, 12, 14))
    assert ws.is_dead(t(touches=4), dt.date(2026, 12, 15))
    assert not ws.is_dead(t(touches=2), dt.date(2026, 12, 15))
    assert ws.is_dead(t(touches=1), dt.date(2026, 12, 22))                 # old-system lead, 21 days stale
    assert not ws.is_dead(lead(status="Replied", contacted="2026-11-01"), dt.date(2026, 12, 22))


def test_followups_beat_new_and_daily_max_holds():
    now = dt.datetime(2026, 12, 21, 6, 40, tzinfo=UTC)
    fu = lead(id="f", status="Contacted", touches=1, contacted="2026-12-19")
    assert ws.next_job([lead(id="q"), fu], {}, now)[0:3:2] == ("followup", 1)
    capped = {"sent_day": {"2026-12-21": 80}}
    assert ws.next_job([lead(id="q"), fu], capped, now) is None
    dead = lead(id="d", status="Contacted", touches=4, contacted="2026-12-01")
    assert ws.next_job([dead], capped, now) is None                       # kept for later offers, never marked Dead
    assert ws.next_job([fu], {"paused": True}, now) is None


def test_monthly_offer_for_past_clients(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "HERE", tmp_path)
    pc = lead(id="pc", status="Past client", source="Past client", phone="923001234567", region="pk",
              first_name="Ali", business="Ali Foods", last_touch="2026-12-03")
    jan2 = dt.datetime(2027, 1, 2, 7, 0, tzinfo=UTC)                     # Saturday 12:00 Karachi
    assert ws.next_job([pc], {}, jan2) is None                            # no offer written for January
    (tmp_path / "offers.json").write_text(json.dumps({"2027-01": "Hi {first_name}, 10 videos for X at {company}?"}))
    job = ws.next_job([pc], {}, jan2)
    assert job[0] == "offer" and ws.offer_text({}, pc, jan2) == "Hi Ali, 10 videos for X at Ali Foods?"
    assert ws.next_job([dict(pc, last_touch="2027-01-01")], {}, jan2) is None   # had it this month
    assert ws.next_job([pc], {}, jan2.replace(day=9)) is None                    # only 1st-7th


def test_reply_only_counts_after_our_first_message():
    history = [("in", "Hi Azeem, thanks for the shoot last year"), ("out", "Pleasure!")]
    ours = "Hi Ali, Azeem here from Monetize Studio. Hope all is well"
    snips = [ws.snippet(ours)]
    assert ws.new_incoming(history + [("out", ours)], snips) == []
    assert ws.new_incoming(history + [("out", ours), ("in", "Yes, call me")], snips) == ["Yes, call me"]
    # our message scrolled out of the loaded chat: only texts we hadn't seen before count
    known = [ws.snippet("Hi Azeem, thanks for the shoot last year")]
    assert ws.new_incoming([("in", "Hi Azeem, thanks for the shoot last year")], snips, known) == []
    assert ws.new_incoming([("in", "Interested")], snips, known) == ["Interested"]


def test_first_message_is_the_ideas_offer_azeem_picked():
    for src in ("Scraped", "Excel", "Referral"):
        msg = ws.first_message(lead(source=src, first_name="Saleem", business="Ahmed Traders", message="old text?"))
        assert msg == ("Hi Saleem, Azeem here from Monetize Studio. I can put together 3 short Instagram video "
                       "ideas for Ahmed Traders that could bring in more enquiries this month. Want me to send "
                       'them here? Just reply "yes".')
    assert ws.first_message(lead(source="LinkedIn", message="Personal one?")) == "Personal one?"
    li = ws.first_message(lead(source="LinkedIn", message="", first_name="Sam", business="Sam Homes"))
    assert li.startswith("Hi Sam") and "LinkedIn" in li and "Sam Homes" in li


def test_all_followup_texts_render_and_auto_greeting():
    for src, msgs in ws.FOLLOWUP.items():
        assert set(msgs) == {1, 2, 3}, src
        for n, m in msgs.items():
            out = ws.render(m, lead())
            assert "{" not in out and "  " not in out, (src, n)
    assert ws.render(ws.FOLLOWUP["Referral"][1], lead(business="")).count("your business") == 1
    assert ws.is_auto_reply(["Thank you for contacting Arc Interiors! We will get back to you shortly."])
    assert not ws.is_auto_reply(["Yes please, send details"])
    assert not ws.is_auto_reply(["Thanks for contacting us", "Can you share your portfolio?"])


def test_offers_file_is_valid_json():
    json.loads((Path(__file__).parent.parent / "sender" / "offers.json").read_text(encoding="utf-8"))


def test_daily_results_are_counted_per_source_and_kept_in_state():
    st = {}
    ws.bump(st, "new", lead(source="Excel"))
    ws.bump(st, "new", lead())
    ws.bump(st, "replies", lead(source="Referral"))
    ws.bump(st, "reply_on:2")
    day = next(iter(st["stats"]))
    note = ws.results_notes(st["stats"][day], "UAE 12, UK 30")
    assert note.startswith("New 2 (scraped 1, Excel 1). Follow-ups 0. Offers 0. Replies 1 (referral 1) [after: FU1 1].")
    assert note.endswith("Queued now: UAE 12, UK 30.")


def test_test_json_sends_listed_leads_right_away(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "HERE", tmp_path)
    night = dt.datetime(2026, 12, 21, 17, 10, tzinfo=UTC)              # 22:10 Karachi: outside send hours
    z = lead(id="z", phone="923240298315", region="pk", source="Excel")
    assert ws.next_job([z], {}, night) is None
    (tmp_path / "test.json").write_text(json.dumps({"until": "2026-12-21T23:30:00+05:00",
                                                     "phones": ["+923240298315"]}))
    assert ws.next_job([z], {}, night)[1]["id"] == "z"
    assert ws.next_job([z], {}, night.replace(hour=18, minute=40)) is None   # 23:40 Karachi: test over
    assert ws.next_job([z], {"paused": True}, night) is None


def test_repo_test_json_is_valid():
    t = json.loads((Path(__file__).parent.parent / "sender" / "test.json").read_text(encoding="utf-8"))
    dt.datetime.fromisoformat(t["until"])


def test_notion_switch_pause_and_new_per_day(monkeypatch):
    rows = {"results": [{"id": "ctl", "properties": {
        "Switch": {"type": "select", "select": {"name": "Pause"}},
        "New per day": {"type": "number", "number": 10}}}]}
    monkeypatch.setattr(ws, "notion", lambda *a, **k: rows)
    monkeypatch.setattr(ws, "ping", lambda *a, **k: None)
    state = {"plan": {"x": 1}}
    ws.read_control(state)
    assert state["panel_paused"] and state["limit"] == 10 and state["plan"] == {} and state["control_id"] == "ctl"
    now = dt.datetime(2026, 12, 21, 6, 40, tzinfo=UTC)
    fu = lead(id="f", status="Contacted", touches=1, contacted="2026-12-19")
    assert ws.next_job([fu], state, now) is None                               # paused: nothing goes out
    assert ws.status_label(state, [fu], now) == "Paused by you"
    assert ws.new_today(state, now.date()) == 10                                # cap below the ramp
    assert ws.new_today({"limit": 99}, now.date()) == 20                        # never above the ramp
    rows["results"][0]["properties"]["Switch"]["select"]["name"] = "Run"
    rows["results"][0]["properties"]["New per day"]["number"] = None
    ws.read_control(state)
    assert not state["panel_paused"] and state["limit"] is None
    assert ws.next_job([fu], state, now)[0] == "followup"


def test_control_panel_down_keeps_last_settings(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(ws, "notion", boom)
    state = {"panel_paused": True, "limit": 5}
    ws.read_control(state)
    assert state["panel_paused"] and state["limit"] == 5
    ws.write_status({"control_id": "ctl"}, [])                                  # must not raise


def test_status_row_has_every_field(monkeypatch):
    sent = {}
    monkeypatch.setattr(ws, "notion", lambda m, path, body=None: sent.update(body or {}) or {})
    state = {"control_id": "ctl", "last_sent": "x", "last_error": "y"}
    ws.write_status(state, [lead()])
    props = sent["properties"]
    for k in ("Heartbeat", "State", "Sent today", "Failed today", "Replies today", "Queue left", "Last message",
              "Last error", "Version", "Notes"):
        assert k in props
    assert props["Queue left"]["number"] == 1


def test_windows_helper_files_exist_with_crlf():
    folder = Path(__file__).parent.parent / "sender"
    for name in ws.HELPER_FILES + ws.HELPER_IF_MISSING + ["start_sender.bat"]:
        data = (folder / name).read_bytes()
        assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b""), name
    assert "sender_loop.bat" in (folder / "run_hidden.vbs").read_text()


class FakeWA:
    """Stands in for WhatsApp Web: records every message really sent."""
    def __init__(self, confirm=True):
        self.chat, self.sends, self.confirm = [], 0, confirm

    def open_chat(self, phone, text=""):
        return "ok"

    def messages(self):
        return list(self.chat)

    def wait_loaded(self):
        pass

    def send_open(self, text):
        self.sends += 1
        self.chat.append(("out", text + "\n11:49"))
        return self.confirm


def _quiet(monkeypatch, tmp_path):
    monkeypatch.setattr(ws, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(ws, "time", type("T", (), {"time": staticmethod(lambda: 1e9),
                                                    "sleep": staticmethod(lambda s: None)}))
    monkeypatch.setattr(ws, "ping", lambda *a, **k: None)
    monkeypatch.setattr(ws, "debug_row", lambda *a, **k: None)


def test_first_send_on_fresh_state_is_not_a_failure(monkeypatch, tmp_path):
    """22 Dec bug: remember_sent raised KeyError 'sent_day' on a fresh state -> sent message retried."""
    state = {}
    ws.remember_sent(state, lead(), "Hi there?")
    assert sum(state["sent_day"].values()) == 1


def test_never_sends_twice_even_if_notion_fails_after_sending(monkeypatch, tmp_path):
    _quiet(monkeypatch, tmp_path)
    wa, state, calls = FakeWA(), {}, []

    def flaky_update(lead_id, props):
        calls.append(props)
        if len(calls) == 1:
            raise RuntimeError("Notion down")
    monkeypatch.setattr(ws, "update", flaky_update)
    job = ("new", lead(source="Excel", region="pk", phone="923001234567"))
    try:
        ws.do_job(wa, job, state)
    except RuntimeError:
        pass
    assert wa.sends == 1 and ws.delivered(state, "p1", "new")
    assert ws.do_job(wa, job, state) is False          # retry: only Notion, no second WhatsApp message
    assert wa.sends == 1 and calls[-1]["Status"]["select"]["name"] == "Contacted"


def test_unconfirmed_send_that_did_go_out_counts_as_sent(monkeypatch, tmp_path):
    _quiet(monkeypatch, tmp_path)
    monkeypatch.setattr(ws, "update", lambda *a: None)
    wa, state = FakeWA(confirm=False), {}
    assert ws.do_job(wa, ("new", lead(source="Excel", region="pk", phone="923001234567")), state) is True
    assert wa.sends == 1 and not state.get("fails")


def test_message_already_in_chat_is_not_sent_again(monkeypatch, tmp_path):
    _quiet(monkeypatch, tmp_path)
    monkeypatch.setattr(ws, "update", lambda *a: None)
    l = lead(source="LinkedIn", region="pk", phone="923001234567", message="Hi Rizwan,   this is   Azeem?")
    wa = FakeWA()
    wa.chat.append(("out", "Hi Rizwan, this is Azeem?\n11:49 ✓✓"))
    ws.do_job(wa, ("new", l), {})
    assert wa.sends == 0


def test_every_job_kind_runs_end_to_end_once(monkeypatch, tmp_path):
    _quiet(monkeypatch, tmp_path)
    monkeypatch.setattr(ws, "update", lambda *a: None)
    monkeypatch.setattr(ws, "check_reply", lambda *a: False)
    monkeypatch.setattr(ws, "offer_text", lambda *a: "Hi, this month's offer?")
    state = {}
    jobs = [("new", lead(id="a")),
            ("followup", lead(id="b", status="Contacted", touches=1, contacted="2026-12-19"), 1),
            ("followup", lead(id="c", status="Contacted", touches=3, contacted="2026-12-10"), 3),
            ("offer", lead(id="d", status="Past client", source="Past client"))]
    for job in jobs:
        wa = FakeWA()
        assert ws.do_job(wa, job, state) is True and wa.sends == 1, job[0]
        assert ws.do_job(FakeWA(), job, state) is False                  # same job again: never re-sent
    assert sum(state["sent_day"].values()) == 4 and not state.get("fails")


def test_next_followup_date_in_notion_can_hold_a_followup():
    l = lead(status="Contacted", touches=1, contacted="2026-12-21", next="2026-12-26")
    assert ws.followup_due(l, dt.date(2026, 12, 24)) == 0
    assert ws.followup_due(l, dt.date(2026, 12, 26)) == 1


def test_business_that_is_just_the_persons_name_reads_naturally():
    assert ws.company_name(lead(first_name="Saleem", business="Saleem Ahmed")) == "your business"
    assert ws.company_name(lead(first_name="Ali", business="Ali Foods")) == "Ali Foods"
    assert ws.company_name(lead(first_name="Zeeshan", business="Makhani Estate")) == "Makhani Estate"


def test_azeem_typing_in_the_chat_stops_automatic_messages():
    sent = [ws.snippet("Hi Saleem, Azeem here from Monetize Studio. I can put together 3 ideas")]
    ours = ("out", "Hi Saleem, Azeem here from Monetize Studio. I can put together 3 ideas\n11:49")
    assert not ws.manual_out([ours], sent)
    assert ws.manual_out([ours, ("out", "Salam Saleem bhai, kal milte hain?")], sent)
    assert not ws.manual_out([("out", "old chat from months ago"), ours], sent)   # before our first: ignored
    assert not ws.manual_out([ours], [])                                             # nothing sent by us yet


def test_program_errors_never_kill_a_lead(monkeypatch):
    monkeypatch.setattr(ws, "update", lambda *a: (_ for _ in ()).throw(AssertionError("no Notion change")))
    monkeypatch.setattr(ws, "ping", lambda *a, **k: None)
    state = {}
    for _ in range(3):
        ws.fail(lead(), state, "chat did not open")
    assert state["hold"]["p1"] > 0 and "p1" not in state.get("skip", [])


def test_test_only_mode_messages_nobody_else_and_follow_ups_come_in_minutes(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "HERE", tmp_path)
    noon = dt.datetime(2026, 12, 22, 8, 0, tzinfo=UTC)                # 13:00 Karachi
    me = lead(id="me", phone="923001112222", region="pk", source="Scraped")
    real = lead(id="real", phone="923009998888", region="pk", source="Excel")
    (tmp_path / "test.json").write_text(json.dumps({"until": "2026-12-29T00:00:00+05:00", "only": True,
                                                     "day_minutes": 5, "phones": ["+923001112222"]}))
    assert ws.next_job([real], {}, noon) is None                      # real leads wait
    assert ws.next_job([real, me], {}, noon)[1]["id"] == "me"
    t0 = noon.timestamp()
    state = {"test_first": {"me": t0}, "test_last": {"me": t0}}
    sent = dict(me, status="Contacted", touches=1, contacted="2026-12-22", last_touch="2026-12-22")
    assert ws.next_job([sent], state, noon + dt.timedelta(minutes=9)) is None
    job = ws.next_job([sent], state, noon + dt.timedelta(minutes=10))  # "day 2" = 10 minutes
    assert job[0] == "followup" and job[2] == 1
    state["test_last"]["me"] = t0 + 600
    later = dict(sent, touches=2)
    assert ws.next_job([later], state, noon + dt.timedelta(minutes=20)) is None
    assert ws.next_job([later], state, noon + dt.timedelta(minutes=25))[2] == 2
    done = dict(sent, touches=4)
    assert ws.next_job([done], state, noon + dt.timedelta(minutes=70))[0] == "dead"
    assert ws.next_job([real, me], {"panel_paused": True}, noon) is None


def test_empty_test_only_list_sends_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(ws, "HERE", tmp_path)
    noon = dt.datetime(2026, 12, 22, 8, 0, tzinfo=UTC)
    (tmp_path / "test.json").write_text(json.dumps({"until": "2026-12-29T00:00:00+05:00", "only": True,
                                                     "phones": []}))
    assert ws.next_job([lead(id="real", phone="923009998888", region="pk")], {}, noon) is None


def test_record_sent_remembers_test_timing(tmp_path, monkeypatch):
    _quiet(monkeypatch, tmp_path)
    monkeypatch.setattr(ws, "HERE", tmp_path)
    monkeypatch.setattr(ws, "update", lambda *a, **k: None)
    (tmp_path / "test.json").write_text(json.dumps({"until": "2999-01-01T00:00:00+05:00", "only": True,
                                                     "day_minutes": 5, "phones": ["+923001112222"]}))
    me = lead(id="me", phone="923001112222", region="pk")
    state = {}
    ws.record_sent(state, ("new", me), me, dt.date(2026, 12, 22), "Hi")
    assert state["test_first"]["me"] == 1e9 and state["test_last"]["me"] == 1e9


# ---------------------------------------------------------------- conversations: follow up only when quiet
class ChatWA(FakeWA):
    def __init__(self, chat):
        super().__init__()
        self.chat = list(chat)


def _chat_env(monkeypatch, tmp_path):
    _quiet(monkeypatch, tmp_path)
    pings, rows, deleted, updates = [], [], [], []
    monkeypatch.setattr(ws, "ping", lambda title, msg, loud=False: pings.append(title))
    monkeypatch.setattr(ws, "copy_chat", lambda lead, msgs, c, q: rows.append((lead["id"], c["last"], q)))
    monkeypatch.setattr(ws, "delete_row", lambda rid: deleted.append(rid))
    monkeypatch.setattr(ws, "update", lambda lid, props: updates.append(props))
    return pings, rows, deleted, updates


def test_lead_wrote_last_never_gets_a_follow_up_only_azeem_is_reminded(monkeypatch, tmp_path):
    pings, rows, _, _ = _chat_env(monkeypatch, tmp_path)
    talk = lead(status="Replied", phone="923001112222", region="pk")
    wa, state = ChatWA([("out", "Hi Arc, ideas?\n10:00"), ("in", "yes send\n10:05")]), {}
    ws.watch_chat(wa, talk, state, now=1000)
    ws.watch_chat(wa, talk, state, now=1000 + 25 * 3600)
    ws.watch_chat(wa, talk, state, now=1000 + 99 * 3600)
    assert rows == [] and wa.sends == 0
    assert len(pings) == 1 and "waiting for your answer" in pings[0]


def test_azeem_wrote_last_and_3_quiet_days_copies_chat_once(monkeypatch, tmp_path):
    pings, rows, _, _ = _chat_env(monkeypatch, tmp_path)
    talk = lead(status="Azeem handling", phone="923001112222", region="pk")
    wa, state = ChatWA([("in", "yes\n10:05"), ("out", "Here are the ideas...\n10:30")]), {}
    ws.watch_chat(wa, talk, state, now=0)
    ws.watch_chat(wa, talk, state, now=2.9 * 86400)
    assert rows == []
    ws.watch_chat(wa, talk, state, now=3.1 * 86400)
    ws.watch_chat(wa, talk, state, now=4 * 86400)
    assert len(rows) == 1 and wa.sends == 0
    wa.chat.append(("in", "thanks, call friday?\n09:00"))            # they wrote: Azeem pinged, clock restarts
    ws.watch_chat(wa, talk, state, now=5 * 86400)
    assert any("wrote again" in p for p in pings)


def _decision(**kw):
    base = {"row": "r1", "lead_id": "p1", "phone": "923001112222", "name": "Arc", "decision": "Nudge",
            "nudge": "Hi Arc, just checking you saw the ideas above?", "reason": "", "last": snippet_of("Here are the ideas...\n10:30")}
    base.update(kw)
    return base


def snippet_of(t):
    return ws.snippet(t)


AFTERNOON_PK = dt.datetime(2026, 12, 22, 9, 0, tzinfo=UTC)          # 14:00 Karachi


def test_nudge_sent_once_when_chat_unchanged(monkeypatch, tmp_path):
    _, _, deleted, updates = _chat_env(monkeypatch, tmp_path)
    monkeypatch.setattr(ws, "pending_decisions", lambda: [_decision()])
    wa = ChatWA([("in", "yes\n10:05"), ("out", "Here are the ideas...\n10:30")])
    state = {}
    assert ws.act_on_decisions(wa, state, AFTERNOON_PK) is True
    assert wa.sends == 1 and deleted == ["r1"] and state["chat"]["p1"]["nudges"] == 1
    assert ws.act_on_decisions(wa, state, AFTERNOON_PK) is False      # same row again: never twice
    assert wa.sends == 1


def test_no_nudge_if_lead_wrote_since_copy(monkeypatch, tmp_path):
    _, _, deleted, _ = _chat_env(monkeypatch, tmp_path)
    monkeypatch.setattr(ws, "pending_decisions", lambda: [_decision()])
    wa = ChatWA([("out", "Here are the ideas...\n10:30"), ("in", "busy this week\n11:00")])
    state = {"chat": {"p1": {"copied": "x"}}}
    assert ws.act_on_decisions(wa, state, AFTERNOON_PK) is False
    assert wa.sends == 0 and deleted == ["r1"] and "copied" not in state["chat"]["p1"]


def test_nudge_with_money_or_offer_is_never_sent(monkeypatch, tmp_path):
    pings, _, deleted, _ = _chat_env(monkeypatch, tmp_path)
    monkeypatch.setattr(ws, "pending_decisions",
                        lambda: [_decision(nudge="Hi, we can do a 20% discount this week?")])
    wa = ChatWA([("out", "Here are the ideas...\n10:30")])
    assert ws.act_on_decisions(wa, {}, AFTERNOON_PK) is False
    assert wa.sends == 0 and deleted == ["r1"] and "not sent" in pings[0]


def test_no_follow_up_and_ask_azeem_only_delete_the_copy(monkeypatch, tmp_path):
    pings, _, deleted, _ = _chat_env(monkeypatch, tmp_path)
    monkeypatch.setattr(ws, "pending_decisions", lambda: [
        _decision(row="a", decision="No follow-up", reason="meeting booked Fri 5 pm"),
        _decision(row="b", decision="Ask Azeem", reason="asked about price")])
    wa = ChatWA([("out", "Here are the ideas...\n10:30")])
    assert ws.act_on_decisions(wa, {}, AFTERNOON_PK) is False
    assert wa.sends == 0 and deleted == ["a", "b"] and "needs your call" in pings[0]


def test_two_nudges_max(monkeypatch, tmp_path):
    pings, _, _, _ = _chat_env(monkeypatch, tmp_path)
    monkeypatch.setattr(ws, "pending_decisions", lambda: [_decision()])
    wa = ChatWA([("out", "Here are the ideas...\n10:30")])
    assert ws.act_on_decisions(wa, {"chat": {"p1": {"nudges": 2}}}, AFTERNOON_PK) is False
    assert wa.sends == 0


def test_nudges_wait_in_test_only_mode_and_off_hours(monkeypatch, tmp_path):
    _, _, deleted, _ = _chat_env(monkeypatch, tmp_path)
    monkeypatch.setattr(ws, "pending_decisions", lambda: [_decision()])
    wa = ChatWA([("out", "Here are the ideas...\n10:30")])
    night = dt.datetime(2026, 12, 22, 19, 0, tzinfo=UTC)              # 00:00 Karachi
    assert ws.act_on_decisions(wa, {}, night) is False and deleted == []
    (tmp_path / "test.json").write_text(json.dumps({"until": "2999-01-01T00:00:00+05:00", "only": True,
                                                     "phones": ["+923009999999"]}))
    assert ws.act_on_decisions(wa, {}, AFTERNOON_PK) is False and wa.sends == 0 and deleted == []


# ---------------------------------------------------------------- light mode: WhatsApp closed when nothing is due
def test_work_due_only_when_a_message_or_reply_check_is_due(monkeypatch):
    monkeypatch.setattr(ws, "next_job", lambda leads, state, now=None: None)
    c = lead(id="c", status="Contacted", touches=1, contacted="2026-12-21")
    assert ws.work_due([c], {"checked": {"c": 1e9 - 3600}}, now=1e9) is False      # checked 1 h ago
    assert ws.work_due([c], {"checked": {"c": 1e9 - 25 * 3600}}, now=1e9) is True  # due again
    monkeypatch.setattr(ws, "next_job", lambda leads, state, now=None: ("new", c))
    assert ws.work_due([c], {"checked": {"c": 1e9}}, now=1e9) is True


def test_nap_keeps_browser_closed_until_work_is_due(monkeypatch, tmp_path):
    _quiet(monkeypatch, tmp_path)
    monkeypatch.setattr(ws, "STOP_FILE", tmp_path / "STOP")
    monkeypatch.setattr(ws, "read_control", lambda st: None)
    monkeypatch.setattr(ws, "write_status", lambda *a, **k: None)
    monkeypatch.setattr(ws, "daily_results", lambda *a, **k: None)
    monkeypatch.setattr(ws, "check_updates", lambda st: False)
    rounds = []
    monkeypatch.setattr(ws, "fetch_leads", lambda: rounds.append(1) or [])
    monkeypatch.setattr(ws, "work_due", lambda leads, st: len(rounds) >= 3)
    leads, why = ws.nap({}, [])
    assert why == "work" and len(rounds) == 3
    (tmp_path / "STOP").write_text("x")
    assert ws.nap({}, [])[1] == "stop"


def test_daily_results_once_per_day(monkeypatch, tmp_path):
    _quiet(monkeypatch, tmp_path)
    rows = []
    monkeypatch.setattr(ws, "write_results_row", lambda st, day, q: rows.append(day))
    state = {"summary_day": "2000-01-01"}
    ws.daily_results(state, [])
    ws.daily_results(state, [])
    assert rows == ["2000-01-01"]


def test_half_loaded_chat_never_sends(monkeypatch, tmp_path):
    """Slow laptop: if part of the chat can't be read we can't be sure the message isn't there: don't send."""
    _quiet(monkeypatch, tmp_path)
    monkeypatch.setattr(ws, "update", lambda *a, **k: None)

    class SlowWA(FakeWA):
        partial = True

    wa, state = SlowWA(), {}
    assert ws.do_job(wa, ("new", lead()), state) is False
    assert wa.sends == 0 and state["fails"]["p1"] == 1


def test_notion_test_phones_join_test_mode(monkeypatch, tmp_path):
    (tmp_path / "test.json").write_text(json.dumps({"until": "2999-01-01T00:00:00+05:00", "only": True,
                                                     "phones": []}))
    monkeypatch.setattr(ws, "NOTION_TEST_PHONES", {"923001112222"})
    noon = dt.datetime(2026, 12, 22, 8, 0, tzinfo=UTC)
    me = lead(id="me", phone="923001112222", region="pk")
    assert ws.next_job([lead(id="real", phone="923009998888", region="pk"), me], {}, noon)[1]["id"] == "me"


def test_read_control_reads_test_phones(monkeypatch):
    monkeypatch.setattr(ws, "NOTION_TEST_PHONES", set())
    monkeypatch.setattr(ws, "ping", lambda *a, **k: None)
    row = {"id": "r", "properties": {
        "Switch": {"type": "select", "select": {"name": "Run"}},
        "New per day": {"type": "number", "number": None},
        "Test phones": {"type": "rich_text", "rich_text": [{"plain_text": "0300 1112222, +92 301 0000000"}]}}}
    monkeypatch.setattr(ws, "notion", lambda *a, **k: {"results": [row]})
    state = {}
    ws.read_control(state)
    assert ws.NOTION_TEST_PHONES == {"923001112222", "923010000000"}
