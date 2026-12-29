"""Nightly run: keep every region (Australia, UAE, UK, US) stocked with qualified leads.

WhatsApp comes first: each region's WhatsApp queue is topped up to config.wa_queue_per_region, checking as many
businesses as it takes. A business with only an email is put aside. When WhatsApp is done, the email part tops up
each region's email queue (config.email_queue_per_region) with the ones put aside, tonight's and earlier nights', and
every one of them gets a thorough WhatsApp search first (scrape.deep_whatsapp).
Regions take turns city by city, so one big city can't eat the night.

Usage:  python -m pipeline.find            (full run)
        python -m pipeline.find --limit 5  (quick test: stop after 5 qualified leads in total)
        python -m pipeline.find --region uae --limit 10   (test one region only)
"""
import argparse
import datetime as dt
import time
import traceback

from . import ai, config, directory, messages, notion, scrape, send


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
    """Leads of this region still waiting for their first message (on one channel)."""
    f = [{"or": [{"property": "Country", "select": {"equals": c}} for c in config.REGIONS[region]]},
         {"property": "Status", "select": {"equals": "Queued"}}]
    # An Outreach day on a queued WhatsApp lead is an old plan that never went out: that person still waits.
    if channel != "WhatsApp":
        f.append({"property": "Outreach day", "date": {"is_empty": True}})
    if channel:
        f.append({"property": "Channel", "select": {"equals": channel}})
    rows = notion.query(config.LEADS_DB, {"and": f})
    # top brands waiting for the hand search can't be emailed yet, so they are no stock
    return sum(not send.held(p) for p in rows) if channel == "Email" else len(rows)


OLD_MIN_SCORE, OLD_MIN_UNTIL = 6, "2026-12-28"      # the bar before Azeem lowered it to 4
EMAIL_ONLY = "Email only"      # start of the audit reason for a business that had an email but no WhatsApp
WA_LATER = "WhatsApp found while its search is paused"   # start of the audit reason; looked at again after the pause


