"""Offline checks: parsing, templates and message building (no network needed)."""
from pipeline import ai, config, find, messages, scrape

HTML = """<html><body>
<a href="mailto:hello@studioarc.co.uk?subject=Hi">Email us</a>
<a href="https://wa.me/447700900123">WhatsApp</a>
<p>Contact: info@studioarc.co.uk or press@other.com. Logo: logo@2x.png</p>
<script>var x="tracker@sentry.io"</script>
</body></html>"""


def test_extract_contacts():
    emails, was, text = scrape.extract_contacts(HTML, "https://studioarc.co.uk")
    assert emails[0].endswith("@studioarc.co.uk")
    assert "tracker@sentry.io" not in emails
    assert not any(e.endswith(".png") for e in emails)
    assert was == ["447700900123"]
    assert "Contact" in text


def test_normalize_site():
    assert scrape.normalize_site("www.Example.com/about") == "https://example.com"
    assert scrape.normalize_site("http://www.a.co.uk") == "https://a.co.uk"
    assert scrape.normalize_site("") == ""


def test_templates_fill():
    f = messages.fields("Arc Studio", "", "Interior Design", "London", "Saw the Hackney loft project.")
    subject, body = messages.first_email(f, "Interior Design")
    assert subject == "Arc Studio's project videos"
    assert body.startswith("Hi there,") and "interior design" in body and "{" not in body
    re_subj, re_body = messages.first_email(
        messages.fields("Prime Homes", "Sara", "Real Estate", "Dubai", "x"), "Real Estate")
    assert "Dubai" in re_body and "Sara" in re_body
    assert "{" not in messages.whatsapp(f)
    for t in (2, 3):
        assert "{" not in messages.followup_email(f, t)
    assert config.OPT_OUT in messages.footer()


def test_qualify_rules():
    good = {"english": True, "in_niche": True, "medium_sized": True, "fit_score": 7, "observation": "x"}
    assert ai.is_qualified(good)
    assert not ai.is_qualified({**good, "medium_sized": False})
    assert not ai.is_qualified({**good, "fit_score": 4})
    assert not ai.is_qualified(None)


def test_build_props_prefers_whatsapp():
    lead = {"name": "Arc", "website": "https://arc.com", "niche": "Architecture", "city": "Dubai",
            "country": "UAE"}
    res = {"fit_score": 8, "fit_notes": "n", "first_name": "Omar", "observation": "Saw the villa."}
    props, ch = find.build_props(lead, res, {"emails": ["a@arc.com"], "whatsapp": ["971500000000"]})
    assert ch == "WhatsApp" and props["WhatsApp"]["phone_number"] == "+971500000000"
    props, ch = find.build_props(lead, res, {"emails": ["a@arc.com"], "whatsapp": []})
    assert ch == "Email" and props["Email"]["email"] == "a@arc.com"


def test_city_rotation_covers_all():
    cities = find.tonight_cities()
    want = sum(len(config.CITIES[c]) for cs in config.SEARCH_COUNTRIES.values() for c in cs)
    assert len(cities) == want
    assert len({c[1] for c in cities}) == len(cities)
    for country, city, (lat, lon) in cities:
        assert -90 < lat < 90 and -180 < lon < 180
    assert {c[0] for c in find.region_cities("na")} == {"US"}
    assert {c[0] for c in find.region_cities("uae")} == {"UAE"}


def test_targets_are_100_a_day_25_per_region():
    assert config.REGION_DAILY_NEW == {"australia": 25, "uae": 25, "uk": 25, "na": 25}
    assert config.DAILY_TARGET == 100
    assert set(config.REGION_TZ) == set(config.REGIONS) == set(config.SEARCH_COUNTRIES)
    assert config.region_of("Canada") == "na" and config.region_of("UK") == "uk"
    for r in config.REGIONS:
        assert config.region_today(r)


def test_redact_hides_keys():
    config.GEMINI_API_KEY = "AQ.secret123"
    msg = config.redact("404 for url: https://x/models/m:generateContent?key=AQ.secret123")
    assert "secret123" not in msg and "key=***" in msg
    assert "secret" not in config.redact("token AQ.secret123 leaked")
    config.GEMINI_API_KEY = ""


def test_pick_model_newest_flash():
    names = ["gemini-2.0-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.5-pro",
             "gemini-3.8-flash-preview-09", "gemini-3.5-flash-image", "text-embedding-004"]
    assert ai.pick_model(names) == "gemini-3.5-flash"   # stable beats newer preview
    assert ai.pick_model(names + ["gemini-flash-latest"]) == "gemini-flash-latest"
    ranked = ai.rank_models(names)
    assert ranked.index("gemini-3.8-flash-preview-09") > ranked.index("gemini-3.5-flash-lite")
    assert ai.pick_model(["gemini-4.0-flash-preview"]) == "gemini-4.0-flash-preview"
    assert ai.pick_model(["gemini-3.5-pro"]) is None


def test_verdict_labels():
    base = {"english": True, "in_niche": True, "medium_sized": True, "size": "medium",
            "fit_score": 8, "observation": "x", "fit_notes": "ok"}
    assert ai.verdict(base)[0] == "Qualified"
    assert ai.verdict({**base, "english": False})[0] == "Not English"
    assert ai.verdict({**base, "in_niche": False})[0] == "Not in niche"
    assert ai.verdict({**base, "medium_sized": False, "size": "large"})[0] == "Too big"
    assert ai.verdict({**base, "medium_sized": False, "size": "small"})[0] == "Too small"
    assert ai.verdict({**base, "fit_score": 3})[0] == "Low score"
    assert ai.verdict(None)[0] == "AI error"


def test_reply_body_strips_quoted_thread():
    from email.message import EmailMessage
    from pipeline import replies
    m = EmailMessage()
    m.set_content("Yes, send me details please.\n\nOn Mon, Azeem wrote:\n> Hi there, old message")
    assert replies._body(m) == "Yes, send me details please."


