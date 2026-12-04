"""WhatsApp sender for Monetize Studio leads. Runs on Azeem's laptop, sends from his WhatsApp Web.

What it does (Azeem's spec, 4 Dec 2026):
- Every WhatsApp lead the nightly GitHub search saved in Notion (Leads: Channel WhatsApp, Status Queued) gets
  its first message (the row's own Message), at most NEW_PER_DAY per region per day.
- Follow-up 1 on day 3, follow-up 2 on day 7. Three days after follow-up 2 with no reply: Status "Dead".
- HARD CAP (Azeem, 4 Dec): at most DAILY_CAP (100) WhatsApp messages a day in total (Karachi date).
  Follow-up days are off for new leads: if any follow-up is due when the day starts, that whole day only
  sends follow-ups (oldest first, up to 100; extras roll to the next day). Otherwise it is a new-leads day
  (25 per region). This gives a 9-sending-day cycle: 3 new days, 3 follow-up-1 days, 3 follow-up-2 days.
- The moment a lead replies with anything, automation stops for that lead: Status "Replied", Next follow-up
  cleared, and a loud phone ping. Azeem handles the conversation from there.
- Gap between two messages: 90 s plus a random 0-30 s, never faster. Messages only go out in the
  recipient's local business hours (SEND_HOURS). While waiting out a gap it checks chats for replies.
- A US/Canada number that isn't on WhatsApp gets nothing: the lead is marked Bounced ("Not on WhatsApp").

Start:  python wa_sender.py          (first time: scan the QR code with the outreach phone)
Stop:   close the window or press Ctrl+C. It picks up where it left off next time.
Setup:  see README.md in this folder.
"""
import datetime as dt
import json
import os
import random
import re
import sys
import time
import traceback
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

HERE = Path(__file__).resolve().parent

# ---------------------------------------------------------------- settings (edit freely)
GAP_SEC = (90, 120)            # wait between two SENT messages: 1 min 30 s + random 0-30 s. Never lower.
NEW_PER_DAY = 25               # first messages per region on a new-leads day (25 x 4 regions = 100)
DAILY_CAP = 100                # Azeem (4 Dec): never more than 100 WhatsApp messages a day, all kinds together
FOLLOWUP_DAYS = (3, 7)         # follow-up 1 on day 3, follow-up 2 on day 7 after the first message
DEAD_AFTER_DAYS = 3            # no reply this many days after follow-up 2 -> Status Dead
SEND_HOURS = (9, 20)           # recipient's local time: send from 9:00 until 19:59
SEND_WEEKDAYS = {0, 1, 2, 3, 4, 5}   # Monday=0 ... Saturday=5 (no Sunday messages)
RECHECK_HOURS = 6              # check each active lead's chat for a reply at least this often
LEADS_DB = "41e3ff41f39f81bc9a1cc6646c5ba814"
REGION_OF = {"UAE": "uae", "UK": "uk", "US": "na", "Canada": "na", "Australia": "australia"}
REGION_TZ = {"uae": "Asia/Dubai", "uk": "Europe/London", "na": "America/New_York",
             "australia": "Australia/Sydney"}
HOME_TZ = ZoneInfo("Asia/Karachi")

# Follow-up wording. Placeholders: {first_name} {company} {niche} {city}. No links (spam signal).
FOLLOWUP = {
    1: ("Hi {first_name}, quick nudge on my message from a few days ago. We're only taking a few {niche} "
        "businesses in {city} for the enquiry audit this month. Want me to keep a spot for {company}? "
        "Just reply yes."),
    2: ("Hi {first_name}, last message from me, promise. If more enquiries for {company} is a priority this "
        "month, just reply \"yes\" and I'll set up the audit. If not, no worries at all, wishing you a great "
        "month ahead!"),
}
# WhatsApp Business greeting/away messages arrive instantly and are NOT a real reply.
AUTO_REPLY_WORDS = ("thank you for contacting", "thanks for contacting", "thank you for reaching",
                    "thanks for reaching", "thank you for your message", "thanks for your message",
                    "we will get back", "we'll get back", "will respond", "will reply", "currently unavailable",
                    "out of office", "away at the moment", "business hours", "working hours", "auto-reply",
                    "automatic reply", "how can we help you today", "how may we help you", "welcome to")


