"""Cold email, on again since 28 Dec 2026: 20 a day, only businesses without WhatsApp, nobody twice."""
import datetime as dt
from email.message import EmailMessage

import pytest

from pipeline import config, find, messages, notion, notify, replies, scrape, send

TODAY = dt.date(2026, 12, 29)


def lead(id, channel="Email", status="Queued", country="UK", touches=0, **kw):
    def rt(v):
        return {"type": "rich_text", "rich_text": [{"plain_text": v}] if v else []}
    p = {"Business": {"type": "title", "title": [{"plain_text": kw.get("name", f"Studio {id}")}]},
         "Channel": {"type": "select", "select": {"name": channel}},
         "Status": {"type": "select", "select": {"name": status}},
         "Country": {"type": "select", "select": {"name": country}},
         "Niche": {"type": "select", "select": {"name": "Interior Design"}},
         "Touches": {"type": "number", "number": touches}, "Fit score": {"type": "number", "number": kw.get("fit", 8)},
         "Email": {"type": "email", "email": kw.get("email", f"hi@{id}.co.uk")},
         "Website": {"type": "url", "url": kw.get("site", f"https://{id}.co.uk")},
         "WhatsApp": {"type": "phone_number", "phone_number": kw.get("wa")},
         "Subject": rt("S"), "Message": rt(kw.get("message", "Hi there,\n\nSaw the loft.\n\nAsk")),
         "Fit notes": rt(kw.get("notes", "")), "First name": rt(""), "City": rt("Leeds"), "Conversation": rt("")}
    for name in ("Last touch", "Date contacted", "Date found"):
        v = kw.get(name.replace(" ", "_"))
        p[name] = {"type": "date", "date": {"start": v} if v else None}
    return {"id": id, "properties": p}


def test_twenty_a_day_then_twenty_more_each_week_up_to_sixty():
    caps = [config.email_cap(dt.date(2026, 12, 28) + dt.timedelta(days=d)) for d in (0, 3, 4, 5, 7, 14, 21, 200)]
    assert caps == [20, 20, 0, 0, 40, 60, 60, 60]             # 1 January and the weekend: none
    assert config.email_cap(dt.date(2026, 12, 27)) == 0
    assert config.FOLLOWUP_GAP_DAYS[2] < config.FOLLOWUP_MAX_AGE_DAYS


def test_places_nobody_used_move_to_later_regions_and_the_total_holds():
    sent = dict.fromkeys(config.REGIONS, 0)
    for region, can in (("australia", 99), ("uae", 0), ("uk", 99), ("na", 99)):
        sent[region] = min(can, send.allowance(region, 20, sent))
        assert region == "uae" or send.allowance(region, 20, sent) == 0    # a catch-up start sends nothing more
    assert sent == {"australia": 5, "uae": 0, "uk": 8, "na": 7} and set(config.EMAIL_ORDER) == set(config.REGIONS)


def test_nobody_on_whatsapp_or_who_said_no_gets_an_email():
    waiting = [lead("a"), lead("b"), lead("c"), lead("d", email="boss@gmail.com")]
    others = [lead("w", "WhatsApp", site="https://www.a.co.uk", email=None, wa="+447700900123"),
              lead("n", status="Not interested", site="https://other.com", email="sales@b.co.uk"),
              lead("x", "WhatsApp", "Contacted", email="someone@gmail.com", site="https://facebook.com/x")]
    taken = send.off_limits(waiting + others)
    assert [p["id"] for p in waiting if send.is_taken(p, taken)] == ["a", "b"]


def test_old_conversations_from_november_are_left_alone():
    due = lambda last: send._due(lead("a", touches=1, Last_touch=last), 2, TODAY)  # noqa: E731
    assert due("2026-12-26") and not due("2026-12-28") and not due("2026-12-03") and not due(None)


