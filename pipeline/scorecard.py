"""Monthly scorecard (Azeem, 21 Dec 2026: "track everything, your work and my work, so at the end of 4 months we
know where we are standing and what to fix").

Runs in GitHub Actions on the 1st of every month (no Claude tokens). Reads Notion and writes:
- a Daily Runs row "Monthly scorecard YYYY-MM" (Channel "Monthly scorecard") with the whole month in numbers,
- the same text as a phone ping.
It covers the month just ended AND the running total since the plan started (PLAN_START), so the 4-month
review (end of April 2027) is one look at the last row.

What it counts (all from Notion, nothing typed by hand except Azeem's statuses):
- WhatsApp, per source (Scraped, Excel, Referral, LinkedIn, Azeem found): first messages sent (Date contacted), replies
  (Date replied), reply rate, which message got the reply (Touches when they replied), meetings (Meeting date),
  dead, not on WhatsApp / failed (Bounced).
- LinkedIn: invites sent (LinkedIn Connections Date), accepted, numbers shared.
- Claude's side: days the WhatsApp sender ran vs send days, days the LinkedIn run ran, failed runs, leads found.
- Azeem's side: meetings booked, replies still marked "Replied" 3+ days later (= not updated / not followed up),
  Interested / Not interested / Later / Client counts.
"""
import argparse
import datetime as dt
import re

from . import config, notify, notion

PLAN_START = dt.date(2026, 12, 21)
LEADS_DB = "41e3ff41f39f81bc9a1cc6646c5ba814"
RUNS_DB = "41e3ff41f39f8162bed5f2011e55ae06"
LINKEDIN_DB = "41e3ff41f39f81a48da3cde994652b21"
SOURCES = ["Scraped", "Excel", "Referral", "LinkedIn", "Azeem found"]
HANDLED = ("Interested", "Later", "Meeting", "Client", "Not interested")


def _plain(p):
    if not p:
        return ""
    t = p.get("type")
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in p[t])
    if t == "select":
        return (p["select"] or {}).get("name", "")
    if t == "date":
        return ((p["date"] or {}).get("start") or "")[:10]
    if t == "number":
        return p["number"] or 0
    if t == "phone_number":
        return p["phone_number"] or ""
    return ""


def flat(page):
    return {k: _plain(v) for k, v in page["properties"].items()}


def _in(day, start, end):
    return bool(day) and start.isoformat() <= day[:10] < end.isoformat()


def pct(a, b):
    return f"{round(100 * a / b)}%" if b else "-"


def send_days(start, end):
    """Mon-Sat days in [start, end) that are on or after PLAN_START."""
    d, n = max(start, PLAN_START), 0
    while d < end:
        n += d.weekday() < 6
        d += dt.timedelta(days=1)
    return n