# ---------------------------------------------------------------- small helpers
def load_env():
    env = {}
    f = HERE / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("NOTION_TOKEN", "NTFY_TOPIC"):
        env[k] = os.environ.get(k) or env.get(k, "")
    return env


ENV = {}
STATE_FILE = HERE / "sender_state.json"


def log(msg):
    line = f"[{dt.datetime.now(HOME_TZ):%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    try:
        with open(HERE / "sender_log.txt", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def ping(title, message, loud=False):
    """Phone alert through ntfy (same topic as the GitHub pipeline)."""
    topic = ENV.get("NTFY_TOPIC")
    if not topic:
        return
    try:
        requests.post("https://ntfy.sh/", timeout=15, json={
            "topic": topic, "title": title[:200], "message": message[:1000],
            "priority": 5 if loud else 2, "tags": ["speech_balloon"] if loud else []})
    except requests.RequestException as e:
        log(f"ping failed: {e}")


def gap_seconds():
    """Wait after a sent message: 90 s plus a random 0-30 s, never under 90 s."""
    return random.uniform(*GAP_SEC)


def in_hours(region, now=None):
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(ZoneInfo(REGION_TZ[region]))
    return now.weekday() in SEND_WEEKDAYS and SEND_HOURS[0] <= now.hour < SEND_HOURS[1]


def home_today(now=None):
    """The sender's day (Karachi date). The 100-a-day cap and follow-up dates all use this day."""
    return (now or dt.datetime.now(dt.timezone.utc)).astimezone(HOME_TZ).date()


def render(template, lead):
    return template.format(
        first_name=lead["first_name"] or "there", company=lead["business"],
        niche=(lead["niche"] or "design").lower(), city=lead["city"] or lead["country"] or "your area")


def is_auto_reply(texts):
    """True when every incoming message looks like a WhatsApp Business greeting/away message."""
    texts = [t for t in texts if t.strip()]
    return bool(texts) and all(any(w in t.lower() for w in AUTO_REPLY_WORDS) for t in texts)


def load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state):
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(STATE_FILE)


# ---------------------------------------------------------------- Notion
def notion(method, path, body=None):
    for attempt in range(5):
        try:
            r = requests.request(method, f"https://api.notion.com/v1{path}", json=body, timeout=30, headers={
                "Authorization": f"Bearer {ENV['NOTION_TOKEN']}", "Notion-Version": "2022-06-28",
                "Content-Type": "application/json"})
        except requests.RequestException:
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 ** attempt)
            continue
        r.raise_for_status()
        time.sleep(0.35)
        return r.json()
    raise RuntimeError(f"Notion {path} kept failing")


def _plain(p):
    if not p:
        return ""
    t = p.get("type")
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in p[t])
    if t == "select":
        return (p["select"] or {}).get("name", "")
    if t == "date":
        return (p["date"] or {}).get("start", "")
    if t == "number":
        return p["number"]
    if t == "phone_number":
        return p["phone_number"] or ""
    return ""


def lead_from_page(page):
    pr = page["properties"]
    g = lambda k: _plain(pr.get(k))  # noqa: E731
    phone = re.sub(r"\D", "", g("WhatsApp") or "")
    return {"id": page["id"], "business": g("Business"), "first_name": g("First name"), "niche": g("Niche"),
            "city": g("City"), "country": g("Country"), "status": g("Status"), "touches": int(g("Touches") or 0),
            "message": g("Message"), "phone": phone, "next": (g("Next follow-up") or "")[:10],
            "last_touch": (g("Last touch") or "")[:10], "region": REGION_OF.get(g("Country"))}


def fetch_leads():
    """Every WhatsApp lead the sender still has work on: Queued (first message) and Contacted (follow-ups,
    reply checks, Dead check)."""
    out, body = [], {"filter": {"and": [
        {"property": "Channel", "select": {"equals": "WhatsApp"}},
        {"or": [{"property": "Status", "select": {"equals": "Queued"}},
                {"property": "Status", "select": {"equals": "Contacted"}}]}]}, "page_size": 100}
    while True:
        data = notion("POST", f"/databases/{LEADS_DB}/query", body)
        out += [lead_from_page(p) for p in data["results"]]
        if not data.get("has_more"):
            break
        body["start_cursor"] = data["next_cursor"]
    return [l for l in out if l["phone"] and l["region"]]


def update(lead_id, props):
    notion("PATCH", f"/pages/{lead_id}", {"properties": props})


