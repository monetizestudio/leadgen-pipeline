"""Nightly run: keep every region stocked with qualified email leads so 25 a day can go out per region.

For each region (Australia, UAE, UK, US) it tops the email queue up to QUEUE_DAYS x 25 leads, checking
as many businesses as it takes. Regions take turns city by city, so one big city can't eat the night.

Usage:  python -m pipeline.find            (full run)
        python -m pipeline.find --limit 5  (quick test: stop after 5 qualified leads in total)
        python -m pipeline.find --region uae --limit 10   (test one region only)
"""
import argparse
import datetime as dt
import time
import traceback

from . import ai, config, directory, messages, notion, notify, scrape, send


def region_cities(region, day=None):
    """That region's search cities, rotated so each night starts at a different one."""
    flat = [(country, city, ll) for country in config.SEARCH_COUNTRIES[region]
            for city, ll in config.CITIES[country].items()]
    start = (day or dt.date.today()).toordinal() % len(flat)
    return flat[start:] + flat[:start]


def search_terms(country, city, day=None):
    """Tonight's web search terms for one city, rotated so each night and each city try different ones."""
    terms = config.WEB_SEARCH.get(country, [])
    if not terms:
        return []
    day = day or dt.date.today()
    start = (day.toordinal() * config.WEB_SEARCH_PER_CITY + sum(map(ord, city))) % len(terms)
    return [terms[(start + i) % len(terms)] for i in range(min(config.WEB_SEARCH_PER_CITY, len(terms)))]


def web_search(country, city):
    """Businesses from a free Google search (via Gemini), in the same shape as map results."""
    out, have = [], set()
    for what, niche in search_terms(country, city):
        for name, site in ai.search_businesses(what, city, country, config.WEB_SEARCH_RESULTS):
            if site not in have:
                have.add(site)
                out.append({"name": name, "website": site, "niche": niche, "osm_email": "", "osm_whatsapp": []})
    return out


def tonight_cities():
    """Every search city once (used by the tests and for a quick overview)."""
    return [c for r in config.SEARCH_COUNTRIES for c in region_cities(r)]


def queued_ready(region, channel=None):
    """Leads waiting to be counted toward a region's daily 25 (email or WhatsApp, or just one channel)."""
    f = [{"or": [{"property": "Country", "select": {"equals": c}} for c in config.REGIONS[region]]},
         {"property": "Status", "select": {"equals": "Queued"}},
         {"property": "Outreach day", "date": {"is_empty": True}}]
    if channel:
        f.append({"property": "Channel", "select": {"equals": channel}})
    return len(notion.query(config.LEADS_DB, {"and": f}))


def region_need(region, per_day, ready_wa, ready_email, email_room_per_day):
    """(leads to find tonight, room for new email leads or None = no limit).

    Without a warm-up every queued lead counts. During the warm-up (1 Dec 2026 fix) a region can only send
    ~3 first emails a day, so queued email leads count only up to QUEUE_DAYS x that, and new email leads only
    fill the room left. Before this, 50 queued email leads that could not be sent made the finder think UK and
    Australia were fully stocked, it stopped looking, and their daily contacts fell from ~30 to 3-12.
    Regions where mobiles don't count as WhatsApp (US/Canada) can only be stocked with email leads."""
    target = per_day * config.QUEUE_DAYS
    if email_room_per_day is None:
        return max(0, target - ready_wa - ready_email), None
    email_target = email_room_per_day * config.QUEUE_DAYS
    email_room = max(0, email_target - ready_email)
    if not any(c in config.MOBILE_AS_WHATSAPP for c in config.REGIONS[region]):
        return email_room, email_room
    return max(0, target - ready_wa - min(ready_email, email_target)), email_room


def checked_before():
    """Websites of every business already checked on an earlier night (except AI errors, which retry)."""
    try:
        rows = notion.query(config.CHECKED_DB)
    except Exception as e:  # never let this stop the night: worst case we re-check some businesses
        print(f"[find] could not read Checked Businesses: {config.redact(e)[:120]}")
        return set()
    out = set()
    for p in rows:
        props = p.get("properties", {})
        res = ((props.get("Result") or {}).get("select") or {}).get("name")
        url = (props.get("Website") or {}).get("url")
        if url and res != "AI error":
            out.add(url)
    return out


