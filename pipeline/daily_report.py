"""Daily WhatsApp report to Azeem's phone (Azeem, 22 Dec 2026: "every single day: how many leads GitHub generated,
how many WhatsApp numbers we collected, how many were available, and how many messages were sent, by region").

Runs in GitHub Actions every morning at 9:30 AM Karachi (all regions' send days are over by then), no Claude.
Reads Notion only, so it works whatever the laptop is doing, and sends one ntfy ping for YESTERDAY:
- Lead finder (nightly GitHub search): businesses checked, how many had a WhatsApp number, new leads saved.
- Laptop sender: first messages delivered, follow-ups, dead numbers (not on WhatsApp: never counted in the
  target), replies, and the queue left. Region comes from the phone number.
"""
import argparse
import datetime as dt
import re
from zoneinfo import ZoneInfo

from . import config, notify, notion

HOME_TZ = ZoneInfo("Asia/Karachi")
REGIONS = [("971", "UAE"), ("44", "UK"), ("61", "AU"), ("92", "PK"), ("1", "US")]
ORDER = ["PK", "UAE", "UK", "US", "AU", "Other"]
COUNTRY = {"UAE": "UAE", "UK": "UK", "US": "US", "Canada": "US", "Australia": "AU", "Pakistan": "PK"}


def region(phone, country=""):
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("03") and len(digits) == 11:
        digits = "92" + digits[1:]
    for prefix, name in REGIONS:
        if digits.startswith(prefix):
            return name
    return COUNTRY.get(country or "", "Other")


def _on(prop, day):
    return {"property": prop, "date": {"equals": day}}


def count_by(rows, key):
    out = {}
    for r in rows:
        k = key(r)
        out[k] = out.get(k, 0) + 1
    return out


def line(counts):
    parts = [f"{r} {counts[r]}" for r in ORDER if counts.get(r)]
    return f"{sum(counts.values())}" + (f" ({', '.join(parts)})" if parts else "")


def build(day):
    """The report text for one day (ISO date)."""
    lead_region = lambda p: region(notion.read(p, "WhatsApp") or "", notion.read(p, "Country") or "")  # noqa: E731
    checked = notion.query(config.CHECKED_DB, _on("Date", day))
    chk_region = lambda p: COUNTRY.get(notion.read(p, "Country") or "", "Other")  # noqa: E731
    had_wa = [p for p in checked if (p["properties"].get("Had WhatsApp") or {}).get("checkbox")]
    wa = {"property": "Channel", "select": {"equals": "WhatsApp"}}
    saved = notion.query(config.LEADS_DB, {"and": [wa, _on("Date found", day)]})
    first = notion.query(config.LEADS_DB, {"and": [wa, _on("Date contacted", day)]})
    touched = notion.query(config.LEADS_DB, {"and": [wa, _on("Last touch", day)]})
    followups = [p for p in touched if (notion.read(p, "Status") == "Contacted" and (notion.read(p, "Touches") or 0) >= 2
                                        and (notion.read(p, "Date contacted") or "")[:10] != day)]
    dead_numbers = [p for p in touched if notion.read(p, "Status") == "Bounced"]
    replies = notion.query(config.LEADS_DB, {"and": [wa, _on("Date replied", day)]})
    queued = notion.query(config.LEADS_DB, {"and": [wa, {"property": "Status", "select": {"equals": "Queued"}}]})
    d = dt.date.fromisoformat(day)
    return (f"{d:%a %d %b}\n"
            f"FINDER: checked {line(count_by(checked, chk_region))}; with WhatsApp {line(count_by(had_wa, chk_region))}; "
            f"new leads saved {line(count_by(saved, lead_region))}.\n"
            f"SENT: first messages {line(count_by(first, lead_region))}; follow-ups {line(count_by(followups, lead_region))}.\n"
            f"Dead numbers (not counted) {line(count_by(dead_numbers, lead_region))}. "
            f"Replies {line(count_by(replies, lead_region))}.\n"
            f"Queue left {line(count_by(queued, lead_region))}.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="", help="YYYY-MM-DD (blank = yesterday, Karachi time)")
    day = ap.parse_args().day or (dt.datetime.now(HOME_TZ).date() - dt.timedelta(days=1)).isoformat()
    text = build(day)
    print(text)
    notify.fyi("📊 WhatsApp daily report", text)


if __name__ == "__main__":
    main()
