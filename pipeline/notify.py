"""Phone alerts through ntfy (free app). Silently skips if no topic is set.

Sent as JSON so titles can carry emojis (an emoji in an HTTP header used to crash the run).
A failed alert never stops the real work.

Two kinds of ping, so Azeem can ignore everything except the red ones when busy:
- action(): 🔴 "ACTION" title, urgent priority (loud). ONLY when Azeem must do something now:
  a real person replied and needs him, a Zoom was booked, Gmail paused sending.
- fyi(): low priority (silent), for progress: runs started/finished, leads found, auto-handled replies,
  crashes (Claude fixes those, not Azeem).
Auto-replies, out-of-office, bounces and "not interested" send NO ping at all (logged in Notion only).
"""
import datetime as dt

import requests

from . import config, notion

PRIORITY = {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5, "max": 5}


def payload(title, message, priority="default", tags=""):
    return {
        "topic": config.NTFY_TOPIC,
        "title": config.redact(title),
        "message": config.redact(message),
        "priority": PRIORITY.get(str(priority), 3),
        "tags": [t.strip() for t in str(tags).split(",") if t.strip()],
    }


def push(title, message, priority="default", tags=""):
    body = payload(title, message, priority, tags)
    if not config.NTFY_TOPIC:
        print(f"[notify] {body['title']}: {body['message']}")
        return
    try:
        body["topic"] = notion.private_channel() or body["topic"]
    except Exception as e:
        print(f"[notify] private channel not readable: {type(e).__name__}")
    try:
        r = requests.post("https://ntfy.sh/", json=body, timeout=15)
        if r.status_code >= 400:
            print(f"[notify] ntfy said HTTP {r.status_code}: {r.text[:120]}")
    except Exception as e:
        print(f"[notify] failed: {config.redact(e)[:150]}")


def action(title, message, tags="rotating_light"):
    """Azeem must act. Loud."""
    push(f"🔴 ACTION: {title}", message, priority="urgent", tags=tags)


def alert(kind, title, message):
    """One of the fixed kinds of pipeline/alert.py, straight from a GitHub run. Also saved in the Notion table
    "Phone alerts". Wording rules: project file alerts/phone-alerts.md. Never raises, prints no text."""
    from . import alert as alerts
    try:
        day_ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=20)).isoformat(timespec="seconds")
        if notion.query(config.ALERTS_DB, {"and": [{"property": "Title", "title": {"equals": title}},
                                                   {"property": "Sent at", "date": {"on_or_after": day_ago}}]}):
            return                              # one alert for one problem
        ok = alerts.post(alerts.body(kind, title, message, notion.private_channel()))
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        notion._req("POST", "/pages", json={"parent": {"database_id": config.ALERTS_DB}, "properties": {
            "Title": notion.title(title), "Message": notion.text(message), "Kind": notion.select(kind),
            "Status": notion.select("Sent" if ok else "Failed"), "Sent at": {"date": {"start": now}}}})
    except Exception as e:
        print(f"[notify] alert failed: {type(e).__name__}")


def fyi(title, message, tags=""):
    """Progress only, nothing to do. Silent."""
    push(title, message, priority="low", tags=tags)