def test_calendly_invitee_detection():
    from email.message import EmailMessage
    from pipeline import replies, config as cfg
    cfg.GMAIL_ADDRESS = "me@gmail.com"
    m = EmailMessage()
    m["From"] = "Calendly <notifications@calendly.com>"
    m["Subject"] = "New Event: Omar Khan - 03:00pm Mon, Nov 23, 2026 - 15 Minute Meeting"
    body = "Invitee: Omar Khan\nInvitee Email: omar@arcstudio.ae\nEvent Date/Time: ..."
    assert replies._calendly_invitee(m, body) == "omar@arcstudio.ae"
    m2 = EmailMessage(); m2["From"] = "omar@arcstudio.ae"; m2["Subject"] = "Re: hi"
    assert replies._calendly_invitee(m2, body) is None


def test_call_falls_back_on_timeout_and_503(monkeypatch):
    import requests as rq
    calls = []

    class R:
        def __init__(self, code):
            self.status_code, self.text = code, ""

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}

    def fake_post(url, **kw):
        calls.append(url)
        if "bad-slow" in url:
            raise rq.Timeout("slow")
        if "bad-busy" in url:
            return R(503)
        return R(200)

    monkeypatch.setattr(ai.requests, "post", fake_post)
    monkeypatch.setattr(ai.time, "sleep", lambda s: None)
    ai._candidates[:] = ["gemini-bad-slow", "gemini-bad-busy", "gemini-flash-latest"]
    assert ai._call("hi")["candidates"]
    assert ai._candidates[0] == "gemini-flash-latest"      # remembered for next calls
    assert any("bad-slow" in c for c in calls) and any("bad-busy" in c for c in calls)
    ai._candidates[:] = []


def test_ai_list_answer_does_not_crash():
    good = {"english": True, "in_niche": True, "medium_sized": True, "fit_score": 7, "observation": "x"}
    assert ai.verdict([good])[0] == "AI error"      # verdict never crashes on odd shapes
    assert not ai.is_qualified([good])


def test_qualify_unwraps_list(monkeypatch):
    import json
    good = {"english": True, "in_niche": True, "medium_sized": True, "size": "medium",
            "fit_score": 7, "observation": "x", "fit_notes": ""}
    monkeypatch.setattr(ai, "_call", lambda p: {"candidates": [{"content": {"parts": [{"text": json.dumps([good])}]}}]})
    monkeypatch.setattr(ai.time, "sleep", lambda s: None)
    lead = {"niche": "Architecture", "city": "Dubai", "country": "UAE", "name": "A", "website": "https://a.ae"}
    assert ai.verdict(ai.qualify(lead, "text"))[0] == "Qualified"


def test_notify_emoji_title_is_json_safe(monkeypatch):
    from pipeline import notify
    sent = {}

    class R:
        status_code = 200
        text = ""

    def fake_post(url, json=None, **kw):
        sent.update(json)
        return R()

    monkeypatch.setattr(notify.requests, "post", fake_post)
    monkeypatch.setattr(notify.notion, "private_channel", lambda: "private")
    monkeypatch.setattr(config, "NTFY_TOPIC", "t")
    notify.push("📅 Zoom booked: Arc", "body", priority="urgent", tags="calendar")
    assert sent["title"].startswith("📅") and sent["priority"] == 5 and sent["tags"] == ["calendar"]
    monkeypatch.setattr(notify.requests, "post", lambda *a, **k: (_ for _ in ()).throw(UnicodeEncodeError("latin-1", "x", 0, 1, "bad")))
    notify.push("⚠️ x", "y")   # must not raise


def test_clean_emails_drops_junk_and_prefixes():
    got = scrape.clean_emails(["email:info@easyletproperty.com", "support@elated-themes.com",
                               "Mailto:Sales@Arc.co.uk", "a@b"], "https://arc.co.uk")
    assert got == ["sales@arc.co.uk", "info@easyletproperty.com"]


def test_send_plan_counts_today_and_tops_up(monkeypatch):
    import datetime as d
    from pipeline import send
    today = d.date(2026, 11, 23)

    def page(country, touches=0, last=None, found="2026-11-20"):
        return {"id": "x", "properties": {
            "Country": {"type": "select", "select": {"name": country}},
            "Date found": {"type": "date", "date": {"start": found}},
            "Last touch": {"type": "date", "date": {"start": last} if last else None},
            "Touches": {"type": "number", "number": touches}}}

    emails = [page("Canada", found="2026-11-01")] + [page("US") for _ in range(40)]
    whatsapps = [page("US") for _ in range(20)]
    contacted = [page("US", 1, "2026-11-20"), page("US", 1, "2026-11-22")]

    def fake_query(db, f):
        t = str(f)
        if "'equals': '2026-11-23'" in t:
            return [1] * 10                     # 10 already done today by an earlier run
        if "Contacted" in t:
            return contacted
        return whatsapps if "WhatsApp" in t else emails

    monkeypatch.setattr(send.notion, "query", fake_query)
    fu, wa, q, before, owed = send.plan("na", today)
    assert before == 10 and owed == 15          # only the rest of today's 25
    assert len(wa) == 15                        # WhatsApp first: fills all 15
    assert len(fu) == 1                         # only the day-3 email follow-up is due
    assert send.notion.read(q[0], "Country") == "US"   # US before Canada
    whatsapps[:] = whatsapps[:4]
    fu, wa, q, before, owed = send.plan("na", today)
    assert len(wa) == 4 and owed - len(wa) == 11       # the other 11 are emailed


def test_reply_matching():
    from pipeline import replies
    def page(email, site, subject):
        return {"properties": {"Email": {"type": "email", "email": email},
                               "Website": {"type": "url", "url": site},
                               "Subject": {"type": "rich_text", "rich_text": [{"plain_text": subject}]}}}
    leads = {"info@acme-interiors.co.uk": page("info@acme-interiors.co.uk", "https://www.acme-interiors.co.uk", "Quick idea for Acme Interiors"),
             "hello@other.com": page("hello@other.com", "https://other.com", "A video idea for Other")}
    assert replies.match_lead(leads, "info@acme-interiors.co.uk", "x") == "info@acme-interiors.co.uk"
    assert replies.match_lead(leads, "john@acme-interiors.co.uk", "x") == "info@acme-interiors.co.uk"
    assert replies.match_lead(leads, "john.smith@gmail.com", "RE: Re: Quick idea for Acme Interiors") == "info@acme-interiors.co.uk"
    assert replies.match_lead(leads, "someone@gmail.com", "hello") is None