def mobile_first(businesses, country):
    """Directory listings that already show a mobile (= WhatsApp) go to the front of the queue (stable)."""
    if country not in config.MOBILE_AS_WHATSAPP:
        return businesses
    return sorted(businesses, key=lambda b: 0 if scrape.whatsapp_numbers(b.get("osm_whatsapp", []), country) else 1)


def build_props(lead, res, contacts):
    channel = "WhatsApp" if contacts["whatsapp"] else "Email"
    email = contacts["emails"][0] if contacts["emails"] else ""
    f = messages.fields(lead["name"], res.get("first_name"), lead["niche"], lead["city"], res["observation"])
    subject, body = messages.first_email(f, lead["niche"])
    msg = messages.whatsapp(f) if channel == "WhatsApp" else body
    props = {
        "Business": notion.title(lead["name"]),
        "Website": {"url": lead["website"]},
        "Country": notion.select(lead["country"]),
        "City": notion.text(lead["city"]),
        "Niche": notion.select(lead["niche"]),
        "Fit score": {"number": int(res.get("fit_score", 0) or 0)},
        "Fit notes": notion.text(("WhatsApp unverified (sender checks it first). " if channel == "WhatsApp" and
                                  lead["country"] in config.UNVERIFIED_WHATSAPP else "") + res.get("fit_notes", "")),
        "First name": notion.text(res.get("first_name", "")),
        "Channel": notion.select(channel),
        "Message": notion.text(msg),
        "Subject": notion.text(subject),
        "Touches": {"number": 0},
        "Date found": notion.date(),
        "Status": notion.select("Queued"),
    }
    if email:
        props["Email"] = {"email": email}
    if contacts["whatsapp"]:
        props["WhatsApp"] = {"phone_number": "+" + contacts["whatsapp"][0]}
    return props, channel


class Region:
    """Search state for one region during the night."""

    def __init__(self, name, need, email_room=None):
        self.name, self.need = name, need
        self.email_room = email_room   # None = every email lead counts; else only this many (warm-up)
        self.cities = region_cities(name)
        self.passes = [config.SEARCH_RADIUS_M, config.WIDE_RADIUS_M]
        self.queue = []          # (country, city, business) still to check
        self.c = {"cities": 0, "found": 0, "checked": 0, "no_contact": 0, "duplicate": 0, "thin": 0,
                  "had_contact": 0, "rejected": 0, "email": 0, "whatsapp": 0}
        self.rejects = {}
        self.errors = []

    @property
    def short(self):
        email = self.c["email"] if self.email_room is None else min(self.c["email"], self.email_room)
        return max(0, self.need - email - self.c["whatsapp"])

    def refill(self, seen, out_of_time=lambda: False):
        """Load the next city's businesses. False when every city (both radii) is used up."""
        while not self.queue:
            if out_of_time():
                return True              # the main loop sees the time limit and stops
            if not self.cities:
                self.passes.pop(0)
                if not self.passes:
                    return False
                self.cities = region_cities(self.name)
            country, city, (lat, lon) = self.cities.pop(0)
            first_pass = self.passes[0] == config.SEARCH_RADIUS_M
            found = []
            if first_pass and "directory" in config.SOURCES:   # dedicated directory first (UAE: Yellow Pages)
                found = directory.businesses(country, city)
            elif "directory" in config.SOURCES:          # wide pass: the directory's next pages
                found = directory.businesses(country, city, pass_no=1)
            if found:
                self.c["directory"] = self.c.get("directory", 0) + len(found)
            if "map" in config.SOURCES:
                try:
                    found += scrape.overpass_businesses(lat, lon, self.passes[0], country)
                except Exception as e:  # one city failing shouldn't stop the night
                    self.errors.append(f"{city}: {config.redact(e)[:120]}")
                    print(f"map search failed: {self.errors[-1]}")
            web = web_search(country, city) if first_pass and "web" in config.SOURCES else []
            self.c["web"] = self.c.get("web", 0) + len(web)
            have = set()
            found = [b for b in found + web if not (b["website"] in have or have.add(b["website"]))]
            if not found:
                continue
            fresh = mobile_first([b for b in found if b["website"] not in seen], country)
            print(f"{self.name}/{city} ({self.passes[0] // 1000} km): {len(found)} with websites "
                  f"({len(web)} from web search), {len(fresh)} new")
            self.c["cities"] += 1
            self.c["found"] += len(fresh)
            self.queue = [(country, city, b) for b in fresh]
        return True

    def summary(self):
        c = self.c
        rej = ", ".join(f"{k} {v}" for k, v in sorted(self.rejects.items(), key=lambda x: -x[1])) or "none"
        s = (f"{self.name.upper()}: {c['email'] + c['whatsapp']}/{self.need} leads ({c['whatsapp']} WhatsApp, {c['email']} email). "
             f"{c['cities']} cities > {c['found']} businesses > {c['checked']} checked > "
             f"{c['had_contact']} had contact ({c.get('directory', 0)} from the directory, {c.get('web', 0)} from web search). Rejected: {rej}; no contact {c['no_contact']}, "
             f"thin {c['thin']}, already in Leads {c['duplicate']}, email-only (no WhatsApp) {c.get('no_whatsapp', 0)}"
             + (f", email-only skipped (warm-up queue full) {c.get('email_full', 0)}" if self.email_room is not None else "")
             + ".")
        if self.errors:
            s += f" Cities failed: {len(self.errors)} (e.g. {self.errors[0]})"
        return s


