"""Small Notion API client for the Leads and Daily Runs databases."""
import datetime as dt
import time

import requests

from . import config

API = "https://api.notion.com/v1"


def _headers():
    return {
        "Authorization": f"Bearer {config.NOTION_TOKEN}",
        "Notion-Version": "2022-06-28",
        "Content-Type": "application/json",
    }


def _req(method, path, **kw):
    for attempt in range(5):
        r = requests.request(method, f"{API}{path}", headers=_headers(), timeout=30, **kw)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 ** attempt)
            continue
        r.raise_for_status()
        time.sleep(0.35)  # stay under Notion's ~3 requests/second
        return r.json()
    r.raise_for_status()


def query(db_id, filter_=None):
    """Return all pages in a database matching the filter."""
    body, out = {}, []
    if filter_:
        body["filter"] = filter_
    while True:
        data = _req("POST", f"/databases/{db_id}/query", json=body)
        out.extend(data["results"])
        if not data.get("has_more"):
            return out
        body["start_cursor"] = data["next_cursor"]


def page_lines(page_id):
    """The plain text of each block on a page."""
    out = []
    for block in _req("GET", f"/blocks/{page_id}/children?page_size=50")["results"]:
        out.append("".join(t["plain_text"] for t in block.get(block["type"], {}).get("rich_text", [])))
    return out


# ---------- property builders ----------
def text(v):
    return {"rich_text": [{"text": {"content": (v or "")[:1900]}}]}


def title(v):
    return {"title": [{"text": {"content": (v or "")[:200]}}]}


def select(v):
    return {"select": {"name": v}} if v else {"select": None}


def date(d=None):
    return {"date": {"start": (d or dt.date.today()).isoformat()}}


# ---------- property readers ----------
def read(page, name):
    p = page["properties"].get(name)
    if not p:
        return None
    t = p["type"]
    if t in ("title", "rich_text"):
        return "".join(x["plain_text"] for x in p[t])
    if t == "select":
        return p["select"]["name"] if p["select"] else None
    if t == "date":
        return p["date"]["start"] if p["date"] else None
    return p.get(t)


# ---------- phone alerts ----------
def private_channel():
    """The private ntfy channel saved in the "Phone alerts" table (row with Status "Setting"), or ""."""
    rows = query(config.ALERTS_DB, {"property": "Status", "select": {"equals": "Setting"}})
    return (read(rows[0], "Message") or "").strip() if rows else ""


# ---------- leads ----------
def lead_exists(website, email, whatsapp=()):
    """True when this website, email or WhatsApp number is already in Leads. The number check is from 29 Dec 2026:
    the UAE directory lists one business several times, each with its own page address."""
    ors = []
    if website:
        ors.append({"property": "Website", "url": {"equals": website}})
    if email:
        ors.append({"property": "Email", "email": {"equals": email}})
    ors += [{"property": "WhatsApp", "phone_number": {"equals": "+" + n}} for n in whatsapp]
    if not ors:
        return False
    return bool(query(config.LEADS_DB, {"or": ors}))


def create_lead(props):
    return _req("POST", "/pages", json={"parent": {"database_id": config.LEADS_DB}, "properties": props})


def update_page(page_id, props):
    return _req("PATCH", f"/pages/{page_id}", json={"properties": props})


def log_run(name, channel, target, done, result, notes=""):
    props = {
        "Run": title(name),
        "Date": date(),
        "Channel": select(channel),
        "Target": {"number": target},
        "Done": {"number": done},
        "Result": select(result),
        "Notes": text(config.redact(notes)),
    }
    return _req("POST", "/pages", json={"parent": {"database_id": config.RUNS_DB}, "properties": props})


def log_checked(lead, result, reason="", had_email=False, had_whatsapp=False, score=None):
    """One row per business checked, so every night's work can be audited."""
    props = {
        "Business": title(lead["name"]),
        "Website": {"url": lead["website"]},
        "Country": select(lead["country"]),
        "City": text(lead["city"]),
        "Niche": select(lead["niche"]),
        "Result": select(result),
        "Had email": {"checkbox": bool(had_email)},
        "Had WhatsApp": {"checkbox": bool(had_whatsapp)},
        "Reason": text(config.redact(reason)),
        "Date": date(),
    }
    if score is not None:
        props["Fit score"] = {"number": score}
    try:
        _req("POST", "/pages", json={"parent": {"database_id": config.CHECKED_DB}, "properties": props})
    except Exception as e:  # the audit log must never stop the real work
        print(f"[audit] could not log {lead['name']}: {config.redact(e)[:120]}")


def get_page(page_id):
    return _req("GET", f"/pages/{page_id}")