def _night(monkeypatch, leads, hour=10, numbers=(), fail=None):
    """One send run for the UK; returns (addresses emailed, {lead id: merged updates}, runs logged)."""
    mails, updates, runs = [], {}, []

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 29, hour, 0, tzinfo=tz)

    def mail(self, to, *a, **k):
        assert updates, "Notion is updated before the email leaves"
        if fail:
            raise fail
        mails.append(to)
    monkeypatch.setattr(send.dt, "datetime", Clock)
    monkeypatch.setattr(send.notion, "query", lambda db, f=None: [] if f else leads)
    monkeypatch.setattr(send.notion, "update_page", lambda i, p: updates.setdefault(i, {}).update(p))
    monkeypatch.setattr(send.notion, "log_run", lambda *a: runs.append(a))
    monkeypatch.setattr(send.Mailer, "send", mail)
    monkeypatch.setattr(send.SentFolder, "first_message_id", lambda *a: None)
    monkeypatch.setattr(send, "has_mail_server", lambda a: True)
    monkeypatch.setattr(send.scrape, "deep_whatsapp", lambda site, country: list(numbers))
    monkeypatch.setattr(send.time, "sleep", lambda s: None)
    send.run("uk")
    return mails, updates, runs


def test_run_sends_best_first_and_keeps_to_the_share(monkeypatch):
    leads = [lead(f"q{i}", fit=i % 10) for i in range(12)] + [lead("f", status="Contacted", touches=1, Last_touch="2026-12-24")]
    mails, updates, runs = _night(monkeypatch, leads)
    assert mails[0] == "hi@f.co.uk" and mails[1] == "hi@q8.co.uk" and len(mails) == 10    # (20 - 0) / 2 regions left
    assert "hi@q9.co.uk" not in mails and "waiting for the hand search: 1" in runs[0][5]
    assert updates["f"]["Touches"] == {"number": 2} and updates["q8"]["Status"]["select"]["name"] == "Contacted"
    assert runs[0][3] == 10 and runs[0][4] == "Done"


def test_nothing_goes_out_at_night(monkeypatch):
    assert _night(monkeypatch, [lead("a")], hour=6) == ([], {}, [])


def test_number_found_at_the_last_minute_means_whatsapp_not_email(monkeypatch):
    mails, updates, _ = _night(monkeypatch, [lead("a")], numbers=["447700900123"])
    assert not mails and updates["a"]["Channel"]["select"]["name"] == "WhatsApp"
    assert "Saw the loft." in updates["a"]["Message"]["rich_text"][0]["text"]["content"]


def test_failed_email_goes_back_to_the_queue(monkeypatch):
    _, updates, runs = _night(monkeypatch, [lead("a")], fail=ValueError("x"))
    assert updates["a"]["Status"]["select"]["name"] == "Queued" and updates["a"]["Touches"] == {"number": 0}
    assert runs[0][4] == "Partial"


def test_many_bounces_stop_the_run(monkeypatch):
    old = [lead(f"s{i}", status="Bounced" if i < 3 else "Contacted", touches=1, Date_contacted="2026-12-28",
                Last_touch="2026-12-28") for i in range(20)]
    mails, _, runs = _night(monkeypatch, old + [lead("a")])
    assert not mails and runs[0][5].startswith(send.PAUSED)
    old[0] = lead("s0", status="Contacted", touches=1, Date_contacted="2026-12-28", Last_touch="2026-12-28")
    assert _night(monkeypatch, old + [lead("a")])[0]          # 2 of 20 is no pattern yet


def test_number_not_on_whatsapp_moves_the_lead_to_email():
    f = messages.fields("Arc", "", "Interior Design", "Leeds", "Saw the mews house.")
    dead = lead("a", "WhatsApp", "Dead", message=messages.whatsapp(f))
    assert send.not_on_whatsapp(dead) and messages.from_whatsapp(messages.whatsapp(f)) == "Saw the mews house."
    assert not send.not_on_whatsapp(lead("b", "WhatsApp", "Dead", touches=1))          # was messaged, never answered
    assert not send.not_on_whatsapp(lead("c", "WhatsApp", "Dead", email=None))