def d(day):
    return {"date": {"start": day.isoformat()}} if day else {"date": None}


def txt(v):
    return {"rich_text": [{"text": {"content": (v or "")[:1900]}}]}


def sel(v):
    return {"select": {"name": v}}


# ---------------------------------------------------------------- what to do next
def due_followup(lead, today):
    """1 or 2 when a follow-up is due today, 'dead' when the Dead check is due, else None."""
    if lead["status"] != "Contacted" or not lead["next"]:
        return None
    if dt.date.fromisoformat(lead["next"]) > today:
        return None
    if lead["touches"] in (1, 2):
        return lead["touches"]
    if lead["touches"] >= 3:
        return "dead"
    return None


def day_mode(leads, state, today):
    """'followup' or 'new' for this Karachi day, decided once at the day's first check and then kept.
    Azeem (4 Dec): follow-up days are off for new leads."""
    modes = state.setdefault("mode", {})
    key = today.isoformat()
    if key not in modes:
        skip = set(state.get("skip", []))
        due = any(due_followup(l, today) in (1, 2) for l in leads if l["id"] not in skip)
        modes[key] = "followup" if due else "new"
        for old in [k for k in modes if k < (today - dt.timedelta(days=30)).isoformat()]:
            modes.pop(old)
    return modes[key]


def sent_today(state, today):
    return state.get("sent", {}).get(today.isoformat(), 0)


def next_job(leads, state, now=None):
    """The next thing to do: ('followup', lead, n) / ('dead', lead) / ('new', lead) or None.
    Dead checks (no message) any time. Messages only in the recipient's hours and while today's total is
    under DAILY_CAP: on a follow-up day only follow-ups (oldest due first), on a new day only new leads."""
    now = now or dt.datetime.now(dt.timezone.utc)
    today = home_today(now)
    mode = day_mode(leads, state, today)
    room = sent_today(state, today) < DAILY_CAP
    skip = set(state.get("skip", []))
    new_today = state.get("new", {}).get(today.isoformat(), {})
    jobs = []
    for l in leads:
        if l["id"] in skip:
            continue
        f = due_followup(l, today)
        if f == "dead":
            jobs.append((0, l["next"], ("dead", l)))
        elif not room or not in_hours(l["region"], now):
            continue
        elif f and mode == "followup":
            jobs.append((1, l["next"], ("followup", l, f)))
        elif l["status"] == "Queued" and mode == "new" and new_today.get(l["region"], 0) < NEW_PER_DAY:
            jobs.append((2, "", ("new", l)))
    jobs.sort(key=lambda j: (j[0], j[1]))
    return jobs[0][2] if jobs else None


# ---------------------------------------------------------------- WhatsApp Web
class WhatsApp:
    URL = "https://web.whatsapp.com"

    def __init__(self):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.ctx = self.pw.chromium.launch_persistent_context(
            str(HERE / "wa_profile"), headless=False, viewport={"width": 1200, "height": 850})
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()

    def close(self):
        try:
            self.ctx.close()
            self.pw.stop()
        except Exception:
            pass

    def logged_in(self, timeout=60):
        try:
            self.page.wait_for_selector("#pane-side, div[aria-label='Chat list']", timeout=timeout * 1000)
            return True
        except Exception:
            return False

    def ensure_login(self):
        self.page.goto(self.URL)
        if self.logged_in(90):
            return
        log("Not logged in: scan the QR code in the WhatsApp window with the outreach phone.")
        ping("ACTION: Scan the WhatsApp QR code", "The lead sender on your laptop is logged out of WhatsApp Web. "
             "Open the sender window and scan the QR code with the outreach phone.", loud=True)
        while not self.logged_in(300):
            log("Still waiting for the QR scan...")

    def open_chat(self, phone, text=""):
        """'ok' (chat open), 'invalid' (number not on WhatsApp) or 'error'."""
        url = f"{self.URL}/send?phone={phone}" + (f"&text={quote(text)}" if text else "")
        self.page.goto(url)
        box = "footer div[contenteditable='true']"
        for _ in range(60):                                  # up to ~60 s for the chat to open
            if self.page.locator(box).count():
                time.sleep(2)
                return "ok"
            body = self.page.locator("body").inner_text(timeout=5000) if self.page.locator("body").count() else ""
            if "invalid" in body.lower() and "phone number" in body.lower():
                return "invalid"
            if self.page.locator("canvas[aria-label*='Scan'], div[data-ref]").count():
                self.ensure_login()
                self.page.goto(url)
            time.sleep(1)
        return "error"

    def incoming(self):
        """Texts of the messages the lead sent us in the open chat."""
        out = []
        for el in self.page.locator("div.message-in").all():
            try:
                out.append(el.inner_text(timeout=2000))
            except Exception:
                continue
        return out

    def send_open(self):
        """Press Enter in the open chat (text already typed by the link). True once the message shows up."""
        before = self.page.locator("div.message-out").count()
        box = self.page.locator("footer div[contenteditable='true']").last
        if not box.inner_text(timeout=5000).strip():
            return False
        box.click()
        self.page.keyboard.press("Enter")
        for _ in range(30):
            if self.page.locator("div.message-out").count() > before:
                time.sleep(2)
                return True
            time.sleep(1)
        return False