def summarize(leads, linkedin, runs, start, end, today):
    """Plain-text scorecard for [start, end). Rows are flat dicts (property name -> plain value)."""
    wa = [l for l in leads if l.get("Channel") == "WhatsApp"]
    lines = []
    tot_sent = tot_rep = tot_meet = 0
    for src in SOURCES:
        rows = [l for l in wa if (l.get("Source") or "Scraped") == src]
        sent = sum(_in(l.get("Date contacted"), start, end) for l in rows)
        rep_rows = [l for l in rows if _in(l.get("Date replied"), start, end)]
        meet = sum(_in(l.get("Meeting date"), start, end) for l in rows)
        dead = sum(l.get("Status") == "Dead" and _in(l.get("Last touch"), start, end) for l in rows)
        if not (sent or rep_rows or meet or dead):
            continue
        by_msg = {}
        for l in rep_rows:
            n = min(max(int(l.get("Touches") or 1), 1), 4)
            by_msg[n] = by_msg.get(n, 0) + 1
        names = {1: "1st", 2: "FU1", 3: "FU2", 4: "FU3"}
        after = ", ".join(f"{names[k]} {v}" for k, v in sorted(by_msg.items()))
        lines.append(f"- {src}: sent {sent}, replies {len(rep_rows)} ({pct(len(rep_rows), sent)})"
                     + (f" [after {after}]" if after else "") + f", meetings {meet}, dead {dead}")
        tot_sent, tot_rep, tot_meet = tot_sent + sent, tot_rep + len(rep_rows), tot_meet + meet
    bounced = sum(l.get("Status") == "Bounced" and _in(l.get("Last touch") or l.get("Date found"), start, end)
                  for l in wa)
    found = sum(_in(l.get("Date found"), start, end) for l in wa if (l.get("Source") or "Scraped") == "Scraped")
    offers = sum(l.get("Status") == "Past client" and _in(l.get("Last touch"), start, end) for l in wa)

    li_inv = [r for r in linkedin if _in(r.get("Date"), start, end)]
    li_acc = sum(r.get("Status") not in ("Sent", "Withdrawn", "") for r in li_inv)
    li_num = sum(bool(r.get("WhatsApp")) for r in li_inv)

    wa_days = sum(1 for r in runs if r.get("Channel") == "WhatsApp" and _in(r.get("Date"), start, end)
                  and (r.get("Done") or 0) > 0)
    li_days = sum(1 for r in runs if r.get("Channel") == "LinkedIn" and _in(r.get("Date"), start, end)
                  and r.get("Result") in ("Done", "Partial"))
    failed = sum(1 for r in runs if _in(r.get("Date"), start, end) and r.get("Result") == "Failed")
    days = send_days(start, min(end, today + dt.timedelta(days=1)))

    stuck = [l for l in wa if l.get("Status") == "Replied" and l.get("Date replied")
             and (today - dt.date.fromisoformat(l["Date replied"][:10])).days >= 3]
    status = {s: sum(l.get("Status") == s for l in wa) for s in HANDLED}

    head = (f"WhatsApp: {tot_sent} first messages, {tot_rep} replies ({pct(tot_rep, tot_sent)}), "
            f"{tot_meet} meetings booked.")
    out = [head] + lines + [
        f"- Not on WhatsApp / failed: {bounced}. Past-client offers: {offers}. New scraped leads found: {found}.",
        f"LinkedIn: {len(li_inv)} invites, {li_acc} accepted ({pct(li_acc, len(li_inv))}), "
        f"{li_num} shared a WhatsApp number.",
        f"Claude's side: sender ran {wa_days}/{days} send days, LinkedIn ran {li_days} days, failed runs {failed}.",
        f"Azeem's side: meetings {tot_meet}. Replies still marked Replied after 3+ days: {len(stuck)}"
        + (f" ({', '.join((l.get('Business') or '?')[:25] for l in stuck[:8])})" if stuck else "")
        + ". Now: " + ", ".join(f"{k} {v}" for k, v in status.items()) + ".",
    ]
    return "\n".join(out)


def month_bounds(month):
    start = dt.date.fromisoformat(month + "-01")
    end = (start + dt.timedelta(days=32)).replace(day=1)
    return start, end


def run(month=None, dry=False):
    today = dt.date.today()
    if not month:                                    # default: the month that just ended
        month = (today.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
    start, end = month_bounds(month)
    leads = [flat(p) for p in notion.query(LEADS_DB, {"property": "Channel", "select": {"equals": "WhatsApp"}})]
    linkedin = [flat(p) for p in notion.query(LINKEDIN_DB)]
    runs = [flat(p) for p in notion.query(RUNS_DB)]
    month_txt = summarize(leads, linkedin, runs, start, end, today)
    total_txt = summarize(leads, linkedin, runs, PLAN_START, end, today)
    text = f"{month}:\n{month_txt}\n\nSince {PLAN_START:%d %b %Y}:\n{total_txt}"
    if dry:
        print(text)
        return text
    sent = int(re.search(r"WhatsApp: (\d+)", month_txt).group(1))
    notion._req("POST", "/pages", json={"parent": {"database_id": RUNS_DB}, "properties": {
        "Run": notion.title(f"Monthly scorecard {month}"), "Channel": notion.select("Monthly scorecard"),
        "Date": notion.date(end - dt.timedelta(days=1)), "Done": {"number": sent}, "Result": notion.select("Done"),
        "Notes": notion.text(text)}})
    # short and silent; the names and details stay in Notion (this repo's logs and ntfy channel are public)
    notify.fyi(f"📊 Scorecard for {month}", month_txt.split("\n")[0] + "\nThe full scorecard is in Notion, Daily Runs.")
    return text


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", default="", help="YYYY-MM (blank = last month)")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    if not config.NOTION_TOKEN:
        raise SystemExit("NOTION_TOKEN missing")
    run(a.month or None, a.dry)