def checked_before(wa_paused=False):
    """(websites checked on an earlier night, businesses that only had an email).

    AI errors are left out, so they are tried again. Brands dropped for a score of 4 or 5 (the bar was 6 until
    28 December) join the second list, at its end, if they had an email. The second list is the stock for the email part of the night:
    from 4 to 28 December every business without a WhatsApp number was only logged and skipped."""
    try:
        rows = notion.query(config.CHECKED_DB)
    except Exception as e:  # never let this stop the night: worst case we re-check some businesses
        print(f"[find] could not read Checked Businesses: {config.redact(e)[:120]}")
        return set(), []
    seen, email_only, low = set(), {}, {}
    for p in rows:
        url, res = notion.read(p, "Website"), notion.read(p, "Result")
        if not url or res == "AI error":
            continue
        reason = notion.read(p, "Reason") or ""
        if reason.startswith(WA_LATER) and not wa_paused:
            continue            # the pause is over: found again by the normal WhatsApp search
        biz = {"name": notion.read(p, "Business"), "website": url, "niche": notion.read(p, "Niche"), "osm_email": "",
               "osm_whatsapp": [], "country": notion.read(p, "Country"), "city": notion.read(p, "City")}
        if reason.startswith(EMAIL_ONLY):
            email_only.setdefault(url, biz)
        elif (res == "Low score" and config.MIN_FIT_SCORE <= (notion.read(p, "Fit score") or 0) < OLD_MIN_SCORE
              and notion.read(p, "Had email") and (notion.read(p, "Date") or "")[:10] <= OLD_MIN_UNTIL):
            low.setdefault(url, biz)
        else:
            seen.add(url)
    stock = {**low, **email_only}
    again = [b for url, b in email_only.items() if url not in seen] + \
        [b for url, b in low.items() if url not in seen and url not in email_only]
    print(f"{len(low)} businesses dropped earlier for a score of 4 or 5 are looked at again")
    return seen | set(stock), again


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

    def __init__(self, name, need, email_need=0):
        self.name, self.need = name, need     # WhatsApp leads to find
        self.wa_paused = False                # True: no new WhatsApp leads tonight, also not from the email part
        self.email_need = email_need          # email leads to find, once WhatsApp is done
        self.aside = []                       # (country, city, business) with an email but no WhatsApp number
        self.cities = region_cities(name)
        self.passes = [config.SEARCH_RADIUS_M, config.WIDE_RADIUS_M]
        self.queue = []          # (country, city, business) still to check
        self.c = {"cities": 0, "found": 0, "checked": 0, "no_contact": 0, "duplicate": 0, "thin": 0,
                  "had_contact": 0, "rejected": 0, "email": 0, "whatsapp": 0}
        self.rejects = {}
        self.errors = []
        self.listed = 0          # businesses the map/directory returned, already checked ones included

    @property
    def short(self):
        return max(0, self.need - self.c["whatsapp"])

    @property
    def email_short(self):
        return max(0, self.email_need - self.c["email"])

    def refill(self, seen, out_of_time=lambda: False):
        """Load the next city's businesses. False when every city (both radii) is used up."""
        while not self.queue:
            if not self.passes:
                return False             # the WhatsApp part already went through every city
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
            self.listed += len(found)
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
        s = (f"{self.name.upper()}: {c['whatsapp']}/{self.need} WhatsApp leads, {c['email']}/{self.email_need} email leads. "
             f"{c['cities']} cities > {c['found']} businesses > {c['checked']} checked > "
             f"{c['had_contact']} had contact ({c.get('directory', 0)} from the directory, {c.get('web', 0)} from web search). Rejected: {rej}; no contact {c['no_contact']}, "
             f"thin {c['thin']}, already in Leads {c['duplicate']}, email-only {c.get('no_whatsapp', 0)}, "
             f"WhatsApp found by the thorough search {c.get('deep', 0)}, top brands for the hand search {c.get('hand', 0)}, "
             f"with WhatsApp, left for after the pause {c.get('wa_later', 0)}.")
        if self.errors:
            s += f" Cities failed: {len(self.errors)} (e.g. {self.errors[0]})"
        return s


def check_one(reg, country, city, biz, seen, email_part=False):
    """Check one business; adds it to Leads if it qualifies. email_part: the WhatsApp queues are done, so a
    business without a WhatsApp number is searched thoroughly and becomes an email lead."""
    c = reg.c
    if biz["website"] in seen and not email_part:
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
    if reg.wa_paused and site["whatsapp"] and not email:
        # 29 Dec 2026: the email search in the UAE directory saved 146 WhatsApp leads during the pause.
        # Skipped before the AI check. Directory listings are not logged: they are cheap to read again.
        c["wa_later"] = c.get("wa_later", 0) + 1
        if not biz.get("profile_text"):
            notion.log_checked(lead, "No contact", f"{WA_LATER}, no email", False, True)
        return
    if notion.lead_exists(lead["website"], email, site["whatsapp"][:1]):
        c["duplicate"] += 1      # already in Leads: never contact twice
        return
    c["checked"] += 1
    has_e, has_w = bool(site["emails"]), bool(site["whatsapp"])
    if not (has_e or has_w):
        c["no_contact"] += 1
        notion.log_checked(lead, "No contact", "No email or WhatsApp on website or map listing")
        return
    if email_part and has_e and (not has_w or country in config.UNVERIFIED_WHATSAPP):
        # a US number is a guess, so in the email part it counts only if the site itself says it is WhatsApp
        site["whatsapp"] = scrape.deep_whatsapp(lead["website"], country)
        has_w = bool(site["whatsapp"])
        c["deep"] = c.get("deep", 0) + has_w
    if not has_w and not email_part:
        # put aside before the AI check: the free Gemini quota goes to businesses we can message on WhatsApp
        c["no_whatsapp"] = c.get("no_whatsapp", 0) + 1
        notion.log_checked(lead, "No contact", f"{EMAIL_ONLY}, no WhatsApp number yet. Waits for the email part",
                           has_e, False)
        reg.aside.append((country, city, biz))
        return
    c["had_contact"] += 1
    if len(site["text"]) < config.THIN_CHARS.get(country, 200):
        c["thin"] += 1
        notion.log_checked(lead, "Thin website", "Website had too little text to judge", has_e, has_w)
        return
    res = ai.qualify(lead, site["text"])
    label, reason = ai.verdict(res)
    score = int(res.get("fit_score", 0) or 0) if res else None
    if label == "Qualified" and score < config.MIN_WHATSAPP_SCORE:     # 4 or 5: email only
        site["whatsapp"] = []
        if not has_e or not config.EMAIL_ON:
            label, reason = "Low score", f"Score {score} is email only, and there is no email address. {reason}"
    if label == "Qualified" and site["whatsapp"] and reg.wa_paused:    # good enough for WhatsApp, so no email
        c["wa_later"] = c.get("wa_later", 0) + 1
        notion.log_checked(lead, "No contact", f"{WA_LATER}. {reason}", has_e, True, score)
        return
    notion.log_checked(lead, label, reason, has_e, has_w, score)
    if label != "Qualified":
        c["rejected"] += 1
        reg.rejects[label] = reg.rejects.get(label, 0) + 1
        return
    props, channel = build_props(lead, res, site)
    notion.create_lead(props)
    if channel == "Email" and score >= config.HAND_SEARCH_SCORE:
        c["hand"] = c.get("hand", 0) + 1       # waits for the hand search, so it is no email stock yet
        return
    c["email" if channel == "Email" else "whatsapp"] += 1
    print(f"[{reg.name}] lead via {channel}: {c['whatsapp']}/{reg.need} WhatsApp, {c['email']}/{reg.email_need} email")