# ---------------------------------------------------------------- one job
def handle_reply(lead, texts):
    said = " | ".join(t.replace("\n", " ") for t in texts)[-400:]
    update(lead["id"], {"Status": sel("Replied"), "Next follow-up": d(None), "Reply": txt(said),
                        "Last touch": d(dt.datetime.now(HOME_TZ).date())})
    log(f"REPLIED: {lead['business']} (+{lead['phone']}): {said[:120]}")
    ping(f"🔴 ACTION: {lead['business']} replied on WhatsApp", f"+{lead['phone']} ({lead['country']}): {said[:300]}\n"
         "Over to you. Claude has stopped all follow-ups for them.", loud=True)


def check_reply(wa, lead, state):
    """Open the lead's chat; True if they replied (handed to Azeem)."""
    res = wa.open_chat(lead["phone"])
    state.setdefault("checked", {})[lead["id"]] = time.time()
    if res != "ok":
        return False
    texts = wa.incoming()
    if texts and not is_auto_reply(texts):
        handle_reply(lead, texts)
        return True
    return False


def fail(lead, state, why):
    n = state.setdefault("fails", {}).get(lead["id"], 0) + 1
    state["fails"][lead["id"]] = n
    log(f"FAILED {n}/2: {lead['business']} (+{lead['phone']}): {why}")
    if n >= 2:
        update(lead["id"], {"Status": sel("Bounced"), "Reply": txt(f"WhatsApp send failed twice: {why}"),
                            "Next follow-up": d(None)})
        state.setdefault("skip", []).append(lead["id"])


def do_job(wa, job, state, stats):
    """Run one job. Returns True if a message was SENT (so the 90-120 s gap applies)."""
    kind, lead = job[0], job[1]
    today = home_today()
    if kind in ("followup", "dead") and check_reply(wa, lead, state):
        stats["replies"] += 1
        return False
    if kind == "dead":
        update(lead["id"], {"Status": sel("Dead"), "Next follow-up": d(None)})
        log(f"DEAD (no reply after 2 follow-ups): {lead['business']}")
        stats["dead"] += 1
        return False
    text = lead["message"] if kind == "new" else render(FOLLOWUP[job[2]], lead)
    if not text or "{" in text:
        fail(lead, state, "message text missing or has a {placeholder}")
        return False
    res = wa.open_chat(lead["phone"], text)
    if res == "invalid":
        update(lead["id"], {"Status": sel("Bounced"), "Reply": txt("Not on WhatsApp"), "Next follow-up": d(None)})
        log(f"NOT ON WHATSAPP: {lead['business']} (+{lead['phone']})")
        stats["not_on_wa"] += 1
        return False
    if res != "ok":
        fail(lead, state, "chat did not open")
        return False
    if kind == "new" and wa.incoming() and not is_auto_reply(wa.incoming()):
        handle_reply(lead, wa.incoming())         # they already wrote to us before: Azeem's
        return False
    if not wa.send_open():
        fail(lead, state, "message did not send")
        return False
    if kind == "new":
        nxt = today + dt.timedelta(days=FOLLOWUP_DAYS[0])
        update(lead["id"], {"Status": sel("Contacted"), "Touches": {"number": 1}, "Date contacted": d(today),
                            "Last touch": d(today), "Outreach day": d(today), "Next follow-up": d(nxt)})
        day = today.isoformat()
        state.setdefault("new", {}).setdefault(day, {})
        state["new"][day][lead["region"]] = state["new"][day].get(lead["region"], 0) + 1
        stats["new"] += 1
    else:
        n = job[2]
        wait = (FOLLOWUP_DAYS[1] - FOLLOWUP_DAYS[0]) if n == 1 else DEAD_AFTER_DAYS
        update(lead["id"], {"Touches": {"number": n + 1}, "Last touch": d(today),
                            "Next follow-up": d(today + dt.timedelta(days=wait))})
        stats[f"fu{n}"] += 1
    sent = state.setdefault("sent", {})
    sent[today.isoformat()] = sent.get(today.isoformat(), 0) + 1
    log(f"SENT {kind}{'' if kind == 'new' else ' ' + str(job[2])}: {lead['business']} (+{lead['phone']}, "
        f"{lead['country']})")
    return True


