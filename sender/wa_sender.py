"""WhatsApp sender for Monetize Studio leads. Runs on Azeem's laptop and sends from the business WhatsApp
(+92 309 9222667) through WhatsApp Web. Uses no Claude at all.

THE PLAN (Azeem, 21 Dec 2026, runs until end of June 2027)
- 7 sources, all on WhatsApp, all in the Notion Leads database (Channel = WhatsApp):
    scraped leads in UAE, UK, US and Australia (the nightly GitHub search), Azeem's Excel leads (Source Excel),
    the 284 referral contacts (Source Referral), LinkedIn people who shared a number (Source LinkedIn),
    and past project clients (Status "Past client": one offer message a month, see offers.json).
- New first messages: a warm-up ramp of 20 a day in week 1, 35 in week 2, then 50 a day.
  Each region gets its share in TWO batches in the recipient's own day: from 10:30 and from 13:30 their time
  (a 2-3 hour break between them). Regions are worked out from the phone number, so Pakistani Excel/referral
  numbers go out in Pakistan hours and UK numbers in UK hours. LinkedIn numbers are not capped: they asked.
- Every lead: first message + 3 follow-ups (day 2, day 5, day 10 after the first). No reply 14 days after the
  first message = Status "Dead". A real reply at any point = Status "Replied", follow-ups stop, loud phone
  ping. Azeem handles every reply. WhatsApp Business auto-greetings do not count as a reply.
- Never faster than one message every 90 s (90-120 s random gap). Monday to Saturday, recipient's business hours.
- Blue ticks are never used (they don't show when the number isn't saved or read receipts are off).

SELF-UPDATING: every few hours it downloads the newest wa_sender.py and offers.json from GitHub
(monetizestudio/leadgen-pipeline, main branch, sender/ folder) and restarts itself if they changed, so Claude
can change wording, numbers or the monthly offer without touching the laptop. A file called sender/PAUSED in
the repo pauses all sending until it is removed.

CONTROL PANEL (22 Dec 2026, Azeem asked for a dashboard both of us can control): Notion page
"WhatsApp Sender Control" (Lead Gen HQ). Switch Run/Pause and an optional "New per day" cap are read every
2 minutes; the sender writes Heartbeat, State, sent/failed/replies today, queue left, last message, last error
and version there every few minutes. GitHub (watchdog.yml) pings the phone if the Heartbeat goes stale.

Start:  run_hidden.vbs (no black window), or automatically with Windows after install_autostart.bat once.
        First time: python wa_sender.py and scan the QR code with the business phone.
Stop:   Switch = Pause in Notion (keeps watching replies), or stop_sender.bat (stops completely).
        Only one copy can run at a time (a second one exits straight away).
Setup:  see README.md in this folder.
"""
import datetime as dt
import json
import math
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
RAMP = [20, 35, 50]            # new first messages a day: week 1, week 2, week 3 onwards (all regions together)
BATCH_STARTS = [(10, 30)]      # recipient's local time new messages may start. Azeem 22 Dec: no fixed rounds, just
                               # send 90-120 s apart until the day's target is done (add a second start time here
                               # to split the day into rounds again: the share is divided evenly between them)
SEND_HOURS = (10, 22)          # recipient's local time for follow-ups / LinkedIn / offers: 10:00 until 21:59
LAST_SEND_HOUR = 22            # nothing goes out at or after 22:00 their time (Azeem 22 Dec: spread over the
                               # day until ~10:30 PM, but finish the target; a missed batch catches up before)
SEND_WEEKDAYS = {0, 1, 2, 3, 4, 5}    # Monday-Saturday, recipient's local day. Never Sunday.
FOLLOWUP_AFTER = {1: 2, 2: 5, 3: 10}  # follow-up n goes this many days after the first message
DEAD_AFTER_DAYS = 14           # no reply this many days after the first message (and all 3 follow-ups sent) -> Dead
KEEP_FOR_OFFERS = True         # Azeem, 28 Dec 2026: silent WhatsApp leads are never marked Dead, they get later offers
STALE_DAYS = 21                # a contacted lead this old that never got its follow-ups (old system) -> Dead
DAILY_MAX_FACTOR = 4           # all messages a day (Karachi day) <= this x today's ramp (80 / 140 / 200)
REGION_WEIGHT = {"uae": 1, "uk": 1, "na": 1, "australia": 1, "pk": 1.5, "other": 0.5}  # share of new messages
SOURCE_ORDER = {"Excel": 0, "Referral": 1, "Scraped": 2}   # inside a region: Excel leads first, then referrals
RECHECK_HOURS = 24             # open each contacted lead's chat for a reply at least this often (every follow-up
                               # still checks the chat right before sending, so a replier never gets one)
NAP_CHECK_SEC = 300            # browser closed: look every 5 minutes whether work is due (and for a new version)
LIGHT_ARGS = ["--disable-gpu", "--disable-extensions", "--disable-background-networking", "--mute-audio",
              "--disable-features=Translate,MediaRouter", "--renderer-process-limit=2"]

FAIL_BRAKE = 5                 # this many failed sends in a row -> pause BRAKE_HOURS and ping (ban protection)
BRAKE_HOURS = 6
UPDATE_EVERY_MIN = 30          # look for a newer version (and test.json / PAUSED) on GitHub this often
OFFER_DAYS = range(1, 8)       # monthly offer goes out on the 1st-7th of the month (their local date)
LEADS_DB = "41e3ff41f39f81bc9a1cc6646c5ba814"
RUNS_DB = "41e3ff41f39f8162bed5f2011e55ae06"      # Daily Runs: one results row per day
RAW = "https://raw.githubusercontent.com/monetizestudio/leadgen-pipeline/main/sender/"
UPDATE_FILES = ["wa_sender.py", "offers.json", "test.json"]
# Windows helper files, fetched from GitHub too (byte for byte). sender_loop.bat is only fetched when missing,
# never replaced: Windows reads a running .bat line by line, so changing it under itself would break it.
HELPER_FILES = ["run_hidden.vbs", "stop_sender.bat", "install_autostart.bat", "remove_autostart.bat"]
HELPER_IF_MISSING = ["sender_loop.bat"]
RESET_TOKEN = "2026-12-22-fix3"   # changing this clears the self-pause, failure counts and skip list once
CONTROL_DB = "43e3ff41f39f81799133eccfa6bb9074"   # Notion "WhatsApp Sender Control" > "Sender switch + live status"
CHATS_DB = "43e3ff41f39f81b5aad3ebedec021391"     # Notion "Chats to read (temporary)" under WhatsApp Sender Control
TALKING = ("Replied", "Interested", "Azeem handling")   # leads in a conversation with Azeem
WATCH_HOURS = 20               # open each talking lead's chat about once a day
NUDGE_QUIET_DAYS = 3           # Azeem wrote last and they've been quiet this long -> Claude decides on a nudge
MAX_NUDGES = 2                 # nudges per lead, ever
WAITING_PING_HOURS = 24        # lead wrote last and nobody answered this long -> remind Azeem once
DECISIONS_EVERY_SEC = 1800     # look for Claude's decisions in "Chats to read" this often
NUDGE_BLOCK = re.compile(r"(price|discount|offer|package|rs\.?\s?\d|pkr|\$|usd|aed|£|%|free|deal|guarantee|"
                         r"http|www\.|\{)", re.I)    # a nudge never talks money, offers or links
CONTROL_EVERY_SEC = 120        # read Switch / New per day this often
STATUS_EVERY_SEC = 300         # write the Heartbeat + live numbers this often
LOCK_PORT = 47652              # only one copy runs: the first one holds this local port
VERSION = "2026-12-22 light mode v3"
REGION_OF_PREFIX = [("971", "uae"), ("44", "uk"), ("61", "australia"), ("92", "pk"), ("1", "na")]
REGION_OF_COUNTRY = {"UAE": "uae", "UK": "uk", "US": "na", "Canada": "na", "Australia": "australia",
                     "Pakistan": "pk"}
REGION_TZ = {"uae": "Asia/Dubai", "uk": "Europe/London", "na": "America/New_York",
             "australia": "Australia/Sydney", "pk": "Asia/Karachi", "other": "Asia/Karachi"}
HOME_TZ = ZoneInfo("Asia/Karachi")

# ---------------------------------------------------------------- wording
# Placeholders: {first_name} {company} {niche} {city}. No links (spam signal), short, easy to say no to.
# A lead's own "Message" in Notion is used as its first message when it has one (Claude writes those for
# Excel, Referral and LinkedIn rows). These are the fallbacks.
IDEAS_FIRST = ("Hi {first_name}, Azeem here from Monetize Studio. I can put together 3 short Instagram video "
               "ideas for {company} that could bring in more enquiries this month. Want me to send them here? "
               "Just reply \"yes\".")