def check_one(reg, country, city, biz, seen):
    """Check one business; adds it to Leads if it qualifies."""
    c = reg.c
    if biz["website"] in seen:
        return
    seen.add(biz["website"])
    lead = {**biz, "city": city, "country": country}
    if biz.get("profile_text"):
        # directory listing with no website of its own (UAE Yellow Pages, 4 Dec 2026): the listing page is
        # the "site" (name, established year, description, location from the listing card). Its mobile is the
        # WhatsApp number; nothing else on the directory belongs to the business.
        site = {"emails": [], "whatsapp": [], "text": biz["profile_text"]}
    else:
        site = scrape.fetch_site(lead["website"], country)
    if biz["osm_email"]:
        site["emails"] = scrape.clean_emails([biz["osm_email"]] + site["emails"], lead["website"])
    if country in config.MOBILE_AS_WHATSAPP:  # UAE: the map listing's mobile number is almost always WhatsApp
        extra = [n for n in biz.get("osm_whatsapp", []) if n not in site["whatsapp"]]
        site["whatsapp"] = site["whatsapp"] + extra
    # only real mobiles in E.164 for this country; landlines / toll-free / wrong-country numbers -> email
    site["whatsapp"] = scrape.whatsapp_numbers(site["whatsapp"], country)
    email = site["emails"][0] if site["emails"] else ""
    if notion.lead_exists(lead["website"], email):
        c["duplicate"] += 1      # already in Leads: never contact twice
        return
    c["checked"] += 1
    has_e, has_w = bool(site["emails"]), bool(site["whatsapp"])
    if not (has_e or has_w):
        c["no_contact"] += 1
        notion.log_checked(lead, "No contact", "No email or WhatsApp on website or map listing")
        return
    if config.WHATSAPP_ONLY and not has_w:
        # 4 Dec 2026: WhatsApp only. An email-only business is logged (so it is never checked again) and
        # skipped before the AI check, which saves the free Gemini quota for businesses we can message.
        c["no_whatsapp"] = c.get("no_whatsapp", 0) + 1
        notion.log_checked(lead, "No contact", "Email only, no WhatsApp mobile (WhatsApp-only outreach since "
                                               "4 Dec 2026)", has_e, False)
        return
    c["had_contact"] += 1
    if not has_w and reg.email_room is not None and c["email"] >= reg.email_room:
        c["email_full"] = c.get("email_full", 0) + 1   # warm-up: email queue full, keep for a later night
        return
    if len(site["text"]) < config.THIN_CHARS.get(country, 200):
        c["thin"] += 1
        notion.log_checked(lead, "Thin website", "Website had too little text to judge", has_e, has_w)
        return
    res = ai.qualify(lead, site["text"])
    label, reason = ai.verdict(res)
    score = int(res.get("fit_score", 0) or 0) if res else None
    notion.log_checked(lead, label, reason, has_e, has_w, score)
    if label != "Qualified":
        c["rejected"] += 1
        reg.rejects[label] = reg.rejects.get(label, 0) + 1
        return
    props, channel = build_props(lead, res, site)
    notion.create_lead(props)
    c["email" if channel == "Email" else "whatsapp"] += 1
    print(f"[{reg.name} {c['email'] + c['whatsapp']}/{reg.need}] {lead['name']} ({city}) via {channel}")