def sweep_replies(wa, leads, state, until):
    """While waiting out the gap between messages: open chats of contacted leads not checked recently."""
    checked = state.setdefault("checked", {})
    todo = sorted((l for l in leads if l["status"] == "Contacted"),
                  key=lambda l: checked.get(l["id"], 0))
    replies = 0
    for l in todo:
        if time.time() > until - 20:
            break
        if time.time() - checked.get(l["id"], 0) < RECHECK_HOURS * 3600:
            break
        try:
            if check_reply(wa, l, state):
                l["status"] = "Replied"
                replies += 1
        except Exception as e:
            log(f"reply check failed for {l['business']}: {e}")
    while time.time() < until:
        time.sleep(1)
    return replies


def main():
    global ENV
    ENV = load_env()
    if not ENV.get("NOTION_TOKEN"):
        sys.exit("NOTION_TOKEN missing: put it in sender/.env (see README.md).")
    state = load_state()
    stats = {"new": 0, "fu1": 0, "fu2": 0, "replies": 0, "dead": 0, "not_on_wa": 0}
    summary_day = dt.datetime.now(HOME_TZ).date()
    wa = WhatsApp()
    try:
        wa.ensure_login()
        log("Sender started.")
        ping("WhatsApp sender started", f"Max {DAILY_CAP} messages a day, in each lead's business hours, "
             "90-120 s apart. Follow-up days send no new leads.")
        leads, fetched = [], 0
        while True:
            if time.time() - fetched > 600:              # refresh from Notion every 10 minutes
                leads, fetched = fetch_leads(), time.time()
            job = next_job(leads, state)
            if not job:
                sweep_replies(wa, leads, state, time.time() + 300)
                fetched = 0
            else:
                try:
                    sent = do_job(wa, job, state, stats)
                except Exception as e:
                    log(f"error on {job[1]['business']}: {e}")
                    traceback.print_exc()
                    fail(job[1], state, str(e)[:120])
                    sent = False
                leads = [l for l in leads if l["id"] != job[1]["id"]]   # its Notion row changed: re-read later
                fetched = min(fetched, time.time() - 540)               # re-read Notion within a minute
                save_state(state)
                if sent:
                    stats["replies"] += sweep_replies(wa, leads, state, time.time() + gap_seconds())
            save_state(state)
            now = dt.datetime.now(HOME_TZ)
            if now.date() != summary_day:                # daily summary just after midnight Karachi time
                ping(f"📱 WhatsApp sender, {summary_day:%d %b}",
                     f"{state.get('mode', {}).get(summary_day.isoformat(), '?')} day, "
                     f"{state.get('sent', {}).get(summary_day.isoformat(), 0)}/{DAILY_CAP} sent. "
                     f"First messages {stats['new']}, follow-up 1: {stats['fu1']}, follow-up 2: {stats['fu2']}, "
                     f"replies handed to you {stats['replies']}, dead {stats['dead']}, "
                     f"not on WhatsApp {stats['not_on_wa']}.")
                stats = {k: 0 for k in stats}
                summary_day = now.date()
    except KeyboardInterrupt:
        log("Stopped by you.")
    except Exception as e:
        log(f"CRASHED: {e}")
        traceback.print_exc()
        ping("ACTION: WhatsApp sender stopped", f"It crashed: {str(e)[:300]}. Start it again (start_sender).",
             loud=True)
        raise
    finally:
        save_state(state)
        wa.close()


if __name__ == "__main__":
    main()
