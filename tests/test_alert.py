from pipeline import alert


def text(v):
    return {"type": "rich_text", "rich_text": [{"plain_text": v}]}


def row(kind, title, message, test=False, created="1"):
    return {"id": title, "created_time": created, "properties": {
        "Kind": {"type": "select", "select": {"name": kind}}, "Title": text(title), "Message": text(message),
        "Test": {"type": "checkbox", "checkbox": test}}}


def test_only_reports_are_silent():
    silent = {k for k in alert.KINDS if alert.body(k)["priority"] == alert.SILENT}
    assert silent == {"WhatsApp report", "LinkedIn report", "Emails sent", "Daily report"}


def test_no_lead_details_on_the_public_channel(monkeypatch):
    monkeypatch.setattr(alert.config, "NTFY_TOPIC", "old")
    b = alert.body("LinkedIn number", "Sara shared her number", "Dubai\n+971500000000")
    assert b["topic"] == "old" and "Sara" not in str(b) and "971" not in str(b)
    r = alert.body("LinkedIn report", "LinkedIn done, 6:31 to 6:52 AM", "15 invites sent\n1 reply answered (Sara, Dubai)")
    assert r["message"] == "15 invites sent\n1 reply answered"
    p = alert.body("LinkedIn number", "Sara shared her number", "+971500000000", channel="new")
    assert p["topic"] == "new" and "971" in p["message"]


def test_backup_text_survives_notion_being_down(monkeypatch):
    posted = []
    monkeypatch.setattr(alert.config, "NTFY_TOPIC", "old")
    monkeypatch.setattr(alert.notion, "private_channel", lambda: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(alert, "post", lambda b: posted.append(b) or True)
    monkeypatch.setattr("sys.argv", ["alert", "--kind", "Laptop off"])
    alert.main()
    assert posted[0]["topic"] == "old" and posted[0]["title"] == "Open Chrome on your laptop"


def test_waiting_rows_go_out_once_and_logs_stay_clean(monkeypatch, capsys):
    rows = [row("Meeting booked", "Meeting with Omar", "Tuesday 4 PM", test=True, created="2"),
            row("QR scan", "WhatsApp needs a new QR scan", "", created="1"), row("Nonsense", "x", "y", created="3")]
    posted, marked = [], {}
    monkeypatch.setattr(alert.notion, "query", lambda db, f=None: rows if "To send" in str(f) else [])
    monkeypatch.setattr(alert.notion, "update_page", lambda i, p: marked.update({i: p["Status"]["select"]["name"]}))
    monkeypatch.setattr(alert.time, "sleep", lambda s: None)
    monkeypatch.setattr(alert.config, "NTFY_TOPIC", "old")

    class R:
        status_code = 200
    monkeypatch.setattr(alert.requests, "post", lambda url, json, timeout: posted.append(json) or R())
    assert alert.send_waiting() == (2, 1)
    assert [p["title"] for p in posted] == ["WhatsApp needs a new QR scan", "TEST: Meeting with Omar"]
    assert marked == {"WhatsApp needs a new QR scan": "Sent", "Meeting with Omar": "Sent", "x": "Failed"}
    assert "Omar" not in capsys.readouterr().out