def test_auto_reply_detected():
    from email.message import EmailMessage
    from pipeline import replies
    m = EmailMessage(); m["Subject"] = "Re: project videos"
    assert replies.is_auto_reply(m, "I am out of the office with no access to email; returning Tuesday.")
    m2 = EmailMessage(); m2["Subject"] = "Re: project videos"
    assert not replies.is_auto_reply(m2, "Sounds interesting, can you send the audit?")


def test_ping_levels(monkeypatch):
    from pipeline import notify
    sent = []
    monkeypatch.setattr(notify, "push", lambda t, m, priority="default", tags="": sent.append((t, priority)))
    notify.action("Zoom booked with X", "m"); notify.fyi("UK done 25/25", "m")
    assert sent[0] == ("🔴 ACTION: Zoom booked with X", "urgent")
    assert sent[1] == ("UK done 25/25", "low")


def test_playbook_covers_every_intent():
    from pipeline import playbook
    assert playbook.normalize("interested") == "ready_to_talk"
    assert playbook.normalize("Wants Audit") == "wants_audit"
    assert playbook.normalize("nonsense") == "other"
    assert playbook.plan("wants_audit") == {"send": True, "status": "Interested", "days": 3, "ping": False}
    assert playbook.plan("not_now")["status"] == "Later"
    assert not playbook.plan("sensitive")["send"] and not playbook.plan("not_interested")["send"]
    for intent in playbook.PLAYBOOK:
        if intent not in ("not_interested", "sensitive", "other"):
            assert intent in playbook.REPLY_PROMPT
    f = dict(first="Tony", company="Clamroc", link="https://x.y/z", sender="Azeem")
    for t in playbook.NUDGES + [playbook.LATER_CHECKIN]:
        out = t.format(**f)
        assert "https://x.y/z" in out and "{" not in out


def test_new_reply_dedupe():
    from email.message import EmailMessage
    from pipeline import replies

    def page(status, last_id="", last_touch="2026-11-25"):
        def rt(v):
            return {"type": "rich_text", "rich_text": [{"plain_text": v}]}
        return {"properties": {"Status": {"type": "select", "select": {"name": status}},
                               "Last reply ID": rt(last_id),
                               "Last touch": {"type": "date", "date": {"start": last_touch}}}}
    m = EmailMessage(); m["Message-ID"] = "<a@x>"; m["Date"] = "Wed, 25 Nov 2026 02:20:00 +0000"
    assert replies.is_new_reply(page("Contacted"), m)
    assert not replies.is_new_reply(page("Interested", "<a@x>"), m)          # already answered
    assert replies.is_new_reply(page("Interested", "<old@x>"), m)            # a new message
    assert not replies.is_new_reply(page("Interested", "", "2026-11-25"), m)  # legacy lead, same day as our reply
    assert replies.is_new_reply(page("Interested", "", "2026-11-24"), m)


def test_wants_site_only_for_audit_like_replies():
    from pipeline import replies
    assert replies.wants_site("Yes please send the audit")
    assert not replies.wants_site("How much do you charge?")


def test_check_booking_ping(monkeypatch):
    from pipeline import notify, playbook
    sent = []
    monkeypatch.setattr(notify, "push", lambda t, m, priority="default", tags="": sent.append((t, m, priority)))
    notify.check_booking("Clamroc", "Audit sent.")
    assert sent[0][0] == "📅 CHECK: did Clamroc book?" and sent[0][2] == "high" and "Clamroc booked" in sent[0][1]
    assert playbook.plan("says_booked")["ping"] and "says_booked" in playbook.REPLY_PROMPT