@pytest.mark.parametrize("old", ["Most interior design firms I look at post great work as still photos.",
                                 "I run Monetize Studio. We shoot those tours."])
def test_queued_leads_with_an_old_email_get_the_short_one(old):
    body = f"Hi Sam,\n\nSaw the loft.\n\n{old}\n\nAzeem Danish\nMonetize Studio"
    subject, new = messages.refresh_first("Arc's project videos", body, "Arc", "Sam", "Interior Design", "London")
    assert new.startswith("Hi Sam,\n\nSaw the loft.\n\nI make social media videos. For Arc, I can") and subject == "Arc's projects"
    assert len(new.split()) < 70 and messages.refresh_first(subject, new, "Arc", "Sam", "Interior Design", "x") == (subject, new)


def test_thorough_search_looks_in_buttons_contact_pages_and_link_in_bio(monkeypatch):
    pages = {"https://a.co.uk": '<a href="/meet-us">Our team</a><a href="https://linktr.ee/arc">Links</a>',
             "https://a.co.uk/meet-us": "<p>Office 020 7946 0958</p>",
             "https://linktr.ee/arc": '<a href="https://api.whatsapp.com/send?text=Hi&amp;phone=447700900123">Chat</a>'}
    monkeypatch.setattr(scrape, "_page", lambda url: pages.get(url, ""))
    assert scrape.deep_whatsapp("https://a.co.uk", "UK") == ["447700900123"]
    assert scrape.whatsapp_in('<script>{"whatsapp_number":"+44 7700 900123"}</script>', "UK") == ["447700900123"]
    assert scrape.whatsapp_in('{"telephone":"07700 900123"}', "UK") == ["447700900123"]
    assert scrape.whatsapp_in('<a href="tel:+13105550123">Call</a>', "US") == []        # a US number is only a guess
    assert scrape.whatsapp_in('<a href="https://wa.me/13105550123">x</a>', "US") == ["13105550123"]


def _find(monkeypatch, contacts, deep=(), score=8):
    created, logged = [], []
    monkeypatch.setattr(notion, "lead_exists", lambda *a: False)
    monkeypatch.setattr(notion, "log_checked", lambda l, result, reason="", *a, **k: logged.append(reason))
    monkeypatch.setattr(notion, "create_lead", created.append)
    monkeypatch.setattr(find.ai, "qualify", lambda *a: {"fit_score": score, "observation": "Saw it."})
    monkeypatch.setattr(find.ai, "verdict", lambda res: ("Qualified", "fit"))
    monkeypatch.setattr(scrape, "fetch_site", lambda *a: {"text": "x" * 500, **contacts})
    monkeypatch.setattr(scrape, "deep_whatsapp", lambda *a: list(deep))
    return created, logged


BIZ = {"name": "Arc", "website": "https://arc.com", "niche": "Architecture", "osm_email": "", "osm_whatsapp": []}


def test_email_only_business_waits_until_whatsapp_is_done(monkeypatch):
    created, logged = _find(monkeypatch, {"emails": ["hi@arc.com"], "whatsapp": []})
    reg, seen = find.Region("uk", 5, 5), set()
    find.check_one(reg, "UK", "Leeds", BIZ, seen)
    assert not created and logged[0].startswith(find.EMAIL_ONLY) and reg.short == 5
    find.check_one(reg, *reg.aside[0], seen, email_part=True)
    assert created[0]["Channel"]["select"]["name"] == "Email" and (reg.short, reg.email_short) == (5, 4)


def test_thorough_search_sends_the_lead_to_whatsapp_instead(monkeypatch):
    created, _ = _find(monkeypatch, {"emails": ["hi@arc.com"], "whatsapp": []}, deep=["447700900123"])
    find.check_one(find.Region("uk", 0, 5), "UK", "Leeds", BIZ, set(), email_part=True)
    assert created[0]["Channel"]["select"]["name"] == "WhatsApp"


