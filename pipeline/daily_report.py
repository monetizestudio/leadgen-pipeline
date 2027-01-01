"""The 9 PM report on Azeem's phone (25 Dec 2026): one silent alert a day, no Claude.

    WhatsApp sent: 20 (UAE 12, Pakistan 8)
    Failed: 4 (UAE 4)
    Replies: 5
    New leads found: 28 (UAE 10, UK 9, Australia 9)
    Emails sent: 20, 1 reply
    LinkedIn: 15 invites, 2 accepted
    Waiting for your reply: 3 (names, only on the private channel)

    Tomorrow: up to 20 new people, 10 follow-ups

GitHub starts scheduled runs 5 to 7 hours late, so daily_report.yml starts early several times a day. Each start
waits here until 9 PM Karachi, and the row this writes in the Notion table "Phone alerts" stops a second report.
Logs are public: print no report text.
"""
import argparse
import datetime as dt
import re
import time
from zoneinfo import ZoneInfo

from . import alert, config, notion

HOME_TZ = ZoneInfo("Asia/Karachi")
REPORT_HOUR = 21
MAX_WAIT_H = 5.5               # a GitHub job may run 6 hours; an earlier start than this leaves it to a later one
PREFIXES = [("971", "UAE"), ("44", "UK"), ("61", "Australia"), ("92", "Pakistan"), ("1", "US")]
ORDER = ["Pakistan", "UAE", "UK", "US", "Australia", "Other"]
COUNTRY = {"UAE": "UAE", "UK": "UK", "US": "US", "Canada": "US", "Australia": "Australia", "Pakistan": "Pakistan"}
NOT_ON_WHATSAPP = ("Dead", "Bounced")


def region(phone, country=""):
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("03") and len(digits) == 11:
        digits = "92" + digits[1:]
    for prefix, name in PREFIXES:
        if digits.startswith(prefix):
            return name
    return COUNTRY.get(country or "", "Other")


def lead_region(page):
    return region(notion.read(page, "WhatsApp"), notion.read(page, "Country"))


def line(pages):
    """"28 (UAE 10, UK 18)" for a list of lead pages."""
    counts = {}
    for p in pages:
        r = lead_region(p)
        counts[r] = counts.get(r, 0) + 1
    parts = [f"{r} {counts[r]}" for r in ORDER if counts.get(r)]
    return f"{len(pages)}" + (f" ({', '.join(parts)})" if parts else "")


def _on(prop, day):
    return {"property": prop, "date": {"equals": day}}


def _day(page, prop):
    return (notion.read(page, prop) or "")[:10]


def whatsapp_counts(day):
    """(sent, failed, replied) lead pages for one day."""
    wa = {"property": "Channel", "select": {"equals": "WhatsApp"}}
    touched = notion.query(config.LEADS_DB, {"and": [wa, {"or": [_on("Date contacted", day), _on("Last touch", day)]}]})
    replied = notion.query(config.LEADS_DB, {"and": [wa, _on("Date replied", day)]})
    sent, failed = [], []
    for p in touched:
        status, touches = notion.read(p, "Status"), notion.read(p, "Touches") or 0
        if status in NOT_ON_WHATSAPP:
            if touches <= 1:           # later than that = no reply after every follow-up, not a failed number
                failed.append(p)
        elif _day(p, "Date contacted") == day:
            sent.append(p)
        elif touches >= 2 and (status == "Contacted" or _day(p, "Date replied") == day):
            sent.append(p)             # follow-up
    return sent, failed, replied


def found_leads(start, end):
    """Leads the nightly search saved between two moments (it runs after midnight, so dates alone mislead)."""
    rows = notion.query(config.LEADS_DB, {"and": [
        {"property": "Channel", "select": {"equals": "WhatsApp"}},
        {"timestamp": "created_time", "created_time": {"on_or_after": start.isoformat()}},
        {"timestamp": "created_time", "created_time": {"before": end.isoformat()}}]})
    return [p for p in rows if (notion.read(p, "Source") or "Scraped") == "Scraped"]


def search_note(runs):
    results = [notion.read(r, "Result") for r in runs]
    if not results:
        return " (the search didn't run)"
    if any((notion.read(r, "Notes") or "").startswith("No new businesses left") for r in runs):
        return " (no new businesses left to check)"
    return " (the search failed)" if all(r == "Failed" for r in results) else ""


def linkedin_line(runs, day):
    if not runs:                                        # Tue, Thu and weekends are days off: no line
        return "LinkedIn: didn't run" if config.chrome_day(day) else ""
    all_notes = [notion.read(r, "Notes") or "" for r in runs]
    notes = " ".join(all_notes)
    if all(notion.read(r, "Result") == "Failed" for r in runs):
        return "LinkedIn: didn't run, laptop was off" if "offline" in notes.lower() else "LinkedIn: stopped early"

    def total(label):
        # only the first number in each row: later free text can say "pending invites 63"
        found = [re.search(rf"\b{label} (\d+)", n, re.I) for n in all_notes]
        return sum(int(m.group(1)) for m in found if m)
    text = f"LinkedIn: {total('invites')} invites, {total('new accepts')} accepted"
    numbers = total("WhatsApp numbers")
    return text + (f", {numbers} shared a number" if numbers else "")