def test_dropped_connection_reconnects_not_pauses(monkeypatch):
    import smtplib
    from pipeline import send
    monkeypatch.setattr(send.time, "sleep", lambda s: None)
    expired = smtplib.SMTPServerDisconnected("(421, b'4.7.0 Connection expired, try reconnecting.')")
    assert send.is_dropped(expired) and not send.is_limit(expired)
    assert send.is_dropped(smtplib.SMTPSenderRefused(421, b"4.7.0 Connection expired, try reconnecting", "x"))
    assert send.is_limit(smtplib.SMTPDataError(550, b"5.4.5 Daily user sending limit exceeded"))
    assert send.is_limit(smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted"))

    sent, logins = [], []

    class FakeSMTP:
        def __init__(self, fail_first):
            self.fail_first = fail_first
        def send_message(self, msg):
            if self.fail_first:
                self.fail_first = False
                raise expired
            sent.append(msg["To"])
        def quit(self):
            pass

    def connect():
        logins.append(1)
        return FakeSMTP(fail_first=len(logins) == 1)   # first session is stale

    m = send.Mailer(connect=connect)
    m.send("a@shop.com", "Hi", "body")
    m.send("b@shop.com", "Hi", "body")
    assert sent == ["a@shop.com", "b@shop.com"] and len(logins) == 2 and m.reconnects == 1


def test_real_limit_is_not_retried(monkeypatch):
    import smtplib
    import pytest
    from pipeline import send
    monkeypatch.setattr(send.time, "sleep", lambda s: None)
    limit = smtplib.SMTPDataError(550, b"5.4.5 Daily user sending limit exceeded")

    class Limited:
        def send_message(self, msg):
            raise limit
        def quit(self):
            pass

    m = send.Mailer(connect=Limited)
    with pytest.raises(smtplib.SMTPDataError):
        m.send("a@shop.com", "Hi", "body")
    assert m.reconnects == 0


def test_uae_mobiles_count_as_whatsapp():
    html = ('<a href="tel:+971501234567">Call</a> Office 04 123 4567. Mobile: 055 765 4321 '
            '<a href="tel:00971-52-111-2222">x</a> UK +44 7700 900123')
    _, was, _ = scrape.extract_contacts(html, "https://fitout.ae", "UAE")
    assert was == ["971501234567", "971521112222", "971557654321"]   # landline and UK number ignored
    _, was_uk, _ = scrape.extract_contacts(html, "https://studio.co.uk", "UK")
    assert was_uk == ["447700900123"]                                 # a UK site keeps only the UK mobile


def test_uk_and_au_mobiles_count_as_whatsapp():
    uk = ("Call 020 7946 0958 or mobile 07700 900123. Also +44 (0)7911 123 456, 0044 7400-123-456. "
          "Order ref 1234077001234567 and tel:01632 960123")
    _, was, _ = scrape.extract_contacts(uk, "https://studio.co.uk", "UK")
    assert was == ["447700900123", "447911123456", "447400123456"]   # landlines and long digit runs ignored
    au = "Office (02) 9374 4000. Mobile 0412 345 678, +61 423 456 789. ABN 51 824 753 556"
    _, was_au, _ = scrape.extract_contacts(au, "https://studio.com.au", "Australia")
    assert was_au == ["61412345678", "61423456789"]
    _, was_us, _ = scrape.extract_contacts(uk + au, "https://studio.com", "US")
    assert was_us == []                                               # US stays on email


def test_uae_overflow_split_keeps_100(monkeypatch):
    import datetime as dt
    from pipeline import config, send
    assert sum(send.overflow_share(r, 25) for r in config.OVERFLOW_TO) == 25
    assert send.overflow_share("uae", 25) == 0 and send.overflow_share("uk", 0) == 0
    assert [send.overflow_share(r, 10) for r in config.OVERFLOW_TO] == [4, 3, 3]

    def fake_query(db, f):
        t = str(f)
        if "Outreach day', 'date': {'equals'" in t:
            return [1] * 3                      # UAE contacted 3 today
        return [{"properties": {}}] * 2 if "WhatsApp" in t else []   # 2 UAE WhatsApp still queued
    monkeypatch.setattr(send.notion, "query", fake_query)
    monkeypatch.setattr(send.notion, "read", lambda p, k: "")
    assert send.uae_shortfall(dt.date(2026, 11, 26)) == 20
    monkeypatch.setattr(send.config, "region_today", lambda r: dt.date(2026, 11, 26))
    assert send.daily_goal("na") == 25 + 7 and send.daily_goal("uae") == 25


def test_overpass_extras_fail_but_main_search_works(monkeypatch):
    calls = []

    class R:
        def __init__(self, code, data=None):
            self.status_code, self._d = code, data
        def json(self):
            return self._d

    def fake_post(url, data, headers, timeout):
        calls.append(data["data"])
        if '"shop"="furniture"' in data["data"]:
            return R(400)                                  # the extra UAE query fails everywhere
        return R(200, {"elements": [{"tags": {"name": "Arc Studio", "office": "architect",
                                              "website": "arc.ae", "phone": "+971 50 123 4567"}}]})
    monkeypatch.setattr(scrape.requests, "post", fake_post)
    monkeypatch.setattr(scrape.time, "sleep", lambda s: None)
    out = scrape.overpass_businesses(25.2, 55.3, 20000, "UAE")
    assert [b["name"] for b in out] == ["Arc Studio"]
    assert out[0]["osm_whatsapp"] == ["971501234567"]
    assert not any('"shop"="furniture"' in q for q in calls[:1])   # main query has no extras


# ---------- 29 Nov 2026: links can never go out broken; UAE web search ----------
def test_link_tidy_puts_link_alone_without_punctuation():
    from pipeline import links
    link = "https://calendly.com/monitizestudio/30min"
    for bad in (f"Grab a time here: {link}.", f"Book here ({link}).", f"[book a call]({link})",
                f"Pick a slot <{link}>, see you then"):
        out = links.tidy(f"Hi Tony,\n\n{bad}\n\nAzeem")
        assert links.find(out) == [link]
        assert f"\n\n{link}\n\n" in out, out
        assert link + "." not in out and link + ")" not in out


def test_link_problems_blocks_invented_and_dead_links(monkeypatch):
    from pipeline import links
    link = "https://calendly.com/monitizestudio/30min"
    monkeypatch.setattr(links, "works", lambda u, tries=2: u == link)
    assert links.problems(f"x\n{link}\n", {link}) == []
    assert links.problems("watch: https://drive.google.com/video", {link})[0].startswith("link not allowed")
    assert links.problems("https://dead.example.com/x", None)[0].startswith("link does not open")


def test_reply_with_broken_booking_link_is_held(monkeypatch):
    from pipeline import replies, links
    monkeypatch.setattr(replies, "BOOKING_LINK", "https://calendly.com/x/30min")
    monkeypatch.setattr(links, "works", lambda u, tries=2: False)
    monkeypatch.setattr(replies.notify, "action", lambda *a, **k: None)
    replies._link_state.clear()
    body, issues = replies.ready("Book: https://calendly.com/x/30min.", {"https://calendly.com/x/30min"})
    assert issues and "https://calendly.com/x/30min." not in body
    replies._link_state.clear()


def test_possessive_and_no_links_in_first_email():
    f = messages.fields("CLAMROC Constructions", "Tony", "Remodeling", "Gold Coast",
                        "Saw your award. https://example.com/award")
    subject, body = messages.first_email(f, "Remodeling")
    assert subject == "CLAMROC Constructions' project videos"
    assert "Constructions's" not in body and "http" not in body
    for tpl in list(config.EMAIL_1.values()) + [config.EMAIL_2, config.EMAIL_3, config.WHATSAPP_1]:
        assert "http" not in tpl and "{company}'s" not in tpl


def test_web_search_parsing_and_rotation():
    import datetime as d
    got = ai.parse_search_lines("1. **Bluehaus** | https://www.bluehausgroup.com/\n"
                                "Houzz | https://www.houzz.ae/pro/x\nnot a result\nB - www.b-studio.ae.")
    assert got == [("Bluehaus", "https://bluehausgroup.com"), ("B", "https://b-studio.ae")]
    a = find.search_terms("UAE", "Dubai", d.date(2026, 11, 29))
    b = find.search_terms("UAE", "Dubai", d.date(2026, 11, 30))
    assert len(a) == config.WEB_SEARCH_PER_CITY and a != b
    assert find.search_terms("UK", "London") == []


def test_whatsapp_numbers_e164_mobiles_only():
    w = scrape.whatsapp_number
    assert w("+9297641733", "US") == "19297641733"          # 29 Nov batch: missing +1
    assert w("+7863763586", "US") == "17863763586"
    assert w("+9718005454", "UAE") is None                  # UAE toll-free
    assert w("+97142322228", "UAE") is None                 # Dubai landline
    assert w("050 123 4567", "UAE") == "971501234567"
    assert w("07700 900123", "UK") == "447700900123"
    assert w("+44 20 7123 4567", "UK") is None              # London landline
    assert w("0412 345 678", "Australia") == "61412345678"
    assert w("07 5575 2149", "Australia") is None           # Gold Coast landline
    assert w("1-800-555-1234", "US") is None                # US toll-free
    assert scrape.whatsapp_numbers(["9297641733", "19297641733", "97142322228"], "US") == ["19297641733"]


def test_landline_only_lead_goes_to_email():
    lead = {"name": "Arc", "website": "https://arc.ae", "niche": "Architecture", "city": "Dubai", "country": "UAE"}
    res = {"fit_score": 8, "fit_notes": "n", "first_name": "", "observation": "Saw the villa."}
    nums = scrape.whatsapp_numbers(["97142322228", "9718005454"], "UAE")
    props, ch = find.build_props(lead, res, {"emails": ["a@arc.ae"], "whatsapp": nums})
    assert ch == "Email" and "WhatsApp" not in props


def test_mixed_script_names_use_english_part():
    assert messages.display_name("Alrasikhoon Real Estate الراسخون للعقارات") == "Alrasikhoon Real Estate"
    assert messages.display_name("الراسخون") == "الراسخون"
    assert messages.display_name("Café Déco") == "Café Déco"


def test_directory_listing_parse():
    from pipeline import directory
    html = """<div class="card"><h2><a href="/winteriors-decor-llc-169070">Winteriors Decor LLC</a></h2>
    <p>Mobile : 055 8 ... 055 8545049</p><button data-url="https://www.winteriorsdecor.com">Website</button>
    <a href="/winteriors-decor-llc-169070#sendenquiry">Send Enquiry</a></div>
    <div class="card"><a href="/x-social-1111">X</a><button data-url="https://facebook.com/x">Website</button></div>"""
    got = directory.parse_listings(html, "Interior Design")
    assert len(got) == 1 and got[0]["name"] == "Winteriors Decor LLC"
    assert got[0]["website"] == "https://winteriorsdecor.com" and got[0]["niche"] == "Interior Design"
    assert scrape.whatsapp_numbers(got[0]["osm_whatsapp"], "UAE") == ["971558545049"]
    assert directory.city_slug("Ras Al Khaimah") == "ras-al-khaimah" and directory.city_slug("Dubai Marina") == "dubai"


def test_directory_name_clean():
    from pipeline import directory
    assert directory.clean_name("Risala Furniture and Interiors LLC Established: 2011 | More Info") == \
        "Risala Furniture and Interiors LLC"
    assert directory.clean_name("Modular Interiors LLC More Info") == "Modular Interiors LLC"


def test_deliverability_message_shape():
    from pipeline import send
    msg = send.build("a@b.com", "X's project videos", "Hi there,\n\nLine <one>.", "<abc@mail.gmail.com>")
    assert msg.is_multipart() and msg.get_content_type() == "multipart/alternative"
    assert msg["List-Unsubscribe"].startswith("<mailto:") and msg["In-Reply-To"] == "<abc@mail.gmail.com>"
    assert msg["Message-ID"] is None                       # Gmail sets its own
    html_part = msg.get_body(("html",)).get_content()
    assert "&lt;one&gt;" in html_part and config.OPT_OUT.replace("'", "&#x27;") in html_part
    for tpl in list(config.EMAIL_1.values()) + list(config.EMAIL_SUBJECT.values()) + [config.EMAIL_2]:
        assert "free" not in tpl.lower() and "quick idea" not in tpl.lower()


def test_old_queued_copy_is_rewritten_at_send():
    old = ("Hi Tony,\n\nSaw your 2022 award.\n\nMost remodeling businesses we look at have great work but post it "
           "as still photos, and Meta's algorithm now pushes video far harder.\n\nAzeem Danish\nMonetize Studio")
    subj, body = messages.refresh_first("Quick idea for CLAMROC Constructions' project videos", old,
                                        "CLAMROC Constructions", "Tony", "Remodeling", "Gold Coast")
    assert subj == "CLAMROC Constructions' project videos"
    assert body.startswith("Hi Tony,\n\nSaw your 2022 award.\n\n") and "algorithm" not in body
    custom = "Hi Tony, hand written."
    assert messages.refresh_first("Hello", custom, "C", "Tony", "Remodeling", "x") == ("Hello", custom)


def test_warmup_cap_steps(monkeypatch):
    import datetime as dt
    monkeypatch.delenv("EMAIL_WARMUP_START", raising=False)
    monkeypatch.setattr(config, "WARMUP_START", None)
    assert config.warmup_cap(dt.date(2026, 12, 1)) is None
    monkeypatch.setattr(config, "WARMUP_START", "2026-11-30")
    assert config.warmup_cap(dt.date(2026, 11, 30)) == 5
    assert config.warmup_cap(dt.date(2026, 12, 7)) == 10
    assert config.warmup_cap(dt.date(2026, 12, 28)) is None
    monkeypatch.setenv("EMAIL_WARMUP_START", "off")
    assert config.warmup_cap(dt.date(2026, 11, 30)) is None


def test_pdf_audit_parts():
    import datetime as dt
    from pipeline import audit
    assert audit.instagram_handle('<a href="https://www.instagram.com/p/xyz">x</a> '
                                  '<a href="https://instagram.com/clamroc_constructions/">ig</a>') == "clamroc_constructions"
    assert audit.instagram_handle("no links here") == ""
    og = '<meta property="og:description" content="1,234 Followers, 56 Following, 78 Posts - See Instagram photos">'
    assert audit.parse_og(og) == {"followers": 1234, "posts": 78}
    data = {"data": {"user": {"edge_followed_by": {"count": 900}, "biography": "Builders",
            "edge_owner_to_timeline_media": {"count": 40, "edges": [
                {"node": {"is_video": False, "taken_at_timestamp": 1795000000, "edge_liked_by": {"count": 10}}},
                {"node": {"is_video": True, "taken_at_timestamp": 1794000000, "edge_liked_by": {"count": 30}}}]}}}}
    prof = audit.parse_profile_json(data, today=dt.date(2026, 11, 29))
    facts = audit.instagram_facts("clamroc", prof)
    assert "Followers: 900" in facts and "1 are videos/Reels and 1 are photos" in facts and "Average likes" in facts
    assert "could not be loaded" in audit.instagram_facts("clamroc", None)
    pdf = audit.build_pdf("CLAMROC Constructions", "https://clamroc.com.au", "clamroc", {
        "summary": "Great work, shown as photos.", "website_working": ["Awards shown"], "website_gaps": ["No video"],
        "instagram_working": [], "instagram_gaps": ["Few Reels"], "plan": ["a", "b", "c"]})
    assert pdf.startswith(b"%PDF") and len(pdf) > 1500
    assert audit.filename("CLAMROC Constructions") == "CLAMROC-Constructions-growth-audit.pdf"


def test_first_email_offers_pdf_audit_and_old_video_offer_is_refreshed():
    f = messages.fields("Arc Studio", "Sam", "Interior Design", "London", "Saw the loft.")
    _, body = messages.first_email(f, "Interior Design")
    assert "audit of how Arc Studio" in body and 'reply "yes"' in body and "video audit" not in body
    old = ("Hi Sam,\n\nSaw the loft.\n\nMost interior design firms I look at post great work as still photos.\n\n"
           "Would it help if I recorded a 2-minute video audit of Arc Studio's Instagram, showing what I'd change?")
    _, new = messages.refresh_first("Arc Studio's project videos", old, "Arc Studio", "Sam", "Interior Design", "London")
    assert 'reply "yes"' in new and new.startswith("Hi Sam,\n\nSaw the loft.")


def test_pdf_audit_never_guesses_instagram(monkeypatch):
    from pipeline import audit
    page = {"properties": {"Website": {"url": "https://x.com"}}}
    monkeypatch.setattr(audit.notion, "read", lambda p, k: {"Business": "X Co", "Message": "Hi Tony, hi"}.get(k, ""))
    monkeypatch.setattr(audit.scrape, "fetch_site", lambda s: {"text": "site"})
    monkeypatch.setattr(audit, "find_instagram", lambda s: "xco")
    monkeypatch.setattr(audit, "instagram_profile", lambda h: None)
    monkeypatch.setattr(audit, "write_audit", lambda *a: {"email": "Hi", "plan": ["a"], "summary": "s",
                        "instagram_working": ["invented"], "instagram_gaps": ["no Reels in feed"]})
    email, pdf, name, note = audit.make(page)
    assert pdf.startswith(b"%PDF") and "not available" in note


def test_yes_to_audit_gets_call_offer():
    from pipeline import audit
    html = ('<a href="https://www.instagram.com/clamroc/">i</a><a href="https://facebook.com/clamroc">f</a>'
            '<a href="https://www.facebook.com/sharer/sharer.php?u=x">share</a><a href="https://www.linkedin.com/company/clamroc">l</a>')
    assert audit.socials_in(html) == ["Instagram", "Facebook", "LinkedIn"]
    body = audit.call_offer_email("Tony", ["Instagram", "Facebook", "LinkedIn"], "https://www.clamroc.com.au/",
                                  "https://calendly.com/x/30min", "Azeem")
    assert body.startswith("Hi Tony,") and "business representative" in body and "15-minute call" in body
    assert "your socials (Instagram, Facebook and LinkedIn)" in body and "your website (clamroc.com.au)" in body
    assert "double your sales" in body and "\n\nhttps://calendly.com/x/30min\n\n" in body
    assert "your social media presence" in audit.call_offer_email("Sam", [], "", "L", "Azeem")


# ---------- 30 Nov 2026: UK (Thomson Local) and Australia (True Local) directories ----------
def test_thomson_local_parse():
    from pipeline import directory
    html = """<ul><li class="listing clearFix " data-listing-type="free"><ul class="listingHeader">
    <li class="listingHeadLink blue1BG website"><div class="spacer"><a href="http://www.helmanis.co.uk" target="_blank">Website</a></div></li></ul>
    <div class="details"><a class="name" href="/search/interior-designers/london/helmanis/3398538/07966197387">
    <h2 class="businessName" itemprop="name">Helmanis</h2></a>
    <a href="tel:07966197387" class="phoneCont">07966 197387</a><div class="phoneCont" data-yext="phone">07966 197387</div></div></li>
    <li class="listing clearFix "><ul class="listingHeader"><li class="website"><span class="disabled">Website</span></li></ul>
    <h2 class="businessName">No Site Ltd</h2><a href="tel:02071002965">020 7100 2965</a></li></ul>"""
    got = directory.parse_thomson(html, "Interior Design")
    assert [b["name"] for b in got] == ["Helmanis"] and got[0]["website"] == "https://helmanis.co.uk"
    assert scrape.whatsapp_numbers(got[0]["osm_whatsapp"], "UK") == ["447966197387"]
    assert directory.category_url("UK", "London", "architects", 3) == \
        "https://www.thomsonlocal.com/search/architects/london?page=3"


def test_truelocal_parse():
    from pipeline import directory
    html = """<div class="result" id="lid-1"><div class="v-card"><h2 class="n"><a class="business-name" href="/x/tlp/a-1">
    <span>Affective Building Services</span></a></h2><div class="listing-ctas">
    <a class="srp-cta-link serpbpp-cta tl-website-cta" href="https://affectivebuilding.com.au">Visit Website</a></div>
    <div class="phones phone primary">(02) 9674 3380</div></div></div>
    <div class="result" id="lid-2"><h2 class="n"><a class="business-name" href="/y"><span>Mettro Interiors</span></a></h2>
    <a class="tl-website-cta" href="http://www.mettro.com.au">Visit Website</a><div class="phones phone primary">0421 756 841</div></div>
    <div class="result" id="lid-4"><a class="business-name"><span>TalentCode HR</span></a>
    <div class="categories"><a>Recruitment Agencies</a></div>
    <a class="tl-website-cta" href="https://talentcodehr.com.au">x</a><div class="phones">0400 111 222</div></div>
    <div class="result" id="lid-3"><a class="business-name"><span>Ad Only</span></a>
    <a class="tl-website-cta" href="https://www.yellow.com.au/product">x</a></div>"""
    got = directory.parse_truelocal(html, "Interior Design")
    assert [b["name"] for b in got] == ["Affective Building Services", "Mettro Interiors"]
    assert scrape.whatsapp_numbers(got[0]["osm_whatsapp"], "Australia") == []          # landline -> email
    assert scrape.whatsapp_numbers(got[1]["osm_whatsapp"], "Australia") == ["61421756841"]
    assert directory.category_url("Australia", "Gold Coast", "architects") == \
        "https://www.truelocal.com.au/find/architects/gold-coast-qld"
    assert 1 <= directory.page_for() <= 5


def test_warmup_does_not_stop_whatsapp_search():
    """1 Dec 2026: 50 queued email leads (unsendable under the warm-up) made UK/AU look fully stocked."""
    import datetime as dt
    assert config.first_email_room(dt.date(2026, 12, 1)) == 3        # cap 5, follow-ups may take 2
    # no warm-up: every queued lead counts, as before
    assert find.region_need("uk", 25, 5, 45, None) == (0, None)
    # warm-up: only 6 of the 45 queued email leads count -> look for 39 more, none of them email
    assert find.region_need("uk", 25, 5, 45, 3) == (39, 0)
    assert find.region_need("australia", 25, 0, 2, 3) == (48, 4)
    # 4 Dec 2026: US/Canada business numbers are WhatsApp candidates too, so they search like UK/AU
    assert find.region_need("na", 25, 0, 50, 3) == (44, 0)
    assert find.region_need("na", 25, 0, 1, 3) == (49, 5)
    r = find.Region("uk", 10, email_room=2)
    r.c["email"], r.c["whatsapp"] = 7, 3
    assert r.short == 5                                               # only 2 of the 7 emails count


def test_directory_pages_and_mobile_first():
    import datetime as dt
    from pipeline import directory
    day = dt.date(2026, 12, 1)
    first, wide = directory.pages_for("UK", 0, day), directory.pages_for("UK", 1, day)
    assert len(first) == 3 and len(wide) == 3 and not set(first) & set(wide)
    assert all(1 <= p <= config.DIRECTORY_MAX_PAGE for p in first + wide)
    assert len(directory.pages_for("UAE", 0, day)) == 3      # 4 Dec 2026: UAE pages too
    bs = [{"name": "Land", "osm_whatsapp": ["020 7946 0000"]}, {"name": "Mob", "osm_whatsapp": ["07700 900123"]}]
    assert [b["name"] for b in find.mobile_first(bs, "UK")] == ["Mob", "Land"]
    assert [b["name"] for b in find.mobile_first(bs, "US")] == ["Land", "Mob"]


# ---------- 4 Dec 2026: WhatsApp only + UAE fix ----------
def test_uae_listing_without_website_but_mobile_is_kept():
    from pipeline import directory
    html = """<div class="list">
    <div class="row box"><a href="/al-noor-joinery-123456"><h3>Al Noor Joinery LLC</h3> Established: 2012 | More Info</a>
      <p>Custom joinery and villa fit-outs across Dubai since 2012.</p>
      <span>Mobile :</span><a href="tel:+971501234567">050 1234567</a></div>
    <div class="row box"><a href="/landline-only-llc-654321"><h3>Landline Only LLC</h3></a>
      <a href="tel:+97143990226">04 3990226</a></div>
    </div>"""
    got = directory.parse_listings(html, "Interior Design")
    assert len(got) == 1
    b = got[0]
    assert b["name"] == "Al Noor Joinery LLC"
    assert b["website"] == directory.BASE + "/al-noor-joinery-123456"
    assert "villa fit-outs" in b["profile_text"]
    assert scrape.whatsapp_numbers(b["osm_whatsapp"], "UAE") == ["971501234567"]
    assert directory.category_url("UAE", "Dubai", "interior-fitouts", 3).endswith("/uae/dubai/interior-fitouts?page=3")


def _stub_find(monkeypatch, logged, created):
    from pipeline import notion
    monkeypatch.setattr(notion, "lead_exists", lambda w, e: False)
    monkeypatch.setattr(notion, "log_checked", lambda lead, result, reason="", *a, **k: logged.append((result, reason)))
    monkeypatch.setattr(notion, "create_lead", lambda props: created.append(props))
    monkeypatch.setattr(ai, "qualify", lambda lead, text: {"fit_score": 8, "fit_notes": "ok", "first_name": "",
                                                            "observation": "Saw your work."})
    monkeypatch.setattr(ai, "verdict", lambda res: ("Qualified", "fit"))


def test_whatsapp_only_skips_email_only_business(monkeypatch):
    logged, created = [], []
    _stub_find(monkeypatch, logged, created)
    monkeypatch.setattr(config, "WHATSAPP_ONLY", True)
    monkeypatch.setattr(scrape, "fetch_site", lambda site, country="": {
        "emails": ["hi@arc.com"], "whatsapp": [], "text": "x" * 500})
    reg = find.Region("na", 5, 0)
    biz = {"name": "Arc", "website": "https://arc.com", "niche": "Architecture", "osm_email": "", "osm_whatsapp": []}
    find.check_one(reg, "US", "Austin", biz, set())
    assert not created and reg.c["no_whatsapp"] == 1 and "no WhatsApp" in logged[0][1]


def test_whatsapp_only_keeps_uae_profile_lead_without_visiting_directory(monkeypatch):
    logged, created = [], []
    _stub_find(monkeypatch, logged, created)
    monkeypatch.setattr(config, "WHATSAPP_ONLY", True)
    monkeypatch.setattr(scrape, "fetch_site", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no visit")))
    reg = find.Region("uae", 5, 0)
    biz = {"name": "Al Noor Joinery LLC", "website": "https://www.yellowpages-uae.com/al-noor-joinery-123456",
           "niche": "Interior Design", "osm_email": "", "osm_whatsapp": ["050 1234567"],
           "profile_text": "Al Noor Joinery LLC. Established 2012. Custom joinery and villa fit-outs across Dubai. " * 3}
    find.check_one(reg, "UAE", "Dubai", biz, set())
    assert len(created) == 1 and created[0]["Channel"]["select"]["name"] == "WhatsApp"
    assert created[0]["WhatsApp"]["phone_number"] == "+971501234567"
    assert reg.c["whatsapp"] == 1 and reg.short == 4


def test_previously_checked_sites_are_skipped(monkeypatch):
    from pipeline import notion
    rows = [{"properties": {"Website": {"url": "https://a.com"}, "Result": {"select": {"name": "Too small"}}}},
            {"properties": {"Website": {"url": "https://b.com"}, "Result": {"select": {"name": "AI error"}}}}]
    monkeypatch.setattr(notion, "query", lambda db, f=None: rows)
    assert find.checked_before() == {"https://a.com"}


def test_send_does_nothing_in_whatsapp_only(monkeypatch):
    from pipeline import send
    monkeypatch.setattr(config, "WHATSAPP_ONLY", True)
    monkeypatch.setattr(send, "plan", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not plan")))
    send.run("uk")


def test_reply_is_handed_to_azeem_not_answered(monkeypatch):
    from pipeline import notion, notify, replies
    monkeypatch.setattr(config, "WHATSAPP_ONLY", True)
    updates, pings, sent = [], [], []
    monkeypatch.setattr(notion, "update_page", lambda pid, props: updates.append(props))
    monkeypatch.setattr(notify, "action", lambda t, m, tags="": pings.append(t))
    monkeypatch.setattr(replies, "send_reply", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(replies, "classify", lambda page, body, site="": {"intent": "wants_audit", "summary": "Yes please"})
    monkeypatch.setattr(replies, "_log", lambda page, line: notion.text(line))
    page = {"id": "p1", "properties": {"Business": {"type": "title", "title": [{"plain_text": "Arc"}]},
                                       "Status": {"type": "select", "select": {"name": "Contacted"}}}}
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["Subject"] = "Re: Arc's project videos"
    msg["Message-ID"] = "<1@x>"
    counts = {"auto": [], "held": [], "unsub": 0}
    replies.handle_reply(None, page, msg, "owner@arc.com", "yes", counts)
    assert not sent and updates[0]["Status"]["select"]["name"] == "Replied"
    assert updates[0]["Next follow-up"] == {"date": None} and "over to you" in pings[0]


def test_us_business_numbers_are_whatsapp_candidates():
    html = '<a href="tel:+13105550000">Call</a><p>Office (212) 555-1234, toll free 1-800-555-1212</p>'
    _, was, _ = scrape.extract_contacts(html, "https://arc.com", "US")
    assert was == ["13105550000", "12125551234"]
    lead = {"name": "Arc", "website": "https://arc.com", "niche": "Architecture", "city": "Austin", "country": "US"}
    res = {"fit_score": 8, "fit_notes": "good", "first_name": "", "observation": "Saw the loft."}
    props, ch = find.build_props(lead, res, {"emails": [], "whatsapp": was})
    assert ch == "WhatsApp" and props["Fit notes"]["rich_text"][0]["text"]["content"].startswith("WhatsApp unverified")


def test_continuation_rounds_read_further_pages():
    import datetime as dt
    from pipeline import directory
    day = dt.date(2026, 12, 4)
    first = directory.pages_for("UAE", 0, day)
    directory.ROUND = 1
    try:
        nxt = directory.pages_for("UAE", 0, day)
    finally:
        directory.ROUND = 0
    assert not set(first) & set(nxt)


def test_map_server_error_page_tries_the_next_server(monkeypatch):
    """21-23 Dec 2026: a busy server answered HTTP 200 with an error page and the whole city was lost."""
    asked = []

    class R:
        status_code = 200

        def __init__(self, ok):
            self.ok = ok

        def json(self):
            if not self.ok:
                raise ValueError("Expecting value: line 1 column 1 (char 0)")
            return {"elements": []}

    def fake_post(url, **kw):
        asked.append(url)
        return R(len(asked) > 1)
    monkeypatch.setattr(scrape.requests, "post", fake_post)
    assert scrape._ask_overpass("q", scrape.time.time() + 60) == {"elements": []}
    assert asked == scrape.OVERPASS_SERVERS[:2]


def _run_find(monkeypatch, search):
    """One WhatsApp night for the US where `search` stands in for the map; returns the logged runs."""
    logged = []
    monkeypatch.setattr(config, "WHATSAPP_ONLY", True)
    monkeypatch.setattr(config, "SOURCES", ["map"])
    monkeypatch.setattr(find, "queued_ready", lambda *a: 0)
    monkeypatch.setattr(find, "checked_before", lambda: {"https://arc.com"})
    monkeypatch.setattr(find.scrape, "overpass_businesses", search)
    monkeypatch.setattr(find.notion, "log_run", lambda *a: logged.append(a))
    return logged


def test_night_with_nothing_new_is_not_a_crash(monkeypatch):
    logged = _run_find(monkeypatch, lambda *a: [{"name": "Arc", "website": "https://arc.com", "osm_whatsapp": []}])
    find.run(only="na")
    assert logged[0][4] == "Partial" and logged[0][5].startswith(find.RAN_DRY)


def test_night_with_every_source_down_still_fails(monkeypatch):
    import pytest

    def down(*a):
        raise RuntimeError("HTTP 502")
    logged = _run_find(monkeypatch, down)
    with pytest.raises(RuntimeError, match="No businesses could be checked"):
        find.run(only="na")
    assert logged[0][4] == "Failed"


def test_australian_directory_stops_when_pages_repeat(monkeypatch):
    from pipeline import directory
    asked = []

    class R:
        status_code, text = 200, ""
    monkeypatch.setattr(directory, "_blocked", set())
    monkeypatch.setattr(directory, "_get", lambda url: asked.append(url) or R())
    monkeypatch.setattr(directory.time, "sleep", lambda s: None)
    monkeypatch.setitem(directory.PARSERS, "Australia", lambda html, niche: [{"website": f"https://{niche}.au"}])
    monkeypatch.setitem(config.DIRECTORY_CATEGORIES, "Australia", [("architects", "Architecture")])
    assert len(directory.businesses("Australia", "Geelong")) == 1
    assert len(asked) == 2 and "geelong-vic" in asked[0]


def test_every_australian_city_has_a_state():
    from pipeline import directory
    assert set(config.CITIES["Australia"]) <= set(directory.AU_STATE)
