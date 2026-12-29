"""One silent "Emails sent" alert on Azeem's phone for each day cold emails were due (Azeem, 29 Dec 2026).

    20 emails sent, Mon 28 Dec
    UK 8
    US and Canada 12
    2 addresses didn't work
    No replies yet

A sending day starts in Australia (2 AM Karachi) and ends when New York closes (3 AM the next night). GitHub starts
runs late, so every reply check calls this: the first one after the day has closed sends the alert, and its row in
the Notion table "Phone alerts" stops a second one. Weekends and holidays have no emails and no alert.
Logs are public: print no alert text.
"""
import datetime as dt
import re
from zoneinfo import ZoneInfo

from . import alert, config, notion, send

KIND = "Emails sent"
LAST_REGION = config.EMAIL_ORDER[-1]
NAMES = {"australia": "Australia", "uae": "UAE", "uk": "UK", "na": "US and Canada"}
MAX_AGE_DAYS = 3               # a report later than this is no news any more


def last_closed_day(now):
    """The latest day with emails due that is over in every region, or None."""
    local = now.astimezone(ZoneInfo(config.REGION_TZ[LAST_REGION]))
    day = local.date() if local.hour >= config.EMAIL_HOURS[1] else local.date() - dt.timedelta(days=1)
    for back in range(MAX_AGE_DAYS):
        if config.email_cap(day - dt.timedelta(days=back)):
            return day - dt.timedelta(days=back)
    return None


def label(day):
    return f"{day:%a} {day.day} {day:%b}"


def already_sent(day):
    return bool(notion.query(config.ALERTS_DB, {"and": [
        {"property": "Title", "title": {"contains": label(day)}}, {"property": "Kind", "select": {"equals": KIND}},
        {"property": "Status", "select": {"equals": "Sent"}}]}))


def _count(n, one, many):
    return [f"{n} {one if n == 1 else many}"] if n else []


def build(day):
    """(title, message) for one sending day."""
    iso = day.isoformat()
    runs = notion.query(config.RUNS_DB, {"and": [{"property": "Channel", "select": {"equals": "Directories send"}},
                                                 {"property": "Run", "title": {"contains": iso}}]})
    sent, followups, bounced, paused, any_send = dict.fromkeys(config.EMAIL_ORDER, 0), 0, 0, "", False
    for r in runs:
        name, notes = notion.read(r, "Run") or "", notion.read(r, "Notes") or ""
        if name.startswith("Reply check"):
            m = re.search(r"Bounced: (\d+)", notes)
            bounced += int(m.group(1)) if m else 0
        region = next((x for x in sent if name.startswith(f"Send {x} ")), None)
        if not region:
            continue
        any_send = True
        sent[region] += int(notion.read(r, "Done") or 0)
        m = re.search(r"(\d+) follow-ups", notes)
        followups += int(m.group(1)) if m else 0
        if notes.startswith(send.PAUSED):
            paused = ("Stopped to protect the account: too many addresses didn't work." if "too many bounced" in notes
                      else "Gmail stopped us from sending more.")
    replies = len(notion.query(config.LEADS_DB, {"and": [
        {"property": "Channel", "select": {"equals": "Email"}}, {"property": "Date replied", "date": {"equals": iso}}]}))
    total = sum(sent.values())
    lines = [f"{NAMES[r]} {n}" for r, n in sent.items() if n] + _count(followups, "of them was a follow-up",
                                                                       "of them were follow-ups")
    lines += _count(bounced, "address didn't work", "addresses didn't work")
    if paused:
        lines.append(paused)
    elif not total:
        lines.append("Nobody was ready to be emailed." if any_send else "The sending didn't start.")
    lines += _count(replies, "reply", "replies") or ["No replies yet"]
    head = f"{total} email{'' if total == 1 else 's'} sent" if total else "No emails went out"
    return f"{head}, {label(day)}", "\n".join(lines)


def main():
    day = last_closed_day(dt.datetime.now(dt.timezone.utc))
    if not day or already_sent(day):
        print("no email report due")
        return
    title, message = build(day)
    ok = alert.post(alert.body(KIND, title, message, notion.private_channel()))
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    notion._req("POST", "/pages", json={"parent": {"database_id": config.ALERTS_DB}, "properties": {
        "Title": notion.title(title), "Message": notion.text(message), "Kind": notion.select(KIND),
        "Status": notion.select("Sent" if ok else "Failed"), "Sent at": {"date": {"start": now}}}})


if __name__ == "__main__":
    main()