RAN_DRY = "No new businesses left to check"      # the 9 PM report looks for this in the run's notes
CONTINUE_FILE = "find_continue.txt"


def run(limit=None, only=None, round_no=0, night=None):
    started = time.time()
    directory.ROUND = round_no      # continuation rounds read the next directory pages
    night = night or dt.date.today().isoformat()     # the date this night's search started
    regions, today = [], dt.date.today()
    ready = {name: (queued_ready(name, "WhatsApp"), queued_ready(name, "Email")) for name in config.REGIONS}
    waiting_wa = sum(wa for wa, _ in ready.values())
    wa_paused = waiting_wa > config.WA_PAUSE_SEARCH_ABOVE
    if wa_paused:
        print(f"{waiting_wa} WhatsApp leads are still waiting, so tonight adds none")
    for name in config.REGIONS:
        ready_wa, ready_email = ready[name]
        on = not only or name == only
        need = max(0, config.wa_queue_per_region(today) - ready_wa) if on and not wa_paused else 0
        email_need = max(0, config.email_queue_per_region(today) - ready_email) if on and config.EMAIL_ON else 0
        regions.append(Region(name, need, email_need))
        regions[-1].wa_paused = wa_paused
        print(f"{name}: {ready_wa} WhatsApp + {ready_email} email leads ready, need {need} WhatsApp + {email_need} email")
    if limit:  # test run: spread a small total across regions
        active_n = len([r for r in regions if r.need or r.email_need]) or 1
        for r in regions:
            r.need, r.email_need = (min(n, max(1, limit // active_n)) if n else 0 for n in (r.need, r.email_need))
    total_need = sum(r.need for r in regions)
    # 4 Dec 2026: businesses checked on an earlier night are skipped (they were re-checked and re-rejected
    # every night before: UAE re-read the same ~85 rejects nightly and found 1-2 leads). "AI error" rows retry.
    seen, email_only = checked_before(wa_paused)
    print(f"{len(seen)} businesses already checked on earlier nights are skipped, {len(email_only)} of them had only an email")
    checked = 0

    def check(reg, item, email_part):
        nonlocal checked
        country, city, biz = item
        before = reg.c["checked"]
        try:
            check_one(reg, country, city, biz, seen, email_part)
        except Exception as e:
            if "Gemini failed" in str(e):
                raise                          # AI is down: stop and alert
            reg.errors.append(f"{biz['name']}: {config.redact(e)[:100]}")
            print(f"[find] skipped one business: {type(e).__name__}")
        checked += reg.c["checked"] - before

    def search(short, email_part, out_of_time):
        """Search city by city until no region is short any more, or every city or the time is used up."""
        active = [r for r in regions if short(r)]
        while active and not out_of_time():
            active.sort(key=lambda r: -short(r))       # region furthest from its target goes first
            reg = active[0]
            if not reg.refill(seen, out_of_time):
                active.remove(reg)                     # this region has nothing left to search
                continue
            for _ in range(config.CITY_CHUNK):
                if not reg.queue or not short(reg) or out_of_time():
                    break
                check(reg, reg.queue.pop(0), email_part)
            if not short(reg):
                active.remove(reg)

    def out_of_time():
        return (time.time() - started) / 60 > config.WA_FIND_TIME_LIMIT_MIN or checked >= config.WA_MAX_CANDIDATES

    def whatsapp_time_up():
        # leave the email part its time, also on nights when the WhatsApp queues can't be filled
        reserve = config.EMAIL_FIND_LIMIT_MIN if any(r.email_need for r in regions) else 0
        return out_of_time() or (time.time() - started) / 60 > config.WA_FIND_TIME_LIMIT_MIN - reserve

    search(lambda r: r.short, False, whatsapp_time_up)
    wa_unfinished = whatsapp_time_up()
    if not out_of_time():
        email_started = time.time()

        def email_time_up():
            return out_of_time() or (time.time() - email_started) / 60 > config.EMAIL_FIND_LIMIT_MIN
        try:
            for reg in sorted(regions, key=lambda r: -r.email_short):
                waiting = reg.aside + [(b.pop("country"), b.pop("city") or "", b) for b in email_only
                                       if b.get("country") in config.REGIONS[reg.name]]
                while waiting and reg.email_short and not email_time_up():
                    check(reg, waiting.pop(0), True)
            search(lambda r: r.email_short, True, email_time_up)
        except RuntimeError as e:                      # AI is down: the WhatsApp leads of tonight still count
            print(f"[find] email part stopped: {config.redact(e)[:120]}")

    mins = int((time.time() - started) / 60)
    found = sum(r.c["whatsapp"] for r in regions)
    emails = sum(r.c["email"] for r in regions)
    short = [r for r in regions if r.short]
    # 25 Dec 2026: "nothing new" is not a crash. The sources answered, but every business was checked before.
    ran_dry = bool(total_need) and checked == 0 and any(r.listed for r in regions)
    result = "Done" if not short else ("Partial" if found or ran_dry else "Failed")
    notes = f"{found}/{total_need} WhatsApp leads and {emails} email leads queued in {mins} min, {checked} businesses checked. " + \
        " | ".join(r.summary() for r in regions)
    if wa_paused:
        notes = f"No WhatsApp search tonight: {waiting_wa} WhatsApp leads are still waiting. " + notes
    if ran_dry:
        notes = f"{RAN_DRY}: add cities to config.CITIES. " + notes
    if (out_of_time() or wa_unfinished) and short:
        notes += " Stopped at the time/check limit."
        if not limit and round_no + 1 < config.FIND_MAX_ROUNDS:
            # keep going: find.yml starts round N+1 right away (same night, next directory pages)
            with open(CONTINUE_FILE, "w") as f:
                f.write(f"{round_no + 1} {night}")
            notes += f" Continuing with round {round_no + 2} of {config.FIND_MAX_ROUNDS}."
    if round_no:
        notes = f"Round {round_no + 1}. " + notes
    notion.log_run(f"Directories find {dt.date.today()}", "Directories find", total_need, found, result, notes)
    if total_need and checked == 0 and not ran_dry:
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
            notion.log_run(f"Directories find {dt.date.today()}", "Directories find", 0, 0,
                           "Failed", f"Error: {config.redact(e)[:500]}")
        raise


if __name__ == "__main__":
    main()