def test_us_office_number_is_whatsapp_first_and_email_later(monkeypatch):
    for email_part, channel in ((False, "WhatsApp"), (True, "Email")):
        created, _ = _find(monkeypatch, {"emails": ["hi@arc.com"], "whatsapp": ["13105550123"]})
        find.check_one(find.Region("na", 5, 5), "US", "Austin", BIZ, set(), email_part)
        assert created[0]["Channel"]["select"]["name"] == channel


def test_email_only_businesses_from_december_are_the_stock(monkeypatch):
    def row(site, result, reason=""):
        return {"properties": {"Website": {"type": "url", "url": site}, "Business": {"type": "title", "title": []},
                               "Result": {"type": "select", "select": {"name": result}},
                               "Reason": {"type": "rich_text", "rich_text": [{"plain_text": reason}]}}}
    old = "Email only, no WhatsApp mobile (WhatsApp-only outreach since 4 Dec 2026)"
    monkeypatch.setattr(notion, "query", lambda db, f=None: [
        row("https://a.com", "Too small"), row("https://b.com", "AI error"), row("https://c.com", "No contact", old),
        row("https://d.com", "No contact", old), row("https://d.com", "Qualified")])
    seen, stock = find.checked_before()
    assert seen == {"https://a.com", "https://c.com", "https://d.com"} and [b["website"] for b in stock] == ["https://c.com"]


def test_top_brands_wait_for_the_hand_search():
    assert send.held(lead("a", fit=9)) and send.held(lead("a", fit=10, notes="Strong brand")) and not send.held(lead("a", fit=8))
    assert not send.held(lead("a", fit=9, notes="Strong brand. Hand search 2026-12-29: no WhatsApp"))


def test_score_decides_the_channel(monkeypatch):
    contacts = {"emails": ["hi@arc.com"], "whatsapp": ["447700900123"]}
    for score, channel in ((4, "Email"), (5, "Email"), (6, "WhatsApp"), (10, "WhatsApp")):
        created, _ = _find(monkeypatch, contacts, score=score)
        find.check_one(find.Region("uk", 5, 5), "UK", "Leeds", dict(BIZ), set())
        assert created[0]["Channel"]["select"]["name"] == channel and ("WhatsApp" in created[0]) == (channel == "WhatsApp")
    created, logged = _find(monkeypatch, {"emails": [], "whatsapp": ["447700900123"]}, score=5)
    find.check_one(find.Region("uk", 5, 5), "UK", "Leeds", dict(BIZ), set())
    assert not created and "email only" in logged[0]
    created, _ = _find(monkeypatch, {"emails": ["hi@arc.com"], "whatsapp": []}, score=9)
    reg = find.Region("uk", 0, 5)
    find.check_one(reg, "UK", "Leeds", dict(BIZ), set(), email_part=True)
    assert created and reg.email_short == 5 and reg.c["hand"] == 1       # not email stock until the hand search


def test_brands_dropped_for_a_score_of_4_or_5_come_back(monkeypatch):
    def row(site, score, email=True, day="2026-12-10"):
        return {"properties": {"Website": {"type": "url", "url": site}, "Fit score": {"type": "number", "number": score},
                               "Result": {"type": "select", "select": {"name": "Low score"}},
                               "Had email": {"type": "checkbox", "checkbox": email},
                               "Date": {"type": "date", "date": {"start": day}}}}
    monkeypatch.setattr(notion, "query", lambda db, f=None: [
        row("https://a.com", 5), row("https://b.com", 3), row("https://c.com", 4, email=False), row("https://d.com", 5, day="2027-01-05")])
    seen, stock = find.checked_before()
    assert [b["website"] for b in stock] == ["https://a.com"] and len(seen) == 4