def found_since(region, night):
    """WhatsApp leads this region got from tonight's search so far (Date found on or after the night's date)."""
    if not night:
        return 0
    return len(notion.query(config.LEADS_DB, {"and": [
        {"or": [{"property": "Country", "select": {"equals": c}} for c in config.REGIONS[region]]},
        {"property": "Channel", "select": {"equals": "WhatsApp"}},
        {"property": "Date found", "date": {"on_or_after": night}}]}))


CONTINUE_FILE = "find_continue.txt"


def run(limit=None, only=None, round_no=0, night=None):
    started = time.time()
    directory.ROUND = round_no      # continuation rounds read the next directory pages
    night = night or dt.date.today().isoformat()     # the date this night's search started
    time_limit = config.WA_FIND_TIME_LIMIT_MIN if config.WHATSAPP_ONLY else config.FIND_TIME_LIMIT_MIN
    max_checks = config.WA_MAX_CANDIDATES if config.WHATSAPP_ONLY else config.MAX_CANDIDATES
    regions = []
    uae_gap = 0
    if not config.WHATSAPP_ONLY:
        try:  # today's UAE gap is the best guess for tomorrow's: stock the other regions to cover it
            uae_gap = send.uae_shortfall()
        except Exception as e:
            print(f"UAE shortfall check failed: {config.redact(e)[:120]}")
    for name, per_day in config.REGION_DAILY_NEW.items():
        ready_wa, ready_email = queued_ready(name, "WhatsApp"), queued_ready(name, "Email")
        if config.WHATSAPP_ONLY:
            # Azeem (4 Dec ~4 PM): 10 new WhatsApp leads per region on Mon/Wed/Fri. This runs the night before
            # and only tops the unsent queue up to WA_QUEUE_PER_REGION per region (30 since 21 Dec), so nothing piles up.
            # Continuation rounds see tonight's finds in the queue count, so they look only for the rest.
            need, email_room = max(0, config.WA_QUEUE_PER_REGION - ready_wa), 0
        else:
            per_day += send.overflow_share(name, uae_gap)
            room = config.first_email_room(config.region_today(name))
            need, email_room = region_need(name, per_day, ready_wa, ready_email, room)
        regions.append(Region(name, need if not only or name == only else 0, email_room))
        print(f"{name}: {ready_wa} WhatsApp + {ready_email} email leads ready, need {need} more"
              + (f" (warm-up: at most {email_room} of them email)" if email_room is not None else ""))
    if limit:  # test run: spread a small total across regions
        active_n = len([r for r in regions if r.need]) or 1
        for r in regions:
            r.need = min(r.need, max(1, limit // active_n)) if r.need else 0
    total_need = sum(r.need for r in regions)
    # 4 Dec 2026: businesses checked on an earlier night are skipped (they were re-checked and re-rejected
    # every night before: UAE re-read the same ~85 rejects nightly and found 1-2 leads). "AI error" rows retry.
    seen = checked_before()
    print(f"{len(seen)} businesses already checked on earlier nights are skipped")
    checked = 0

    def out_of_time():
        return (time.time() - started) / 60 > time_limit or checked >= max_checks

    active = [r for r in regions if r.need > 0]
    while active and not out_of_time():
        active.sort(key=lambda r: -r.short)        # region furthest from its target goes first
        reg = active[0]
        if not reg.refill(seen, out_of_time):
            active.remove(reg)                     # this region has nothing left to search
            continue
        for _ in range(config.CITY_CHUNK):
            if not reg.queue or reg.short == 0 or out_of_time():
                break
            country, city, biz = reg.queue.pop(0)
            before = reg.c["checked"]
            try:
                check_one(reg, country, city, biz, seen)
            except Exception as e:
                if "Gemini failed" in str(e):
                    raise                          # AI is down: stop and alert
                reg.errors.append(f"{biz['name']}: {config.redact(e)[:100]}")
                print(f"[find] skipped {biz['name']}: {config.redact(e)[:150]}")
            checked += reg.c["checked"] - before
        if reg.short == 0:
            active.remove(reg)

    mins = int((time.time() - started) / 60)
    found = sum(r.c["email"] + r.c["whatsapp"] for r in regions)
    wa = sum(r.c["whatsapp"] for r in regions)
    short = [r for r in regions if r.short]
    result = "Done" if not short else ("Partial" if found else "Failed")
    notes = f"{found}/{total_need} leads queued ({wa} WhatsApp) in {mins} min, {checked} businesses checked. " + \
        " | ".join(r.summary() for r in regions)
    if out_of_time() and short:
        notes += " Stopped at the time/check limit."
        if config.WHATSAPP_ONLY and not limit and round_no + 1 < config.FIND_MAX_ROUNDS:
            # keep going: find.yml starts round N+1 right away (same night, next directory pages)
            with open(CONTINUE_FILE, "w") as f:
                f.write(f"{round_no + 1} {night}")
            notes += f" Continuing with round {round_no + 2} of {config.FIND_MAX_ROUNDS}."
    if round_no:
        notes = f"Round {round_no + 1}. " + notes
    notion.log_run(f"Directories find {dt.date.today()}", "Directories find", total_need, found, result, notes)
    per = ", ".join(f"{r.name.upper()} {r.c['email'] + r.c['whatsapp']}/{r.need}" for r in regions)
    if config.WHATSAPP_ONLY:
        per = ", ".join(f"{r.name.upper()} {r.c['whatsapp']}" for r in regions)
        waiting = sum(queued_ready(r.name, "WhatsApp") for r in regions)
        notify.fyi(f"📱 {wa} new WhatsApp leads found" + (f" (round {round_no + 1})" if round_no else ""),
                   f"Tonight: {per}. {waiting} WhatsApp leads now waiting for "
                   f"the bulk sender. {checked} businesses checked in {mins} min.", tags="mag")
    else:
        notify.fyi("Directories: leads found", f"{found}/{total_need} leads queued, {wa} of them WhatsApp ({per}). "
                   f"{checked} businesses checked in {mins} min.", tags="mag")
    if total_need and checked == 0:
        raise RuntimeError("No businesses could be checked. " + notes)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="test: stop after about this many leads in total")
    ap.add_argument("--region", default="", help="test: search only this region (australia, uae, uk, na)")
    ap.add_argument("--round", type=int, default=0, help="continuation round of tonight's search (0 = first run)")
    ap.add_argument("--night", default="", help="date the night's search started (set by continuation rounds)")
    args = ap.parse_args()
    try:
        run(args.limit or None, args.region or None, args.round, args.night or None)
    except Exception as e:
        traceback.print_exc()
        if "No businesses could be checked" not in str(e):  # that case is already logged above
            try:
                notion.log_run(f"Directories find {dt.date.today()}", "Directories find", 0, 0,
                               "Failed", f"Error: {config.redact(e)[:500]}")
            finally:
                notify.fyi("⚠️ Lead search crashed (Claude will check)", "Nothing for you to do. " + config.redact(e)[:250], tags="warning")
        raise


if __name__ == "__main__":
    main()