# Azeem 22 Dec 2026 picked this ("free ideas, reply yes"). Used for Scraped, Excel and Referral first messages,
# in place of each row's own Message. A "yes" is a reply: loud ping, Azeem (or Claude, from the lead's Notion
# row) sends the 3 ideas.
FIRST = {
    "Scraped": IDEAS_FIRST,
    "Excel": IDEAS_FIRST,
    "Referral": IDEAS_FIRST,
    "LinkedIn": ("Hi {first_name}, Azeem here from Monetize Studio, we connected on LinkedIn. Thanks for sharing "
                 "your number! I'd love to walk you through where {company} could be getting more enquiries from "
                 "Instagram and your website. When suits you for a quick chat this week?"),
}
USE_TEMPLATE_FIRST = {"Scraped", "Excel", "Referral"}   # these ignore the row's own Message
FOLLOWUP = {
    "Scraped": {
        1: ("Hi {first_name}, just bumping this in case it got buried. Happy to send those 3 video ideas for "
            "{company}, just reply \"yes\"."),
        2: ("Hi {first_name}, most businesses we speak to have great work but very few videos showing it, and "
            "that's where enquiries slip away. The 3 ideas for {company} are quick to read. Shall I send them?"),
        3: ("Hi {first_name}, I'll leave it here so I don't crowd your messages. If more enquiries for {company} "
            "becomes a priority, just reply here anytime. All the best!"),
    },
    "LinkedIn": {
        1: ("Hi {first_name}, just making sure this reached you (Azeem from LinkedIn). Is this week good for a "
            "quick chat about {company}?"),
    },
    "Excel": {},
    "Referral": {},
}
for _src in ("LinkedIn", "Excel", "Referral"):          # anything not written above uses the Scraped wording
    for _n in (1, 2, 3):
        FOLLOWUP[_src].setdefault(_n, FOLLOWUP["Scraped"][_n])

# WhatsApp Business greeting/away messages arrive instantly and are NOT a real reply.
AUTO_REPLY_WORDS = ("thank you for contacting", "thanks for contacting", "thank you for reaching",
                    "thanks for reaching", "thank you for your message", "thanks for your message",
                    "we will get back", "we'll get back", "will respond", "will reply", "currently unavailable",
                    "out of office", "away at the moment", "business hours", "working hours", "auto-reply",
                    "automatic reply", "how can we help you today", "how may we help you", "welcome to",
                    # away / closed messages (Azeem 22 Dec: "we are closed on Mondays", "we're not here right now")
                    "we are closed", "we're closed", "currently closed", "closed today", "closed on ",
                    "we are not available", "we're not available", "not available at the moment",
                    "not available right now", "we are away", "we're away", "away right now", "out of the office",
                    "on holiday", "on vacation", "public holiday", "outside our", "after hours", "we will be back",
                    "we'll be back", "we will contact you", "we'll contact you", "we will respond", "our team will")
MOVED_WORDS = ("no longer", "not working", "don't work", "dont work", "left the company", "moved to",
               "not with", "not at ", "wrong number", "not the right person")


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


def region_of(phone, country=""):
    for prefix, region in REGION_OF_PREFIX:
        if phone.startswith(prefix):
            return region
    return REGION_OF_COUNTRY.get(country, "other")


def local_now(region, now=None):
    return (now or dt.datetime.now(dt.timezone.utc)).astimezone(ZoneInfo(REGION_TZ[region]))


def local_today(region, now=None):
    return local_now(region, now).date()


def in_hours(region, now=None):
    t = local_now(region, now)
    return t.weekday() in SEND_WEEKDAYS and SEND_HOURS[0] <= t.hour < SEND_HOURS[1]


def batch_open(region, now=None):
    """How many batches have opened today in the recipient's time (0, 1 or 2). 0 also outside send days/hours."""
    t = local_now(region, now)
    if t.weekday() not in SEND_WEEKDAYS or t.hour >= LAST_SEND_HOUR:
        return 0
    return sum(1 for h, m in BATCH_STARTS if (t.hour, t.minute) >= (h, m))


def ramp_today(state, day):
    first = state.get("first_day")
    week = 0 if not first else max(0, (day - dt.date.fromisoformat(first)).days // 7)
    return RAMP[min(week, len(RAMP) - 1)]


def new_today(state, day):
    """New first messages for the day: the ramp, or the control panel's "New per day" if that is lower."""
    limit = state.get("limit")
    return ramp_today(state, day) if limit is None else max(0, min(ramp_today(state, day), int(limit)))


BUSINESS_WORDS = {"foods", "food", "homes", "home", "traders", "trading", "estate", "studio", "studios", "design",
                  "designs", "group", "co", "ltd", "llc", "interiors", "interior", "properties", "realty", "store",
                  "mart", "collection", "enterprises", "industries", "builders", "developers", "kitchens", "clothing",
                  "textiles", "beverages", "restaurant", "cafe", "salon", "pharma", "motors", "furniture"}


def company_name(lead):
    """The business name, or "your business" when the row's Business is just the person's own name (Excel and
    referral rows often are: "ideas for Saleem Ahmed" would read oddly)."""
    biz, first = (lead["business"] or "").strip(), (lead["first_name"] or "").strip()
    words = re.findall(r"[a-z]+", biz.lower())
    looks_like_a_person = (first and len(words) <= 3 and words and words[0] == first.lower()
                           and not set(words) & BUSINESS_WORDS)
    return "your business" if not biz or looks_like_a_person else biz


def render(template, lead, observation=""):
    return template.format(
        first_name=lead["first_name"] or "there", company=company_name(lead),
        observation=observation, niche=(lead["niche"] or "design").lower(),
        city=lead["city"] or lead["country"] or "your area").replace("  ", " ")


OLD_FIRST = re.compile(r"Came across .+?\. (.*?) We make project/property videos", re.S)


def first_message(lead):
    """The first message. The lead's own Message when it has one (rows saved before 4 Dec carry the old, longer
    scraped wording: those are rebuilt with FIRST, keeping their personal observation line)."""
    if lead["source"] in USE_TEMPLATE_FIRST:
        return render(FIRST[lead["source"]], lead)
    msg = (lead["message"] or "").strip()
    if lead["source"] == "Scraped" and msg:
        old = re.compile(r"Came across " + re.escape(lead["business"] or "") +
                         r"\. (.*?) We make project/property videos", re.S)
        m = old.search(msg) or OLD_FIRST.search(msg)
        if m:
            return render(FIRST["Scraped"], lead, m.group(1).strip())
    if msg:
        return msg
    if lead["source"] == "Scraped":
        return ""                                   # scraped rows always carry their own message
    return render(FIRST[lead["source"]], lead)


def is_auto_reply(texts):
    """True when every incoming message looks like a WhatsApp Business greeting/away message."""
    texts = [t for t in texts if t.strip()]
    return bool(texts) and all(any(w in t.lower() for w in AUTO_REPLY_WORDS) for t in texts)


def snippet(text):
    return re.sub(r"\s+", " ", text or "").strip()[:45].lower()


def new_incoming(msgs, sent_snips, known_in=()):
    """Messages the lead sent AFTER our first outreach message. msgs = [(direction 'in'/'out', text)] in chat order.
    Older chat history (an Excel lead who talked to Azeem months ago) never counts as a reply. If our message isn't
    in the loaded part of the chat, any incoming text we hadn't seen before the first send counts."""
    snips = [s for s in sent_snips if s]
    start = None
    for i, (way, text) in enumerate(msgs):
        if way == "out" and any(snippet(text).startswith(s[:30]) or s[:30] in snippet(text) for s in snips):
            start = i
            break
    if start is not None:
        return [t for way, t in msgs[start + 1:] if way == "in"]
    known = set(known_in)
    return [t for way, t in msgs if way == "in" and snippet(t) not in known]


def manual_out(msgs, sent_snips):
    """True when the chat has a message from the business number, after our first one, that the sender didn't
    write: Azeem is talking to them himself, so automatic messages must stop."""
    snips = [s[:30] for s in sent_snips if s]
    if not snips:
        return False
    ours = lambda t: any(snippet(t).startswith(s) or s in snippet(t) for s in snips)  # noqa: E731
    start = next((i for i, (way, t) in enumerate(msgs) if way == "out" and ours(t)), None)
    return start is not None and any(way == "out" and not ours(t) for way, t in msgs[start + 1:])


def load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state):
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(STATE_FILE)


