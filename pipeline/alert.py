"""Azeem's phone alerts (25 Dec 2026). One queue, a few fixed kinds, plain wording.

This repo is public, so anyone can read the workflow logs and inputs. Lead names, numbers and replies therefore
never go through GitHub: Claude writes the alert into the private Notion table "Phone alerts" (Status "To send")
and starts alert.yml, which runs this file. It sends every waiting row, marks it Sent, and prints counts only.

    python -m pipeline.alert                      send every "To send" row
    python -m pipeline.alert --kind "Laptop off"  send that kind's fixed text (backup for when Notion is down)

Private channel: the first ntfy channel name was published in this repo, so anyone could open it. Until a private
channel is stored in Notion (row with Status "Setting", channel name in Message), alerts that name a person go
out as a general sentence instead. Test rows use made-up names, so they are always sent as written.
"""
import argparse
import datetime as dt
import re
import time

import requests

from . import config, notion

LOUD, SILENT = 5, 2
# kind -> (priority, ntfy emoji tag, fixed title, fixed text that names nobody)
KINDS = {
    "Laptop off": (LOUD, "red_circle", "Open Chrome on your laptop", "A run couldn't start."),
    "WhatsApp warning": (LOUD, "red_circle", "WhatsApp stopped us", "Don't send anything yet."),
    "QR scan": (LOUD, "red_circle", "WhatsApp needs a new QR scan", "Open WhatsApp Web on your laptop and scan the code."),
    "Needs you": (LOUD, "red_circle", "Question for you", "Open the project chat to answer it."),
    "LinkedIn number": (LOUD, "green_circle", "New number from LinkedIn",
                        "A lead shared their number. Open Leads in Notion to see it."),
    "Meeting booked": (LOUD, "green_circle", "Meeting booked", "Open Leads in Notion to see who and when."),
    "Interested lead": (LOUD, "green_circle", "A lead sounds interested", "Open Leads in Notion to see who."),
    "WhatsApp report": (SILENT, "white_check_mark", "WhatsApp done", "The numbers are in Notion."),
    "LinkedIn report": (SILENT, "white_check_mark", "LinkedIn done", "The numbers are in Notion."),
    "Emails sent": (SILENT, "email", "Emails sent", "The numbers are in Notion."),
    "Daily report": (SILENT, "bar_chart", "Today's report", "The numbers are in Notion."),
}
NAMES_PEOPLE = {"Needs you", "LinkedIn number", "Meeting booked", "Interested lead", "WhatsApp report"}


def body(kind, title="", message="", channel="", test=False):
    """The ntfy request for one alert."""
    priority, tag, fixed_title, fixed_message = KINDS[kind]
    title, message = title.strip() or fixed_title, message.strip() or fixed_message
    if not channel and not test:
        if kind in NAMES_PEOPLE:
            title, message = fixed_title, fixed_message
        else:
            message = re.sub(r" *\([^()\n]*\)", "", message) if kind == "LinkedIn report" else message
    if test and not title.upper().startswith("TEST"):
        title = f"TEST: {title}"
    return {"topic": channel or config.NTFY_TOPIC, "title": title[:120], "message": message[:1000],
            "priority": priority, "tags": [tag]}


def post(payload):
    """True if ntfy accepted it. Prints no alert text: the logs are public."""
    if not payload["topic"]:
        print("no ntfy channel set")
        return False
    try:
        r = requests.post("https://ntfy.sh/", json=payload, timeout=15)
    except requests.RequestException as e:
        print(f"ntfy not reachable: {type(e).__name__}")
        return False
    print(f"ntfy HTTP {r.status_code}, priority {payload['priority']}")
    return r.status_code < 400


def send_waiting():
    """Send every waiting row, oldest first. Returns (sent, failed)."""
    rows = notion.query(config.ALERTS_DB, {"property": "Status", "select": {"equals": "To send"}})
    rows.sort(key=lambda p: p.get("created_time", ""))
    channel = notion.private_channel() if rows else ""
    sent = failed = 0
    for page in rows:
        kind = notion.read(page, "Kind")
        ok = kind in KINDS and post(body(kind, notion.read(page, "Title") or "", notion.read(page, "Message") or "",
                                         channel, bool(notion.read(page, "Test"))))
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        notion.update_page(page["id"], {"Status": notion.select("Sent" if ok else "Failed"),
                                        "Sent at": {"date": {"start": now}}})
        sent, failed = sent + bool(ok), failed + (not ok)
        time.sleep(1)                       # keeps them in order on the phone
    return sent, failed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", default="", help="send this kind's fixed text without reading Notion")
    kind = ap.parse_args().kind
    if kind and kind != "Waiting alerts":
        try:
            channel = notion.private_channel()
        except Exception:                   # Notion is down: the old channel still works as the backup
            channel = ""
        if not post(body(kind, channel=channel)):
            raise SystemExit(1)
        return
    sent, failed = send_waiting()
    print(f"alerts sent {sent}, failed {failed}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