def test_whole_night_fills_email_after_whatsapp_and_survives_dry_cities(monkeypatch):
    created, _ = _find(monkeypatch, {"emails": ["hi@arc.com"], "whatsapp": []})
    runs = []
    monkeypatch.setattr(config, "SOURCES", ["map"])
    monkeypatch.setattr(find, "queued_ready", lambda region, channel: 0 if channel == "WhatsApp" else config.email_queue_per_region(dt.date.today()) - 2)
    monkeypatch.setattr(find, "checked_before", lambda *a: (set(), []))
    monkeypatch.setattr(find.scrape, "overpass_businesses", lambda *a: [{**BIZ, "niche": "Architecture"}])
    monkeypatch.setattr(notion, "log_run", lambda *a: runs.append(a))
    find.run(only="uk")
    assert len(created) == 1 and "0/30 WhatsApp leads and 1 email leads" in runs[0][5]


def _reply(monkeypatch, intent, date, draft="Thanks.\n\nhttps://calendly.com/x/30min\n"):
    updates, alerts, sent = {}, [], []
    monkeypatch.setattr(replies, "BOOKING_LINK", "https://calendly.com/x/30min")
    monkeypatch.setattr(replies, "ready", lambda body, allowed=None: (body, []))
    monkeypatch.setattr(replies.notion, "update_page", lambda i, p: updates.update(p))
    monkeypatch.setattr(replies.notify, "alert", lambda *a: alerts.append(a))
    monkeypatch.setattr(replies, "send_reply", lambda *a: sent.append(a))
    monkeypatch.setattr(replies, "save_draft", lambda *a: None)
    monkeypatch.setattr(replies, "classify", lambda *a: {"intent": intent, "summary": "They wrote back", "draft": draft})
    msg = EmailMessage()
    msg["Subject"], msg["Message-ID"], msg["Date"] = "Re: Arc's projects", "<1@x>", date
    replies.handle_reply(None, lead("a", status="Contacted", touches=1), msg, "hi@a.co.uk", "hello there",
                         {"auto": [], "held": [], "unsub": 0})
    return updates, alerts, sent


