"""Rank everyone who waits for a first WhatsApp message: 1 = best lead, messaged first (Azeem, 29 Dec 2026).

Runs after every nightly search, so new leads are ranked in with the rest. Uses only what the lead row already says:
no AI, no new lookups. Writes Rank, Points and Why this rank on the lead row. Logs hold counts only (public repo).
"""
import re

from . import config, notion

FIRST = {"LinkedIn": "gave us their number on LinkedIn", "Azeem found": "you found this one"}   # always before the rest

# Leads from our own search. How well the work films, and how close it is to the kitchen brands we made videos for.
NICHES = {"Kitchen & Bath": 15, "Interior Design": 13, "Architecture": 11, "Remodeling": 10, "Real Estate": 8}
SIGNS = [   # (words in Fit notes, points, what to show)
    (r"showroom", 6, "showroom"),
    (r"award", 5, "award-winning"),
    (r"luxury|high[- ]end(?! (?:cinematic|meta|video|visual|social|portfolio video))|premium|bespoke|prestige", 5, "high-end work"),
    (r"portfolio|visual projects|\d+\+? (?:completed )?projects", 3, "good portfolio"),
    (r"\d+\+?[- ]years?|since (?:19|20)\d\d|decades|(?:19|20)\d\d", 3, "many years in business"),
    (r"workshop|factor(?:y|ies)|manufactur|own (?:production|joinery)|in-house (?:joinery|fabrication)", 3, "makes its own products"),
    (r"multiple (?:\w+ )?(?:locations|offices|showrooms)|(?:two|dual)\b.*(?:showrooms|presence)", 2, "more than one location"),
    (r"\bteam\b|\bstaff\b", 1, "has a team"),
]
DIRECTORIES = ("yellowpages-uae.com", "thomsonlocal.com", "truelocal.com.au")     # a listing, not their own website

# Cold-call list: no Fit score, but Fit notes say the person's job, for example "(DM): Name, Brand Manager."
KINDS = {"DM": 40, "SALES": 24, "AGENCY": 8}
JOBS = [
    (r"assistant|asst|deputy", 5, "junior contact"),
    (r"owner|founder|\bceo\b|chief executive|managing director|partner|proprietor|general manager", 20, "owner or top manager"),
    (r"director|\bhead\b", 16, "director or head"),
    (r"(?:marketing|brand).*manager|manager.*marketing|marketing department", 12, "runs the marketing or the brand"),
]
PRODUCTS = [
    (r"cosmetic|beauty|cream|derma|skin|soap|perfume|toothpaste|glow", 15, "beauty product"),
    (r"food|sweet|bakery|bake|pizza|restaurant|ice cream|juice|milk|flour|\boil|tea\b|water|grocery|mart\b", 15, "food or drink"),
    (r"shoe|jeans|textile|fashion|cloth|fabric|garment|\bloom", 15, "clothing or shoes"),
    (r"furniture|foam|paint|tile|granite|builder|developer|garden|interior|home", 12, "home or property"),
    (r"electronic|fan|hotel|mobile|appliance", 10, "easy to film"),
    (r"bank|laborator|pharma|insurance", 6, ""),
]


def held(lead):
    """Not in the ranking: test rows, and people we must not message now."""
    return "HOLD" in lead["notes"] or lead["business"].upper().startswith("TEST")


def points(lead):
    """(points out of 100, reasons)."""
    notes = lead["notes"]
    if lead["source"] == "Referral":
        kind = re.search(r"\((DM|SALES|AGENCY)\)", notes)
        kind = kind.group(1) if kind else "SALES"
        p, why = KINDS[kind], []
        job = notes.split("):", 1)[-1].split("Other:")[0].lower()
        for words, n, label in JOBS:
            if re.search(words, job):
                p, why = p + n, [label]
                break
        if kind == "AGENCY":
            return p, ["marketing agency, not a brand"]
        for words, n, label in PRODUCTS:
            if re.search(words, lead["business"].lower()):
                p, why = p + n, ([label] if label else []) + why
                break
        else:
            p += 9
        if lead["city"] == "Karachi":
            p, why = p + 5, why + ["in Karachi"]
        return p, why or ["sales contact"]
    p = 5 * int(lead["score"] or 5) + NICHES.get(lead["niche"], 8)
    why = [f"fit {int(lead['score'])} of 10"] if lead["score"] else []
    low = notes.lower()
    for words, n, label in SIGNS:
        if re.search(words, low):
            p, why = p + n, why + [label]
    if lead["name"]:
        p, why = p + 10, why + ["we have a name: " + lead["name"]]
    if lead["website"] and not any(d in lead["website"] for d in DIRECTORIES):
        p += 6
    if lead["email"]:
        p += 2
    if "unverified" in low:
        p, why = p - 6, why + ["WhatsApp number not sure"]
    return min(p, 100), why


def company(lead):
    return re.sub(r"\W+", "", re.sub(r"\(.*?\)", "", lead["business"].lower()))


def ranking(leads):
    """[(lead, rank, points, why)], best first. A second person at the same company goes 15 points down."""
    scored = []
    for lead in leads:
        if held(lead):
            continue
        p, why = points(lead)
        if lead["source"] in FIRST:
            p, why = 100, [FIRST[lead["source"]]] + why
        scored.append([lead, p, why])

    def key(x):
        return (x[0]["source"] not in FIRST, -x[1], x[0]["found"] or "9", x[0]["business"], x[0]["id"])
    scored.sort(key=key)
    companies = set()
    for x in scored:
        c = company(x[0])
        if c in companies and x[0]["source"] not in FIRST:
            x[1], x[2] = max(x[1] - 15, 0), x[2] + ["someone else there comes first"]
        companies.add(c)
    scored.sort(key=key)
    return [(lead, n, p, ", ".join(why)) for n, (lead, p, why) in enumerate(scored, 1)]


def read_lead(page):
    r = lambda name: notion.read(page, name)  # noqa: E731
    return {"id": page["id"], "business": r("Business") or "", "name": r("First name") or "", "city": r("City") or "",
            "niche": r("Niche") or "", "score": r("Fit score"), "notes": r("Fit notes") or "", "source": r("Source") or "",
            "website": r("Website") or "", "email": r("Email") or "", "found": (r("Date found") or "")[:10],
            "old": (r("Rank"), r("Points"), r("Why this rank") or "")}


def run():
    waiting = notion.query(config.LEADS_DB, {"and": [
        {"property": "Status", "select": {"equals": "Queued"}},
        {"property": "Channel", "select": {"equals": "WhatsApp"}}]})
    ranked = ranking([x for x in map(read_lead, waiting) if x["source"] != "Excel"])     # door-to-door: no first messages
    changed = 0
    for lead, n, p, why in ranked:
        if lead["old"] != (n, p, why):
            notion.update_page(lead["id"], {"Rank": {"number": n}, "Points": {"number": p}, "Why this rank": notion.text(why)})
            changed += 1
    keep = {lead["id"] for lead, *_ in ranked}
    gone = [p for p in notion.query(config.LEADS_DB, {"property": "Rank", "number": {"is_not_empty": True}}) if p["id"] not in keep]
    for p in gone:                                          # messaged or stopped since the last ranking
        notion.update_page(p["id"], {"Rank": {"number": None}})
    print(f"[rank] {len(ranked)} waiting leads ranked, {changed} updated, {len(gone)} no longer waiting")
    return len(ranked)


if __name__ == "__main__":
    run()