def email_line(runs, replied):
    """Counted from the send runs since the last report: the US emails go out around or after 9 PM."""
    if not config.EMAIL_ON:
        return ""
    sends = [r for r in runs if (notion.read(r, "Run") or "").startswith("Send ")]
    text = f"Emails sent: {sum(int(notion.read(r, 'Done') or 0) for r in sends)}"
    if replied:
        text += f", {replied} " + ("reply" if replied == 1 else "replies")
    if any((notion.read(r, "Notes") or "").startswith("EMAILS PAUSED") for r in sends):
        text += " (stopped to protect the account)"
    return text


def waiting_line(runs, private):
    """The WhatsApp run notes the leads whose chat was still unread: "Waiting for Azeem: A; B."."""
    for r in runs:
        m = re.search(r"Waiting for Azeem: ([^.\n]+)", notion.read(r, "Notes") or "")
        names = [n.strip() for n in m.group(1).split(";") if n.strip() and n.strip().lower() != "none"] if m else []
        if names:
            shown = ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
            return f"Waiting for your reply: {len(names)}" + (f" ({shown})" if private else "")
    return ""


def tomorrow_line(day, followups_due):
    who = config.whatsapp_plan(day)
    if not who:
        return "Tomorrow: no WhatsApp"
    if not followups_due:
        return f"Tomorrow: {who}"
    return f"Tomorrow: {who}, {min(followups_due, 25)} follow-ups"


def build(day, private=False):
    """The report text for one Karachi day."""
    iso, tomorrow = day.isoformat(), day + dt.timedelta(days=1)
    end = dt.datetime.combine(day, dt.time(REPORT_HOUR), HOME_TZ)
    start = end - dt.timedelta(days=1)
    sent, failed, replied = whatsapp_counts(iso)
    found = found_leads(start, end)
    runs = notion.query(config.RUNS_DB, {"and": [
        {"timestamp": "created_time", "created_time": {"on_or_after": start.isoformat()}},
        {"timestamp": "created_time", "created_time": {"before": end.isoformat()}}]})
    by_channel = {c: [r for r in runs if notion.read(r, "Channel") == c]
                  for c in ("Directories find", "Directories send", "LinkedIn", "WhatsApp")}
    email_replies = notion.query(config.LEADS_DB, {"and": [
        {"property": "Channel", "select": {"equals": "Email"}}, _on("Date replied", iso)]}) if config.EMAIL_ON else []
    due = notion.query(config.LEADS_DB, {"and": [
        {"property": "Channel", "select": {"equals": "WhatsApp"}},
        {"property": "Status", "select": {"equals": "Contacted"}},
        {"property": "Next follow-up", "date": {"on_or_before": tomorrow.isoformat()}}]})
    lines = [f"WhatsApp sent: {line(sent)}"]
    if failed:
        lines.append(f"Failed: {line(failed)}")
    lines += [f"Replies: {len(replied)}",
              f"New leads found: {line(found)}" + ("" if found else search_note(by_channel["Directories find"])),
              email_line(by_channel["Directories send"], len(email_replies)),
              linkedin_line(by_channel["LinkedIn"], day)]
    lines.append(waiting_line(by_channel["WhatsApp"], private))
    return "\n".join(l for l in lines if l) + "\n\n" + tomorrow_line(tomorrow, len(due))


def plan_start(now):
    """(report day, seconds to wait) for a run starting now, or (None, 0) if a later start will do it."""
    if now.hour < 6:                                    # started after midnight: yesterday's report is late
        return now.date() - dt.timedelta(days=1), 0
    wait = (now.replace(hour=REPORT_HOUR, minute=0, second=0, microsecond=0) - now).total_seconds()
    if wait > MAX_WAIT_H * 3600:
        return None, 0
    return now.date(), max(wait, 0)


def title(day):
    return f"Report for {day:%a} {day.day} {day:%b}"


def already_sent(day):
    return bool(notion.query(config.ALERTS_DB, {"and": [
        {"property": "Title", "title": {"equals": title(day)}},
        {"property": "Kind", "select": {"equals": "Daily report"}},
        {"property": "Status", "select": {"equals": "Sent"}}]}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="", help="YYYY-MM-DD: build this day now, save it in Notion, don't alert")
    asked = ap.parse_args().day
    if asked:
        day, wait = dt.date.fromisoformat(asked), 0
    else:
        day, wait = plan_start(dt.datetime.now(HOME_TZ))
        if not day:
            print("too early, a later start sends today's report")
            return
        if already_sent(day):
            print("already sent")
            return
    print(f"report for {day}, waiting {int(wait // 60)} min", flush=True)
    time.sleep(wait)
    channel = notion.private_channel()
    text = build(day, private=bool(channel))
    ok = True if asked else alert.post(alert.body("Daily report", title(day), text, channel))
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    notion._req("POST", "/pages", json={"parent": {"database_id": config.ALERTS_DB}, "properties": {
        "Title": notion.title(("Preview, not sent: " if asked else "") + title(day)), "Message": notion.text(text),
        "Kind": notion.select("Daily report"), "Test": {"checkbox": bool(asked)},
        "Status": notion.select("Sent" if ok else "Failed"), "Sent at": {"date": {"start": now}}}})
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