def test_replies_are_answered_and_azeem_hears_about_it(monkeypatch):
    now = dt.datetime.now(dt.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    updates, alerts, sent = _reply(monkeypatch, "price", now)
    assert sent and updates["Status"]["select"]["name"] == "Interested" and updates["Date replied"]["date"]
    assert alerts[0][0] == "Interested lead" and "I gave no number" in alerts[0][2]
    _, alerts, sent = _reply(monkeypatch, "other", now)
    assert not sent and alerts[0][0] == "Needs you"


def test_weeks_old_reply_gets_no_stock_answer(monkeypatch):
    updates, alerts, sent = _reply(monkeypatch, "wants_audit", "Wed, 09 Dec 2020 10:00:00 +0000")
    assert not sent and not alerts and updates["Status"]["select"]["name"] == "Replied"


def test_same_alert_is_not_repeated(monkeypatch):
    from pipeline import alert
    monkeypatch.setattr(notify.notion, "query", lambda *a: [1])
    monkeypatch.setattr(alert, "post", lambda *a: pytest.fail("sent twice"))
    notify.alert("Needs you", "Gmail blocked our emails", "x")


def test_yes_gets_our_work_and_a_missing_folder_link_is_held(monkeypatch):
    f = messages.fields("Arc Studio", "Sam", "Interior Design", "Leeds", "Saw the mews house.")
    page = lead("a", "Email", "Contacted", message=messages.first_email(f, "Interior Design")[1])
    monkeypatch.setattr(replies, "BOOKING_LINK", "https://calendly.com/x/30min")
    monkeypatch.setattr(replies.notion, "page_lines", lambda i: ["Kitchen Art:", "https://drive.google.com/drive/folders/abc"])
    body, allowed = replies.work_samples(page)
    assert replies.offered_work(page) and "https://drive.google.com/drive/folders/abc" in allowed
    assert set(replies.links.find(body)) == allowed | {"https://calendly.com/x/30min"} and "{" not in body
    monkeypatch.setattr(replies.notion, "page_lines", lambda i: ["no link"])
    assert replies.work_samples(page) == (None, set())
    assert not replies.offered_work(lead("b", "Email", "Contacted", message="Would you like an audit?"))


@pytest.mark.parametrize("line,kept", [
    ("Noticed your tile showroom on Wilson Road in Huyton, perfect for capturing cinematic video walkthroughs of your collections.",
     "Noticed your tile showroom on Wilson Road in Huyton."),
    ("Saw that you serve Queens and Brooklyn, and cinematic property video tours would highlight those listings on Meta.",
     "Saw that you serve Queens and Brooklyn."),
    ("Noticed your 23 awards and the 3D video walkthroughs, which would translate well into social media video campaigns.",
     "Noticed your 23 awards and the 3D video walkthroughs."),
    ("Noticed your showroom has a time-lapse video already on your site.",
     "Noticed your showroom has a time-lapse video already on your site."),
    ("Since you have been creating spaces since 1990, cinematic video would suit your projects.", "")])
def test_personal_line_carries_no_sales_pitch(line, kept):
    assert messages.clean_observation(line) == kept
    f = messages.fields("BEAMANS BATHROOMS", "Sam", "Kitchen & Bath", "Leeds", line)
    assert "\n\n\n" not in messages.first_email(f, "Kitchen & Bath")[1]


def test_brand_names_read_naturally():
    assert [messages.brand(n) for n in ("BEAMANS BATHROOMS", "CHROFI", "GSP Designer Kitchens", "Meg Braff Designs, LLC",
            "Geoform Architects Pty Ltd")] == ["Beamans Bathrooms", "CHROFI", "GSP Designer Kitchens",
                                             "Meg Braff Designs", "Geoform Architects"]


def test_no_whatsapp_search_while_many_are_waiting(monkeypatch):
    created, _ = _find(monkeypatch, {"emails": ["hi@arc.com"], "whatsapp": ["447700900123"]})
    runs = []
    monkeypatch.setattr(config, "SOURCES", ["map"])
    monkeypatch.setattr(find, "queued_ready", lambda region, channel: 26 if channel == "WhatsApp" else 999)
    monkeypatch.setattr(find, "checked_before", lambda *a: (set(), []))
    monkeypatch.setattr(find.scrape, "overpass_businesses", lambda *a: pytest.fail("searched"))
    monkeypatch.setattr(notion, "log_run", lambda *a: runs.append(a))
    find.run()
    assert not created and runs[0][4] == "Done" and runs[0][5].startswith("No WhatsApp search tonight: 104")


def test_email_search_adds_no_whatsapp_leads_during_the_pause(monkeypatch):
    def night(contacts, biz=BIZ, score=8, deep=()):
        created, logged = _find(monkeypatch, contacts, deep=deep, score=score)
        reg = find.Region("uae", 0, 5)
        reg.wa_paused = True
        find.check_one(reg, "UAE", "Dubai", dict(biz), set(), email_part=True)
        return [p["Channel"]["select"]["name"] for p in created], logged, reg.c.get("wa_later", 0)
    listing = {**BIZ, "profile_text": "x" * 500, "osm_whatsapp": ["971501234567"]}
    assert night({"emails": [], "whatsapp": []}, listing) == ([], [], 1)                       # directory page: not logged
    for contacts, deep in (({"emails": [], "whatsapp": ["971501234567"]}, ()),
                           ({"emails": ["hi@arc.com"], "whatsapp": ["971501234567"]}, ()),
                           ({"emails": ["hi@arc.com"], "whatsapp": []}, ("971501234567",))):   # thorough search found it
        created, logged, later = night(contacts, deep=deep)
        assert not created and later == 1 and logged[0].startswith(find.WA_LATER)
    assert night({"emails": ["hi@arc.com"], "whatsapp": []})[0] == ["Email"]                   # email leads go on
    assert night({"emails": ["hi@arc.com"], "whatsapp": ["971501234567"]}, score=5)[0] == ["Email"]


def test_a_whole_paused_night_saves_no_whatsapp_lead(monkeypatch):
    created, _ = _find(monkeypatch, {"emails": ["hi@arc.com"], "whatsapp": ["447700900123"]})
    monkeypatch.setattr(config, "SOURCES", ["map"])
    monkeypatch.setattr(find, "queued_ready", lambda region, channel: 30 if channel == "WhatsApp" else 0)
    monkeypatch.setattr(find, "checked_before", lambda *a: (set(), []))
    monkeypatch.setattr(find.scrape, "overpass_businesses", lambda *a: [{**BIZ, "niche": "Architecture"}])
    runs = []
    monkeypatch.setattr(notion, "log_run", lambda *a: runs.append(a))
    find.run(only="uk")
    assert not created and "left for after the pause 1" in runs[0][5]


def test_businesses_left_during_the_pause_come_back_after_it(monkeypatch):
    row = {"properties": {"Website": {"type": "url", "url": "https://a.com"}, "Business": {"type": "title", "title": []},
                          "Result": {"type": "select", "select": {"name": "No contact"}},
                          "Reason": {"type": "rich_text", "rich_text": [{"plain_text": find.WA_LATER + ", no email"}]}}}
    monkeypatch.setattr(notion, "query", lambda db, f=None: [row])
    assert find.checked_before(True) == ({"https://a.com"}, []) and find.checked_before() == (set(), [])


def test_a_number_already_in_leads_is_a_duplicate(monkeypatch):
    asked = []
    monkeypatch.setattr(notion, "query", lambda db, f=None: asked.append(f) or [1])
    assert notion.lead_exists("https://a.com", "", ["971501234567"])
    assert asked[0]["or"][-1] == {"property": "WhatsApp", "phone_number": {"equals": "+971501234567"}}


def test_a_week_of_email_leads_is_kept_ready():
    assert [config.email_queue_per_region(d) for d in (dt.date(2026, 12, 28), dt.date(2027, 1, 4), dt.date(2027, 2, 1))] == [25, 50, 75]


def test_three_follow_ups_then_the_lead_is_dropped(monkeypatch):
    f = messages.fields("Arc", "Sam", "Interior Design", "Leeds", "x")
    assert "last note" in messages.followup_email(f, 4) and all("last" not in messages.followup_email(f, t) for t in (2, 3))
    leads = [lead("a", status="Contacted", touches=3, Last_touch="2026-12-22"),
             lead("b", status="Contacted", touches=4, Last_touch="2026-12-22"),
             lead("c", status="Contacted", touches=4, Last_touch="2026-12-23"),
             lead("w", "WhatsApp", status="Contacted", touches=4, Last_touch="2026-12-01")]
    mails, updates, _ = _night(monkeypatch, leads)
    assert mails == ["hi@a.co.uk"] and updates["a"]["Touches"] == {"number": 4}
    assert updates["b"]["Status"]["select"]["name"] == "Dead" and "c" not in updates and "w" not in updates


def test_waiting_whatsapp_leads_count_even_with_an_old_outreach_day(monkeypatch):
    asked = []
    monkeypatch.setattr(find.notion, "query", lambda db, f=None: asked.append(str(f)) or [])
    find.queued_ready("uk", "WhatsApp")
    find.queued_ready("uk", "Email")
    assert "Outreach day" not in asked[0] and "Outreach day" in asked[1]


def test_automatic_start_serves_open_regions_and_waits_for_the_next(monkeypatch):
    clock, ran = [dt.datetime(2026, 12, 29, 9, 30, tzinfo=dt.timezone.utc)], []
    monkeypatch.setattr(send, "_utc_now", lambda: clock[0])
    monkeypatch.setattr(send, "run", lambda region, max_new=None: ran.append((region, clock[0].hour)))
    monkeypatch.setattr(send.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + dt.timedelta(seconds=s)))
    send.auto()                                  # Dubai 1:30 PM, London 9:30 AM; New York opens at 13:00 UTC
    assert ran == [("uae", 9), ("uk", 9), ("na", 13)]
    clock[0] = dt.datetime(2027, 1, 2, 12, 0, tzinfo=dt.timezone.utc)      # Saturday
    ran.clear()
    send.auto()
    assert not ran and send.next_opening("australia", clock[0]).date() == dt.date(2027, 1, 4)