def load_offers():
    try:
        return json.loads((HERE / "offers.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- self-update from GitHub
def check_updates(state):
    """Download newer sender files from GitHub. Returns True when wa_sender.py changed (caller restarts)."""
    restart = False
    for name in UPDATE_FILES:
        try:
            r = requests.get(RAW + name, timeout=30, params={"t": int(time.time())})
        except requests.RequestException:
            continue
        if r.status_code != 200 or not r.text.strip():
            continue
        path = HERE / name
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        if r.text == old:
            continue
        try:
            if name.endswith(".py"):
                compile(r.text, name, "exec")          # never install a broken file
            elif name.endswith(".json"):
                json.loads(r.text)
        except (SyntaxError, ValueError) as e:
            log(f"update of {name} skipped, file is broken: {e}")
            continue
        path.write_text(r.text, encoding="utf-8")
        log(f"UPDATED {name} from GitHub")
        restart = restart or name.endswith(".py")
    for name in HELPER_FILES + HELPER_IF_MISSING:
        path = HERE / name
        if name in HELPER_IF_MISSING and path.exists():
            continue
        try:
            r = requests.get(RAW + name, timeout=30, params={"t": int(time.time())})
        except requests.RequestException:
            continue
        if r.status_code == 200 and r.content.strip() and (not path.exists() or path.read_bytes() != r.content):
            try:
                path.write_bytes(r.content)
                log(f"UPDATED {name} from GitHub")
            except OSError as e:
                log(f"could not save {name}: {e}")
    try:
        r = requests.get(RAW + "PAUSED", timeout=30, params={"t": int(time.time())})
        paused = r.status_code == 200
    except requests.RequestException:
        paused = state.get("paused", False)
    if paused != state.get("paused", False):
        log("PAUSED from GitHub: no messages until sender/PAUSED is removed." if paused else "Pause lifted.")
        ping("WhatsApp sender " + ("PAUSED" if paused else "running again"),
             "Paused by Claude from GitHub." if paused else "Sending again.")
    state["paused"] = paused
    return restart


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
    if phone.startswith("00"):
        phone = phone[2:]
    elif phone.startswith("03") and len(phone) == 11:          # Pakistani mobile written locally: 03xx...
        phone = "92" + phone[1:]
    status = g("Status")
    source = "Past client" if status == "Past client" else (g("Source") or "Scraped")
    return {"id": page["id"], "business": g("Business"), "first_name": g("First name"), "niche": g("Niche"),
            "city": g("City"), "country": g("Country"), "status": status, "touches": int(g("Touches") or 0),
            "message": g("Message"), "phone": phone, "next": (g("Next follow-up") or "")[:10],
            "last_touch": (g("Last touch") or "")[:10], "region": region_of(phone, g("Country")),
            "contacted": (g("Date contacted") or g("Last touch") or "")[:10], "score": int(g("Fit score") or 0),
            "source": source}


def fetch_leads():
    """Every WhatsApp lead the sender has work on: Queued (first message), Contacted (follow-ups, reply checks,
    Dead check) and Past client (monthly offer)."""
    out, body = [], {"filter": {"and": [
        {"property": "Channel", "select": {"equals": "WhatsApp"}},
        {"or": [{"property": "Status", "select": {"equals": s}}
                for s in ("Queued", "Contacted", "Past client") + TALKING]}]},
        "page_size": 100}
    while True:
        data = notion("POST", f"/databases/{LEADS_DB}/query", body)
        out += [lead_from_page(p) for p in data["results"]]
        if not data.get("has_more"):
            break
        body["start_cursor"] = data["next_cursor"]
    return [l for l in out if len(l["phone"]) >= 8]


def update(lead_id, props):
    notion("PATCH", f"/pages/{lead_id}", {"properties": props})


def d(day):
    return {"date": {"start": day.isoformat()}} if day else {"date": None}


def txt(v):
    return {"rich_text": [{"text": {"content": (v or "")[:1900]}}]}


def sel(v):
    return {"select": {"name": v}}


# ---------------------------------------------------------------- what to do next
def days_since(day_str, today):
    return (today - dt.date.fromisoformat(day_str)).days if day_str else 0


def followup_due(lead, today):
    """The follow-up number (1-3) this contacted lead is due today, or 0."""
    n = lead["touches"]
    if lead["status"] != "Contacted" or n not in FOLLOWUP_AFTER or not lead["contacted"]:
        return 0
    if lead["last_touch"] == today.isoformat():
        return 0                                                    # one message per lead per day at most
    if lead["next"] and lead["next"] > today.isoformat():
        return 0                                                    # "Next follow-up" moved later in Notion
    return n if days_since(lead["contacted"], today) >= FOLLOWUP_AFTER[n] else 0


def is_dead(lead, today):
    """True when a contacted lead has had its chances (all follow-ups + DEAD_AFTER_DAYS) or is a stale old one."""
    if lead["status"] != "Contacted" or not lead["contacted"]:
        return False
    age = days_since(lead["contacted"], today)
    return (lead["touches"] >= 4 and age >= DEAD_AFTER_DAYS) or age >= STALE_DAYS


def day_plan(leads, state, day):
    """How many NEW first messages each region gets on this date (their local date). Worked out once per date
    from today's ramp, shared between the regions that have queued leads, by REGION_WEIGHT."""
    plans = state.setdefault("plan", {})
    key = day.isoformat()
    if key not in plans:
        total = new_today(state, day)
        queued = {}
        for l in leads:
            if l["status"] == "Queued" and l["source"] != "LinkedIn":
                queued[l["region"]] = queued.get(l["region"], 0) + 1
        weights = {r: REGION_WEIGHT.get(r, 1) for r in queued}
        wsum = sum(weights.values()) or 1
        plan = {r: min(queued[r], int(total * w / wsum)) for r, w in weights.items()}
        spare = total - sum(plan.values())
        while spare > 0:                                  # leftovers to the regions with the most still queued
            room = sorted((r for r in plan if queued[r] > plan[r]), key=lambda r: plan[r] - queued[r])
            if not room:
                break
            for r in room[:spare]:
                plan[r] += 1
                spare -= 1
        plans[key] = plan
        for old in [k for k in plans if k < (day - dt.timedelta(days=10)).isoformat()]:
            plans.pop(old)
    return plans[key]


def new_allowed(region, leads, state, now):
    """New first messages this region may still send right now (batch 1 = half its share, batch 2 = the rest)."""
    opened = batch_open(region, now)
    if not opened:
        return 0
    day = local_today(region, now)
    share = day_plan(leads, state, day).get(region, 0)
    upto = math.ceil(share * opened / len(BATCH_STARTS))
    return max(0, upto - state.get("new", {}).get(day.isoformat(), {}).get(region, 0))


def offer_text(state, lead, now):
    month = local_today(lead["region"], now).strftime("%Y-%m")
    offer = load_offers().get(month, "")
    return render(offer, lead) if offer.strip() else ""


def sent_today(state, now=None):
    return state.get("sent_day", {}).get(dt.datetime.now(HOME_TZ).date().isoformat() if not now
                                         else now.astimezone(HOME_TZ).date().isoformat(), 0)


STATUS_HOOK = None             # set in main: writes the control panel State while waiting for the QR scan
NOTION_TEST_PHONES = set()     # control panel "Test phones" (kept in Notion: the GitHub repo is public)


def test_cfg(now=None):
    """sender/test.json (set by Claude on GitHub): {"until": ISO time, "phones": [...], "only": bool,
    "day_minutes": n}. Until 'until':
      - those leads get their messages right away, outside batches and hours (still 90-120 s apart);
      - only = true: NOBODY else is messaged (real leads wait while Azeem tests on his own second phone);
      - day_minutes = n: for those leads one "day" lasts n minutes, so follow-up 1 (day 2) comes after 2n
        minutes, follow-up 2 after 5n, follow-up 3 after 10n, Dead after 14n.
    Ignored after 'until'."""
    try:
        t = json.loads((HERE / "test.json").read_text(encoding="utf-8"))
        until = dt.datetime.fromisoformat(t.get("until", ""))
    except (OSError, ValueError, TypeError):
        return {}
    now = now or dt.datetime.now(dt.timezone.utc)
    if now >= until:
        return {}
    return {"phones": {re.sub(r"\D", "", p) for p in t.get("phones", [])} | NOTION_TEST_PHONES,
            "only": bool(t.get("only")),
            "day_minutes": float(t.get("day_minutes") or 0)}


def load_test(now=None):
    return test_cfg(now).get("phones", set())


def test_due(lead, state, cfg, now):
    """Test lead in fast mode: ('followup', n) / ('dead',) / None, counting minutes since its first message."""
    first = state.get("test_first", {}).get(lead["id"])
    if lead["status"] != "Contacted" or not first:
        return None
    mins = (now.timestamp() - first) / 60
    dm = cfg["day_minutes"]
    if now.timestamp() - state.get("test_last", {}).get(lead["id"], 0) < dm * 60:
        return None                                                   # one message per test "day"
    n = lead["touches"]
    if n in FOLLOWUP_AFTER and mins >= FOLLOWUP_AFTER[n] * dm:
        return ("followup", n)
    if n >= 4 and mins >= DEAD_AFTER_DAYS * dm:
        return ("dead",)
    return None


def next_job(leads, state, now=None):
    """The next thing to do, most important first:
       ('dead', lead) any time  >  ('followup', lead, n)  >  ('new', lead) for LinkedIn  >  ('offer', lead)
       >  ('new', lead) for everyone else (regional batches, Excel then Referral then best-scored scraped).
    Messages only go out Mon-Sat in the recipient's hours, and never past today's daily maximum."""
    now = now or dt.datetime.now(dt.timezone.utc)
    skip = set(state.get("skip", [])) | {k for k, t in state.get("hold", {}).items() if t > now.timestamp()}
    home_day = now.astimezone(HOME_TZ).date()
    capped = sent_today(state, now) >= DAILY_MAX_FACTOR * ramp_today(state, home_day)
    paused = (state.get("paused") or state.get("panel_paused")
              or state.get("brake_until", 0) > now.timestamp())
    jobs = []
    allowed = {}
    cfg = test_cfg(now)
    test = cfg.get("phones", set())
    for l in leads:
        if l["id"] in skip:
            continue
        if cfg.get("only") and l["phone"] not in test:
            continue                                              # test-only mode: real leads wait
        if l["phone"] in test and cfg.get("day_minutes"):
            if paused:
                continue
            due = test_due(l, state, cfg, now)
            if due and due[0] == "dead":
                jobs.append((0, 0, "", ("dead", l)))
            elif due:
                jobs.append((1, due[1], l["contacted"], ("followup", l, due[1])))
            elif l["status"] == "Queued":
                jobs.append((2, 0, "", ("new", l)))
            continue
        today = local_today(l["region"], now)
        if not KEEP_FOR_OFFERS and is_dead(l, today):
            jobs.append((0, 0, "", ("dead", l)))
            continue
        if l["phone"] in test and l["status"] == "Queued" and not capped and not paused:
            jobs.append((2, 0, "", ("new", l)))
            continue
        if capped or paused or not in_hours(l["region"], now):
            continue
        n = followup_due(l, today)
        if n:
            jobs.append((1, n, l["contacted"], ("followup", l, n)))
        elif l["status"] == "Queued" and l["source"] == "LinkedIn":
            jobs.append((2, 0, "", ("new", l)))
        elif (l["status"] == "Past client" and today.day in OFFER_DAYS
              and l["last_touch"][:7] != today.strftime("%Y-%m")
              and l["id"] not in state.get("offers", {}).get(today.strftime("%Y-%m"), [])
              and offer_text(state, l, now)):
            jobs.append((3, 0, "", ("offer", l)))
        elif l["status"] == "Queued":
            if l["region"] not in allowed:
                allowed[l["region"]] = new_allowed(l["region"], leads, state, now)
            if allowed[l["region"]] > 0:
                jobs.append((4, SOURCE_ORDER.get(l["source"], 2), -l["score"], ("new", l)))
    jobs.sort(key=lambda j: j[:3])
    return jobs[0][3] if jobs else None


# ---------------------------------------------------------------- WhatsApp Web
class WhatsApp:
    URL = "https://web.whatsapp.com"

    def __init__(self, headless=True):
        """Light mode (22 Dec, Azeem's laptop lagged while the sender was open): no window, no pictures/videos/fonts
        downloaded, fewer Chrome processes. A window opens only when the QR code must be scanned."""
        from playwright.sync_api import sync_playwright
        self.headless = headless
        self.pw = sync_playwright().start()
        self.ctx = self.pw.chromium.launch_persistent_context(
            str(HERE / "wa_profile"), headless=headless, viewport={"width": 1000, "height": 750},
            args=LIGHT_ARGS)
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        if headless:                                         # WhatsApp refuses "HeadlessChrome": look like Chrome
            try:
                ua = self.page.evaluate("navigator.userAgent").replace("HeadlessChrome", "Chrome")
                cdp = self.ctx.new_cdp_session(self.page)
                cdp.send("Network.setUserAgentOverride", {"userAgent": ua, "platform": "Windows"})
                self._cdp = cdp                               # keep it alive
            except Exception as e:
                log(f"could not set the browser name: {str(e)[:80]}")
            self.ctx.route("**/*", lambda route: route.abort()
                           if route.request.resource_type in ("image", "media", "font") else route.continue_())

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

    def goto(self, url):
        """Open a WhatsApp Web address. WhatsApp Web is heavy and on a slow line its 'load' event can take more than
        30 s (22 Dec: every send failed with 'Page.goto: Timeout 30000ms'). So only wait for the page to start
        loading; the callers then wait for the chat list / typing box themselves."""
        try:
            self.page.goto(url, wait_until="commit", timeout=90_000)
        except Exception as e:
            log(f"page slow to open ({str(e)[:80]}), waiting for it anyway")

    def ensure_login(self):
        self.goto(self.URL)
        if self.logged_in(90):
            return
        if self.headless:                                    # the QR code needs a visible window: reopen with one
            self.close()
            self.__init__(headless=False)
            self.goto(self.URL)
            if self.logged_in(90):
                return
        log("Not logged in: scan the QR code in the WhatsApp window with the business phone.")
        ping("ACTION: Scan the WhatsApp QR code", "The lead sender on your laptop is logged out of WhatsApp Web. "
             "Open the sender window and scan the QR code with the business phone (0309 9222667).", loud=True)
        while not self.logged_in(300):
            log("Still waiting for the QR scan...")
            if STATUS_HOOK:
                STATUS_HOOK("Waiting for QR scan")

    def open_chat(self, phone, text=""):
        """'ok' (chat open), 'invalid' (number not on WhatsApp) or 'error'."""
        url = f"{self.URL}/send?phone={phone}" + (f"&text={quote(text)}" if text else "")
        self.goto(url)
        box = "footer div[contenteditable='true']"
        for _ in range(90):                                  # up to ~90 s for the chat to open
            if self.page.locator(box).count():
                time.sleep(2)
                return "ok"
            try:
                body = self.page.locator("body").inner_text(timeout=5000) if self.page.locator("body").count() else ""
            except Exception:                                # page still loading
                body = ""
            if "invalid" in body.lower() and "phone number" in body.lower():
                return "invalid"
            if self.page.locator("canvas[aria-label*='Scan'], div[data-ref]").count():
                self.ensure_login()
                self.goto(url)
            time.sleep(1)
        return "error"

    BOX = "footer div[contenteditable='true'], div[contenteditable='true'][data-tab='10']"
    ROWS = "div[data-id^='true_'], div[data-id^='false_']"

    def _box(self):
        loc = self.page.locator(self.BOX)
        return loc.last if loc.count() else None

    def out_count(self):
        return max(self.page.locator("div[data-id^='true_']").count(), self.page.locator("div.message-out").count())

    def messages(self):
        """[(direction, text)] for the loaded messages of the open chat, in order. Direction 'in' = they wrote.
        Uses data-id (true_ = sent by us, false_ = theirs); falls back to the message-in/out classes."""
        out, seen = [], set()
        self.partial = False                                 # True if a message could not be read (slow laptop)
        rows = self.page.locator(self.ROWS).all()
        if rows:
            for el in rows:
                try:
                    did = el.get_attribute("data-id", timeout=5000) or ""
                    if did in seen:
                        continue
                    seen.add(did)
                    out.append(("out" if did.startswith("true_") else "in", el.inner_text(timeout=5000)))
                except Exception:
                    self.partial = True
            return out
        for el in self.page.locator("div.message-in, div.message-out").all():
            try:
                cls = el.get_attribute("class", timeout=5000) or ""
                out.append(("in" if "message-in" in cls else "out", el.inner_text(timeout=5000)))
            except Exception:
                self.partial = True
        return out

    def wait_loaded(self, timeout=15):
        """Give the chat history a moment to appear, so the 'already sent?' check sees it."""
        last, steady = -1, 0
        for _ in range(timeout * 2):
            n = self.page.locator(self.ROWS).count()
            steady = steady + 1 if n == last else 0
            if steady >= 3 and n > 0:                      # an empty chat waits the full time, to be sure
                return
            last = n
            time.sleep(0.5)

    def send_open(self, text):
        """Send `text` in the open chat. The link usually pre-types it; if not, it is typed here. True once WhatsApp
        shows a new outgoing message or the typing box empties after Enter (= sent)."""
        box = self._box()
        if box is None:
            return False
        try:
            typed = box.inner_text(timeout=15000).strip()
        except Exception:
            typed = ""
        if snippet(text)[:25] not in snippet(typed):
            box.click()
            self.page.keyboard.press("Control+A")
            self.page.keyboard.press("Backspace")
            self.page.keyboard.insert_text(text)
            time.sleep(1)
        before = self.out_count()
        box.click()
        self.page.keyboard.press("End")
        self.page.keyboard.press("Enter")
        for i in range(30):
            time.sleep(1)
            if self.out_count() > before:
                time.sleep(2)
                return True
            b = self._box()
            try:
                empty = b is not None and not b.inner_text(timeout=5000).strip()
            except Exception:
                empty = False
            if i >= 2 and empty:
                time.sleep(2)
                return True
        return False

    def debug(self):
        """What the page looks like, for a Notion debug row when a send fails (no message text)."""
        q = lambda sel: self.page.locator(sel).count()  # noqa: E731
        try:
            b = self._box()
            blen = len(b.inner_text(timeout=3000)) if b is not None else -1
            foot = self.page.locator("footer").first.evaluate(
                "e => e.outerHTML.replace(/>[^<]*</g, '><').slice(0, 700)") if q("footer") else "no footer"
        except Exception as e:
            blen, foot = -2, f"error {e}"[:200]
        return (f"url={self.page.url[:60]} footer={q('footer')} box={q(self.BOX)} tab10={q('[data-tab=\'10\']')} "
                f"out_dataid={q('div[data-id^=\'true_\']')} in_dataid={q('div[data-id^=\'false_\']')} "
                f"message-out={q('div.message-out')} message-in={q('div.message-in')} boxlen={blen} | {foot}")


# ---------------------------------------------------------------- one job
def handle_reply(lead, texts, state):
    said = " | ".join(t.replace("\n", " ") for t in texts)[-400:]
    moved = lead["source"] == "Referral" and any(w in said.lower() for w in MOVED_WORDS)
    update(lead["id"], {"Status": sel("Replied"), "Next follow-up": d(None),
                        "Reply": txt(("MOVED? " if moved else "") + said),
                        "Date replied": d(dt.datetime.now(HOME_TZ).date()),
                        "Last touch": d(dt.datetime.now(HOME_TZ).date())})
    bump(state, "replies", lead)
    bump(state, f"reply_on:{min(max(lead['touches'], 1), 4)}")     # which message they answered
    log(f"REPLIED: {lead['business']} (+{lead['phone']}): {said[:120]}")
    ping(f"🔴 ACTION: {lead['business'] or lead['first_name']} replied on WhatsApp",
         f"+{lead['phone']} ({lead['source']}): {said[:300]}\n"
         + ("Looks like they changed company: ask where they are now.\n" if moved else "")
         + "Over to you. All follow-ups for them have stopped.", loud=True)


def check_reply(wa, lead, state):
    """Open the lead's chat; True if they replied since our first message (handed to Azeem)."""
    res = wa.open_chat(lead["phone"])
    state.setdefault("checked", {})[lead["id"]] = time.time()
    if res != "ok":
        return False
    msgs = wa.messages()
    sent = state.get("sent", {}).get(lead["id"], [])
    texts = new_incoming(msgs, sent, state.get("known_in", {}).get(lead["id"], []))
    if texts and not is_auto_reply(texts):
        handle_reply(lead, texts, state)
        return True
    if manual_out(msgs, sent):
        update(lead["id"], {"Status": sel("Azeem handling"), "Next follow-up": d(None),
                            "Reply": txt("Azeem wrote to them himself, so automatic messages stopped.")})
        log(f"AZEEM IS CHATTING with {lead['business']}: automatic messages stopped.")
        return True
    return False


def fail(lead, state, why):
    n = state.setdefault("fails", {}).get(lead["id"], 0) + 1
    state["fails"][lead["id"]] = n
    state["fail_run"] = state.get("fail_run", 0) + 1
    bump(state, "failed")
    state["last_error"] = f"{dt.datetime.now(HOME_TZ):%d %b %H:%M} {lead['business']}: {why}"
    log(f"FAILED (try {n}): {lead['business']} (+{lead['phone']}): {why}")
    # A laptop/WhatsApp Web hiccup is not the lead's fault (Azeem 22 Dec): never mark them Bounced or Dead for
    # it. Try them again in 2 hours (the chat is checked first, so a message that did go out is never re-sent).
    # Numbers that are not on WhatsApp are handled in do_job (Bounced at once, not counted in the target).
    state.setdefault("hold", {})[lead["id"]] = time.time() + 2 * 3600
    if n >= 6:                                       # keeps failing: park it (no Notion change) for Claude to look at
        state.setdefault("skip", []).append(lead["id"])
    if state["fail_run"] >= FAIL_BRAKE:
        state["brake_until"] = time.time() + BRAKE_HOURS * 3600
        state["fail_run"] = 0
        log(f"{FAIL_BRAKE} failures in a row: pausing {BRAKE_HOURS} h to protect the number.")
        ping("ACTION: WhatsApp sender paused itself", f"{FAIL_BRAKE} messages in a row failed. Paused for "
             f"{BRAKE_HOURS} hours to protect the number. Check WhatsApp on the business phone for a warning, "
             "and tell Claude.", loud=True)


def bump(state, key, lead=None):
    """Count one event for today's results row (Karachi date), in total and per source. Kept in the state file so
    a restart (update or crash) never loses the day's numbers."""
    day = dt.datetime.now(HOME_TZ).date().isoformat()
    st = state.setdefault("stats", {}).setdefault(day, {})
    st[key] = st.get(key, 0) + 1
    if lead is not None:
        k = f"{key}:{lead['source']}"
        st[k] = st.get(k, 0) + 1
    for old in [k for k in state["stats"] if k < (dt.date.fromisoformat(day) - dt.timedelta(days=40)).isoformat()]:
        state["stats"].pop(old)


SRC_SHORT = {"Scraped": "scraped", "Excel": "Excel", "Referral": "referral", "LinkedIn": "LinkedIn",
             "Past client": "past clients"}


def results_notes(st, queued):
    """One line for the Daily Runs row, in a fixed format the monthly scorecard adds up."""
    def part(key):
        bits = [f"{SRC_SHORT[s]} {st[f'{key}:{s}']}" for s in SRC_SHORT if st.get(f"{key}:{s}")]
        return f"{st.get(key, 0)}" + (f" ({', '.join(bits)})" if bits else "")
    by_msg = ", ".join(f"{name} {st[k]}" for k, name in (("reply_on:1", "first msg"), ("reply_on:2", "FU1"),
                                                         ("reply_on:3", "FU2"), ("reply_on:4", "FU3"))
                       if st.get(k))
    return (f"New {part('new')}. Follow-ups {part('followups')}. Offers {st.get('offers', 0)}. "
            f"Replies {part('replies')}" + (f" [after: {by_msg}]" if by_msg else "") + ". "
            f"Dead {st.get('dead', 0)}. Not on WhatsApp {st.get('not_on_wa', 0)}. Failed {st.get('failed', 0)}. "
            f"Queued now: {queued}.")


def write_results_row(state, day, queued):
    """Daily Runs row 'WhatsApp daily YYYY-MM-DD' for a finished Karachi day (once)."""
    st = state.get("stats", {}).get(day, {})
    target = ramp_today(state, dt.date.fromisoformat(day))
    notion("POST", "/pages", {"parent": {"database_id": RUNS_DB}, "properties": {
        "Run": {"title": [{"text": {"content": f"WhatsApp daily {day}"}}]}, "Channel": sel("WhatsApp"),
        "Date": {"date": {"start": day}}, "Target": {"number": target}, "Done": {"number": st.get("new", 0)},
        "Result": sel("Done" if st.get("new", 0) >= target else "Partial"),
        "Notes": txt(results_notes(st, queued))}})
    state.setdefault("reported", []).append(day)
    state["reported"] = state["reported"][-60:]


def debug_row(wa, state, lead):
    """Write what WhatsApp Web looked like to Notion Daily Runs (max 4 a day) so Claude can fix selectors remotely."""
    day = dt.datetime.now(HOME_TZ).date().isoformat()
    n = state.setdefault("debug_day", {}).get(day, 0)
    if n >= 4:
        return
    state["debug_day"] = {day: n + 1}
    try:
        notion("POST", "/pages", {"parent": {"database_id": RUNS_DB}, "properties": {
            "Run": {"title": [{"text": {"content": f"Sender debug {dt.datetime.now(HOME_TZ):%Y-%m-%d %H:%M}"}}]},
            "Channel": sel("WhatsApp"), "Date": {"date": {"start": day}}, "Result": sel("Failed"),
            "Notes": txt(f"{lead['business']} +{lead['phone']}: {wa.debug()}")}})
    except Exception as e:
        log(f"debug row failed: {e}")


def remember_sent(state, lead, text):
    state.setdefault("sent", {}).setdefault(lead["id"], []).append(snippet(text))
    state["sent"][lead["id"]] = state["sent"][lead["id"]][-6:]
    day = dt.datetime.now(HOME_TZ).date().isoformat()
    per_day = state.setdefault("sent_day", {})      # (22 Dec bug: this line raised KeyError on the very first send,
    per_day[day] = per_day.get(day, 0) + 1          #  so a delivered message was counted as failed and re-sent)
    for old in [k for k in per_day if k < (dt.date.fromisoformat(day) - dt.timedelta(days=14)).isoformat()]:
        per_day.pop(old)
    state["fail_run"] = 0


# ---------------------------------------------------------------- never the same message twice
def job_key(job, now=None):
    """What this message is, e.g. 'new', 'followup:2', 'offer:2027-01'. One delivery per key per lead, ever."""
    kind = job[0]
    if kind == "followup":
        return f"followup:{job[2]}"
    if kind == "offer":
        return "offer:" + local_today(job[1]["region"], now).strftime("%Y-%m")
    return kind


def delivered(state, lead_id, key):
    return key in state.get("delivered", {}).get(lead_id, {})


def mark_delivered(state, lead, key):
    """Written to disk the moment WhatsApp shows the message as sent, before any Notion update, so a crash or
    error afterwards can never cause a second send."""
    state.setdefault("delivered", {}).setdefault(lead["id"], {})[key] = time.time()
    save_state(state)


def norm(text):
    return re.sub(r"\s+", " ", text or "").strip().lower()


class ChatUnreadable(Exception):
    """The chat could not be read completely, so we can't be sure the message isn't there already."""


def text_in_chat(wa, text):
    """True if this exact message (first 60 characters) is already one of our sent messages in the open chat.
    Raises ChatUnreadable if part of the chat could not be read twice in a row (then nothing is sent)."""
    needle = norm(text)[:60]
    for _ in range(2):
        if any(way == "out" and needle in norm(t) for way, t in wa.messages()):
            return True
        if not getattr(wa, "partial", False):
            return False
        time.sleep(3)
    raise ChatUnreadable("chat did not load fully")


def do_job(wa, job, state):
    """Run one job. Returns True if a message was SENT (so the 90-120 s gap applies)."""
    kind, lead = job[0], job[1]
    today = local_today(lead["region"])
    if kind in ("followup", "dead") and check_reply(wa, lead, state):
        return False
    if kind == "dead":
        update(lead["id"], {"Status": sel("Dead"), "Next follow-up": d(None), "Last touch": d(today)})
        log(f"DEAD (no reply): {lead['business']}")
        bump(state, "dead", lead)
        return False
    if kind == "new":
        text = first_message(lead)
    elif kind == "offer":
        text = offer_text(state, lead, None)
    else:
        text = render(FOLLOWUP.get(lead["source"], FOLLOWUP["Scraped"])[job[2]], lead)
    if not text or re.search(r"\{\w+\}", text):
        fail(lead, state, "message text missing or has a {placeholder}")
        return False
    key = job_key(job)
    if delivered(state, lead["id"], key):                 # sent before, but Notion wasn't updated: only update
        log(f"already delivered ({key}), only updating Notion: {lead['business']}")
        record_sent(state, job, lead, today, text, resent=False)
        return False
    res = wa.open_chat(lead["phone"], text)
    if res == "invalid":
        update(lead["id"], {"Status": sel("Bounced"), "Last touch": d(dt.datetime.now(HOME_TZ).date()), "Reply": txt("Not on WhatsApp"), "Next follow-up": d(None)})
        log(f"NOT ON WHATSAPP: {lead['business']} (+{lead['phone']})")
        bump(state, "not_on_wa", lead)
        state.setdefault("skip", []).append(lead["id"])
        return False
    if res != "ok":
        fail(lead, state, "chat did not open")
        return False
    if kind == "new":
        history = wa.messages()
        incoming = [t for way, t in history if way == "in"]
        if lead["source"] in ("Scraped", "LinkedIn") and incoming and not is_auto_reply(incoming):
            handle_reply(lead, incoming[-3:], state)       # they already wrote to the business number: Azeem's
            return False
        state.setdefault("known_in", {})[lead["id"]] = [snippet(t) for t in incoming[-20:]]
    wa.wait_loaded()
    try:
        already = text_in_chat(wa, text)
    except ChatUnreadable:
        fail(lead, state, "chat did not load fully, NOT sent (tries again later)")
        return False
    if already:
        log(f"already in the chat (an earlier try did send): {lead['business']}")
    else:
        ok = wa.send_open(text)
        if not ok:                                         # WhatsApp may have sent it anyway: look before failing
            time.sleep(4)
            ok = text_in_chat(wa, text)
        if not ok:
            debug_row(wa, state, lead)
            fail(lead, state, "message did not send")
            return False
    mark_delivered(state, lead, key)
    try:
        remember_sent(state, lead, text)
    except Exception as e:                                 # counting must never turn a sent message into a failure
        log(f"counting error after send (message WAS sent): {e}")
    record_sent(state, job, lead, today, text)
    return True


def record_sent(state, job, lead, today, text, resent=True):
    """Notion + counters after a delivered message. If this raises, the message still counts as sent (see main)."""
    kind = job[0]
    if kind == "new":
        update(lead["id"], {"Status": sel("Contacted"), "Touches": {"number": 1}, "Date contacted": d(today),
                            "Last touch": d(today), "Outreach day": d(today),
                            "Next follow-up": d(today + dt.timedelta(days=FOLLOWUP_AFTER[1]))})
        if lead["source"] != "LinkedIn" and lead["phone"] not in load_test():
            day = today.isoformat()
            state.setdefault("new", {}).setdefault(day, {})
            state["new"][day][lead["region"]] = state["new"][day].get(lead["region"], 0) + 1
            state.setdefault("first_day", dt.datetime.now(HOME_TZ).date().isoformat())
        bump(state, "new", lead)
    elif kind == "offer":
        month = today.strftime("%Y-%m")
        state.setdefault("offers", {}).setdefault(month, []).append(lead["id"])
        update(lead["id"], {"Touches": {"number": lead["touches"] + 1}, "Last touch": d(today)})
        bump(state, "offers", lead)
    else:
        n = job[2]
        start = dt.date.fromisoformat(lead["contacted"])
        nxt = start + dt.timedelta(days=FOLLOWUP_AFTER.get(n + 1, DEAD_AFTER_DAYS))   # next FU, or the Dead day
        update(lead["id"], {"Touches": {"number": n + 1}, "Last touch": d(today), "Next follow-up": d(nxt)})
        bump(state, "followups", lead)
    if lead["phone"] in load_test():
        if kind == "new":
            state.setdefault("test_first", {})[lead["id"]] = time.time()
        state.setdefault("test_last", {})[lead["id"]] = time.time()
    if not resent:
        return
    log(f"SENT {kind}{' ' + str(job[2]) if kind == 'followup' else ''}: {lead['business']} (+{lead['phone']}, "
        f"{lead['source']}, {lead['region']})")
    label = {"new": "first message", "offer": "monthly offer"}.get(kind) or f"follow-up {job[2]}"
    state["last_sent"] = f"{dt.datetime.now(HOME_TZ):%d %b %H:%M} {label} to {lead['business']} (+{lead['phone']})"
    state["last_sent_at"] = time.time()


# ---------------------------------------------------------------- conversations: follow up only when they go quiet
# Azeem (22 Dec): the sender never ANSWERS a lead. Azeem handles every reply. The sender only reads chats with
# leads who are talking to Azeem, to know whether a follow-up is due:
#   - the lead wrote last  -> waiting on Azeem: no follow-up (Azeem is reminded once after a day);
#   - Azeem wrote last and the lead has been quiet NUDGE_QUIET_DAYS -> the chat is copied to Notion "Chats to read";
#     Claude reads it once a day and decides: Nudge (with a short, plain nudge), No follow-up (meeting booked,
#     not interested, finished, waiting on Azeem) or Ask Azeem (unsure);
#   - the sender carries out the decision, only if nobody wrote since the copy, then deletes the copy.
def chat_lines(msgs, limit=30):
    return "\n".join(("Lead: " if way == "in" else "Us: ") + re.sub(r"\s+", " ", t).strip()[:300]
                      for way, t in msgs[-limit:])[-1900:]


def copy_chat(lead, msgs, c, quiet_days):
    notion("POST", "/pages", {"parent": {"database_id": CHATS_DB}, "properties": {
        "Lead": {"title": [{"text": {"content": (lead["business"] or lead["first_name"] or lead["phone"])[:100]}}]},
        "Lead ID": txt(lead["id"]), "Phone": txt("+" + lead["phone"]), "Chat": txt(chat_lines(msgs)),
        "Last message": txt(c["last"]), "Quiet days": {"number": quiet_days},
        "Nudges sent": {"number": c.get("nudges", 0)}}})


def watch_chat(wa, lead, state, now=None):
    """Read a talking lead's chat once; copy it to Notion when a follow-up decision is needed."""
    now = time.time() if now is None else now
    state.setdefault("checked", {})[lead["id"]] = now
    if wa.open_chat(lead["phone"]) != "ok":
        return
    wa.wait_loaded()
    msgs = wa.messages()
    if not msgs:
        return
    way, text = msgs[-1]
    chats = state.setdefault("chat", {})
    c = chats.get(lead["id"], {})
    snip = snippet(text)
    if c.get("last") != snip:                                   # something new in the chat
        if c and way == "in":
            ping(f"🔴 {lead['business'] or lead['first_name']} wrote again on WhatsApp",
                 f"+{lead['phone']}: {re.sub(chr(10), ' ', text)[:300]}", loud=True)
        c = {"last": snip, "way": way, "since": now, "nudges": c.get("nudges", 0)}
        chats[lead["id"]] = c
    cfg = test_cfg()
    day = cfg["day_minutes"] * 60 if lead["phone"] in cfg.get("phones", ()) and cfg.get("day_minutes") else 86400
    quiet = (now - c["since"]) / day                                # in days (test phone: in test "days")
    if way == "in":
        if not c.get("reminded") and quiet * 24 >= WAITING_PING_HOURS:
            c["reminded"] = True
            ping(f"⏳ {lead['business'] or lead['first_name']} is waiting for your answer",
                 f"+{lead['phone']} wrote {int(quiet * 24)} h ago and nobody has answered yet.", loud=True)
        return
    if quiet >= NUDGE_QUIET_DAYS and c.get("nudges", 0) < MAX_NUDGES and c.get("copied") != snip:
        copy_chat(lead, msgs, c, int(quiet))
        c["copied"] = snip
        log(f"CHAT COPIED for Claude to read: {lead['business']} (quiet {int(quiet)} days)")


def nudge_ok(text):
    return bool(text) and 3 <= len(text) <= 300 and not NUDGE_BLOCK.search(text)


def pending_decisions():
    data = notion("POST", f"/databases/{CHATS_DB}/query", {
        "filter": {"property": "Decision", "select": {"is_not_empty": True}}, "page_size": 50})
    out = []
    for p in data.get("results", []):
        g = lambda k: _plain(p["properties"].get(k))  # noqa: E731
        out.append({"row": p["id"], "lead_id": g("Lead ID"), "phone": re.sub(r"\D", "", g("Phone") or ""),
                    "name": g("Lead"), "decision": g("Decision"), "nudge": (g("Nudge text") or "").strip(),
                    "reason": g("Reason"), "last": g("Last message")})
    return out


def delete_row(row_id):
    notion("PATCH", f"/pages/{row_id}", {"archived": True})


def act_on_decisions(wa, state, now=None):
    """Carry out Claude's decisions from "Chats to read", then delete each copy. Returns True if a nudge was sent."""
    now_dt = now or dt.datetime.now(dt.timezone.utc)
    chats = state.setdefault("chat", {})
    for r in pending_decisions():
        c = chats.setdefault(r["lead_id"], {})
        name = r["name"] or "+" + r["phone"]
        if r["decision"] == "Ask Azeem":
            ping(f"🟠 Claude: {name} needs your call", f"+{r['phone']}: {r['reason'][:300]}", loud=True)
            delete_row(r["row"])
            continue
        if r["decision"] != "Nudge":
            log(f"no follow-up for {name}: {r['reason'][:100]}")
            delete_row(r["row"])
            continue
        if not nudge_ok(r["nudge"]) or c.get("nudges", 0) >= MAX_NUDGES:
            ping(f"🟠 Nudge for {name} not sent", f"It broke the rules (money, offers, links, length or the "
                 f"2-nudge limit): \"{r['nudge'][:200]}\". Over to you.", loud=True)
            delete_row(r["row"])
            continue
        cfg = test_cfg(now_dt)
        is_test = r["phone"] in cfg.get("phones", ())
        if state.get("panel_paused") or (cfg.get("only") and not is_test):
            continue                                            # keep it for later
        if not is_test and not in_hours(region_of(r["phone"]), now_dt):
            continue
        key = f"nudge:{r['row']}"                               # one nudge per copied chat, ever
        if delivered(state, r["lead_id"], key):
            delete_row(r["row"])
            continue
        if wa.open_chat(r["phone"], r["nudge"]) != "ok":
            continue
        wa.wait_loaded()
        msgs = wa.messages()
        if not msgs or (snippet(msgs[-1][1]) != r["last"] and not text_in_chat(wa, r["nudge"])):
            log(f"chat with {name} changed since it was copied: no nudge, it will be read again")
            c.pop("copied", None)
            delete_row(r["row"])
            continue
        if not text_in_chat(wa, r["nudge"]):
            if not wa.send_open(r["nudge"]):
                time.sleep(4)
                if not text_in_chat(wa, r["nudge"]):
                    log(f"nudge to {name} did not send, will try again")
                    continue
        state.setdefault("delivered", {}).setdefault(r["lead_id"], {})[key] = time.time()
        c["nudges"] = c.get("nudges", 0) + 1
        save_state(state)
        delete_row(r["row"])
        try:
            update(r["lead_id"], {"Last touch": d(dt.datetime.now(HOME_TZ).date())})
        except Exception as e:
            log(f"Notion update after nudge failed (nudge WAS sent): {e}")
        bump(state, "nudges")
        log(f"SENT nudge {c['nudges']}: {name} (+{r['phone']})")
        state["last_sent"] = f"{dt.datetime.now(HOME_TZ):%d %b %H:%M} nudge {c['nudges']} to {name}"
        state["last_sent_at"] = time.time()
        return True                                             # one per round, then the normal gap
    return False


def sweep_replies(wa, leads, state, until):
    """While waiting out the gap between messages: open chats of contacted leads not checked recently."""
    checked = state.setdefault("checked", {})
    todo = sorted((l for l in leads if l["status"] == "Contacted"), key=lambda l: checked.get(l["id"], 0))
    replies = 0
    for l in todo:
        if time.time() > until - 20 or STOP_FILE.exists():
            break
        if time.time() - checked.get(l["id"], 0) < RECHECK_HOURS * 3600:
            break
        try:
            if check_reply(wa, l, state):
                l["status"] = "Replied"
                replies += 1
        except Exception as e:
            log(f"reply check failed for {l['business']}: {e}")
    cfg = test_cfg()
    every = lambda l: (cfg["day_minutes"] * 60 if l["phone"] in cfg.get("phones", ()) and cfg.get("day_minutes")  # noqa: E731
                       else WATCH_HOURS * 3600)
    talking = sorted((l for l in leads if l["status"] in TALKING),
                     key=lambda l: checked.get(l["id"], 0) + every(l))
    for l in talking:
        if time.time() > until - 20 or STOP_FILE.exists():
            break
        if time.time() - checked.get(l["id"], 0) < every(l):
            continue
        try:
            watch_chat(wa, l, state)
        except Exception as e:
            log(f"chat watch failed for {l['business']}: {e}")
    while time.time() < until and not STOP_FILE.exists():
        time.sleep(1)
    return replies


def queue_report(leads):
    q = {}
    for l in leads:
        if l["status"] == "Queued":
            q[l["region"]] = q.get(l["region"], 0) + 1
    names = {"uae": "UAE", "uk": "UK", "na": "US", "australia": "AU", "pk": "PK", "other": "other"}
    return ", ".join(f"{names.get(r, r)} {n}" for r, n in sorted(q.items())) or "EMPTY"


RESTART_CODE = 3
STOP_CODE = 5                  # start_sender.bat stops for good on this (stopped by you, or already running)
STOP_FILE = HERE / "STOP"      # stop_sender.bat creates it; start_sender.bat removes it


# ---------------------------------------------------------------- control panel (Notion) + one copy only
def single_instance():
    """Hold a local port so a second copy (double start, autostart + manual) exits at once instead of sending
    the same messages twice."""
    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", LOCK_PORT))
        sock.listen(1)
    except OSError:
        log("Another copy of the sender is already running, so this one stops.")
        sys.exit(STOP_CODE)
    try:
        (HERE / "sender.pid").write_text(str(os.getpid()))
    except OSError:
        pass
    return sock


def read_control(state):
    """Read Switch (Run/Pause) and New per day from Notion. Keeps the last known values if Notion is down."""
    try:
        rows = notion("POST", f"/databases/{CONTROL_DB}/query", {"page_size": 1}).get("results", [])
    except Exception as e:
        log(f"control panel not reachable, keeping last settings: {str(e)[:120]}")
        return
    if not rows:
        return
    pr = rows[0]["properties"]
    state["control_id"] = rows[0]["id"]
    paused = _plain(pr.get("Switch")) == "Pause"
    if paused != state.get("panel_paused", False):
        log("PAUSED from the Notion control panel (replies are still watched)." if paused
            else "Switch back on Run in Notion: sending again.")
        ping("WhatsApp sender " + ("PAUSED" if paused else "running again"),
             "Switch set to Pause in Notion. Nothing goes out until it is Run again." if paused
             else "Switch set to Run in Notion.")
    state["panel_paused"] = paused
    phones = sorted(re.sub(r"\D", "", p) for p in re.split(r"[,;\n]+", _plain(pr.get("Test phones")) or "") if p.strip())
    phones = ["92" + p[1:] if p.startswith("03") and len(p) == 11 else p for p in phones if len(p) >= 8]
    if phones != state.get("notion_test_phones", []):
        log(f"Test phones from Notion: {len(phones)}")
        state["notion_test_phones"] = phones
    NOTION_TEST_PHONES.clear()
    NOTION_TEST_PHONES.update(phones)
    limit = _plain(pr.get("New per day"))
    limit = None if limit in ("", None) else max(0, int(limit))
    if limit != state.get("limit"):
        log(f"New per day from Notion: {limit if limit is not None else 'ramp'}")
        state["limit"] = limit
        state["plan"] = {}                               # share the new number out again
    return True


def status_label(state, leads, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if state.get("panel_paused") or state.get("paused"):
        return "Paused by you"
    if state.get("brake_until", 0) > now.timestamp():
        return "Self-paused (failures)"
    if sent_today(state, now) >= DAILY_MAX_FACTOR * ramp_today(state, now.astimezone(HOME_TZ).date()):
        return "Daily limit reached"
    if time.time() - state.get("last_sent_at", 0) < 600:
        return "Sending"
    if any(in_hours(r, now) for r in {l["region"] for l in leads}):
        return "Waiting for batch time"
    return "Off hours"


def status_notes(state, leads, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    home = now.astimezone(HOME_TZ).date()
    bits = [f"Today: up to {new_today(state, home)} new first messages"
            + (" (capped in Notion)" if state.get("limit") is not None else " (ramp)")
            + f" + follow-ups, never more than {DAILY_MAX_FACTOR * ramp_today(state, home)} messages a day."]
    if state.get("paused"):
        bits.append("sender/PAUSED is on GitHub (Claude paused it).")
    if state.get("brake_until", 0) > now.timestamp():
        until = dt.datetime.fromtimestamp(state["brake_until"], HOME_TZ)
        bits.append(f"Self-paused after {FAIL_BRAKE} failed sends in a row, until {until:%d %b %H:%M}.")
    bits.append(f"Queued per region: {queue_report(leads)}.")
    return " ".join(bits)


def write_status(state, leads, label=None):
    """Heartbeat + live numbers on the control panel row. Never stops the sender if Notion is down."""
    if not state.get("control_id"):
        return
    now = dt.datetime.now(HOME_TZ)
    st = state.get("stats", {}).get(now.date().isoformat(), {})
    props = {"Heartbeat": {"date": {"start": now.isoformat(timespec="seconds")}},
             "State": sel(label or status_label(state, leads)),
             "Sent today": {"number": sent_today(state)}, "Failed today": {"number": st.get("failed", 0)},
             "Replies today": {"number": st.get("replies", 0)},
             "Queue left": {"number": sum(1 for l in leads if l["status"] == "Queued")},
             "Last message": txt(state.get("last_sent", "")), "Last error": txt(state.get("last_error", "")),
             "Version": txt(VERSION), "Notes": txt(status_notes(state, leads))}
    try:
        notion("PATCH", f"/pages/{state['control_id']}", {"properties": props})
    except Exception as e:
        log(f"status write failed: {str(e)[:120]}")


def restart():
    """Exit with code 3: start_sender.bat starts the (new) file again straight away."""
    log("Restarting with the new version...")
    sys.exit(RESTART_CODE)


def daily_results(state, leads):
    """Results row + ping for the finished Karachi day, once, just after midnight."""
    today = dt.datetime.now(HOME_TZ).date()
    last = state.setdefault("summary_day", today.isoformat())
    if last == today.isoformat():
        return
    state["summary_day"] = today.isoformat()
    day = last
    if day in state.get("reported", []):
        return
    queued = queue_report(leads)
    note = results_notes(state.get("stats", {}).get(day, {}), queued)
    try:
        write_results_row(state, day, queued)
    except Exception as e:
        log(f"results row for {day} failed: {e}")
    ping(f"📱 WhatsApp sender, {dt.date.fromisoformat(day):%d %b}", note, loud=queued == "EMPTY")
    save_state(state)


def work_due(leads, state, now=None):
    """True while there is something for the browser to do: a message due now, or a chat due for a reply check."""
    now = now or time.time()
    if next_job(leads, state):
        return True
    checked = state.get("checked", {})
    for l in leads:
        if l["status"] == "Contacted" and now - checked.get(l["id"], 0) >= RECHECK_HOURS * 3600:
            return True
        if l["status"] in TALKING and now - checked.get(l["id"], 0) >= WATCH_HOURS * 3600:
            return True
    return False


def nap(state, leads):
    """Browser closed (Chrome uses no memory now). Wake when work is due, Notion says so, or a new version is out.
    Returns (leads, reason): reason is 'work', 'stop' or 'update'."""
    log("Nothing due: WhatsApp closed until the next job.")
    write_status(state, leads, "Sleeping (browser closed)")
    while True:
        for _ in range(NAP_CHECK_SEC):
            if STOP_FILE.exists():
                return leads, "stop"
            time.sleep(1)
        read_control(state)
        if check_updates(state):                      # browser is closed, so updating now costs nothing
            return leads, "update"
        try:
            leads = fetch_leads()
        except Exception as e:
            log(f"Notion read failed while sleeping: {e}")
            continue
        write_status(state, leads, "Sleeping (browser closed)")
        daily_results(state, leads)
        if work_due(leads, state):
            return leads, "work"
        save_state(state)


def main():
    global ENV
    ENV = load_env()
    if not ENV.get("NOTION_TOKEN"):
        sys.exit("NOTION_TOKEN missing: put it in sender/.env (see README.md).")
    lock = single_instance()  # noqa: F841  (kept open while the sender runs)
    state = load_state()
    if state.get("reset_token") != RESET_TOKEN:          # one-off reset pushed from GitHub
        for k in ("brake_until", "fail_run", "fails", "skip", "hold"):
            state.pop(k, None)
        state["reset_token"] = RESET_TOKEN
        save_state(state)
    if check_updates(state):
        save_state(state)
        restart()
    summary_day = dt.datetime.now(HOME_TZ).date()
    read_control(state)
    write_status(state, [], "Starting")
    leads = []
    global STATUS_HOOK
    STATUS_HOOK = lambda label: write_status(state, leads, label)  # noqa: E731
    wa = WhatsApp()
    new_version = stopped = False
    try:
        wa.ensure_login()
        log("Sender started.")
        write_status(state, leads, "Logged in - loading leads")
        today_ramp = ramp_today(state, summary_day)
        ping("WhatsApp sender started", f"Today up to {today_ramp} new first messages in 2 batches per region, plus "
             f"follow-ups (day 2, 5, 10), 90-120 s apart.")
        fetched, updated, controlled, statused, decided = 0, time.time(), time.time(), 0, 0
        while True:
            if STOP_FILE.exists():
                stopped = True
                break
            if time.time() - controlled > CONTROL_EVERY_SEC:
                controlled = time.time()
                read_control(state)
            if time.time() - updated > UPDATE_EVERY_MIN * 60:
                updated = time.time()
                if check_updates(state):
                    new_version = True
                    break
            if time.time() - fetched > 600:              # refresh from Notion every 10 minutes
                leads, fetched = fetch_leads(), time.time()
            if time.time() - statused > STATUS_EVERY_SEC:
                statused = time.time()
                write_status(state, leads)
            if time.time() - decided > DECISIONS_EVERY_SEC:
                decided = time.time()
                try:
                    if act_on_decisions(wa, state):
                        save_state(state)
                        sweep_replies(wa, leads, state, time.time() + gap_seconds())
                        continue
                except Exception as e:
                    log(f"decisions check failed: {e}")
            job = next_job(leads, state)
            if not job and leads and not work_due(leads, state):
                save_state(state)
                wa.close()
                leads, why = nap(state, leads)
                if why == "stop":
                    stopped = True
                    break
                if why == "update":
                    new_version = True
                    break
                wa = WhatsApp()
                wa.ensure_login()
                fetched = time.time()
                continue
            if not job:
                sweep_replies(wa, leads, state, time.time() + CONTROL_EVERY_SEC)
            else:
                try:
                    sent = do_job(wa, job, state)
                except Exception as e:
                    log(f"error on {job[1]['business']}: {e}")
                    traceback.print_exc()
                    if delivered(state, job[1]["id"], job_key(job)):   # message went out: never a failure,
                        state.setdefault("hold", {})[job[1]["id"]] = time.time() + 1800   # Notion retried later
                        state["last_error"] = (f"{dt.datetime.now(HOME_TZ):%d %b %H:%M} sent to "
                                               f"{job[1]['business']}, Notion update failed: {str(e)[:120]}")
                        sent = True
                    else:
                        fail(job[1], state, str(e)[:120])
                        sent = False
                leads = [l for l in leads if l["id"] != job[1]["id"]]   # its Notion row changed: re-read later
                fetched = min(fetched, time.time() - 540)               # re-read Notion within a minute
                save_state(state)
                if sent:
                    sweep_replies(wa, leads, state, time.time() + gap_seconds())
            save_state(state)
            daily_results(state, leads)
    except KeyboardInterrupt:
        stopped = True
    except Exception as e:
        log(f"CRASHED: {e}")
        traceback.print_exc()
        state["last_error"] = f"{dt.datetime.now(HOME_TZ):%d %b %H:%M} CRASHED: {str(e)[:200]}"
        write_status(state, leads, "Error")
        ping("ACTION: WhatsApp sender stopped", f"It crashed: {str(e)[:300]}. Start it again (start_sender).",
             loud=True)
        raise
    finally:
        save_state(state)
        wa.close()
    if stopped:
        log("Stopped by you.")
        write_status(state, leads, "Stopped by you")
        try:
            (HERE / "sender.pid").unlink()
        except OSError:
            pass
        sys.exit(STOP_CODE)
    if new_version:
        restart()


if __name__ == "__main__":
    main()
