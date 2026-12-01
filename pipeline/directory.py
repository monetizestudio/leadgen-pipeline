"""Free business directories read before the map: Yellow Pages UAE, Thomson Local (UK), True Local (Australia).

UK + Australia added 30 Nov 2026 (Azeem wants WhatsApp outreach wherever it fits). A probe from GitHub Actions
found these two readable for free with mobiles on the listing (UK 07..., AU 04...): Thomson Local and True
Local. Yell, Checkatrade, 192.com, Cylex, Houzz, Brownbook, localsearch all block automated visitors
(Cloudflare / 403), so they are not used. The page read rotates nightly (1-5) so each night finds new names.

Yellow Pages UAE (yellowpages-uae.com): a dedicated UAE business directory, free to read.

Why (29 Nov 2026): OpenStreetMap only has ~95 UAE businesses in our niches and all were already checked, so
UAE found almost no leads. Yellow Pages UAE lists thousands of UAE companies by category and emirate, each with
its own website (the "Website" button's data-url) and usually a mobile number (05x, used for WhatsApp).
robots.txt allows these category pages for normal visitors. One page per category per city per night.
"""
import re
import time

import requests
from bs4 import BeautifulSoup

from . import config

BASE = "https://www.yellowpages-uae.com"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0 Safari/537.36"}
PROFILE_RE = re.compile(r"^/[a-z0-9-]+-\d{4,}$")
SKIP_HOSTS = ("yellowpages-uae", "facebook.", "instagram.", "linkedin.", "youtube.", "wa.me", "whatsapp",
              "google.", "twitter.", "x.com", "tiktok.", "pinterest.")


def city_slug(city):
    """Directory slug for one of our search cities ('Dubai Marina' searches Dubai)."""
    city = {"Dubai Marina": "Dubai"}.get(city, city)
    return city.lower().replace(" ", "-")


def clean_name(raw):
    """'Risala Furniture and Interiors LLC Established: 2011 | More Info' -> 'Risala Furniture and Interiors LLC'."""
    return re.split(r"\s*(?:Established:|\|\s*More Info|More Info)", raw or "", maxsplit=1)[0].strip(" |")


def parse_listings(html, niche):
    """Category page HTML -> businesses: name, own website, niche, mobile numbers from the listing."""
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for btn in soup.select("[data-url]"):
        site = (btn.get("data-url") or "").strip()
        if not site.startswith("http") or any(h in site.lower() for h in SKIP_HOSTS):
            continue
        box, name = btn, ""
        for _ in range(8):                      # climb to the listing card that holds the company name
            box = box.parent
            if box is None:
                break
            a = next((a for a in box.find_all("a", href=True)
                      if PROFILE_RE.match(a["href"]) and a.get_text(strip=True)), None)
            if a:
                name = clean_name(a.get_text(" ", strip=True))
                break
        if not name or box is None:
            continue
        from .scrape import normalize_site
        site = normalize_site(site)
        if site in seen:
            continue
        seen.add(site)
        text = box.get_text(" ", strip=True)
        out.append({"name": name, "website": site, "niche": niche, "osm_email": "",
                    "osm_whatsapp": re.findall(r"\b0?5[024568][\s-]?\d{3}[\s-]?\d{4}\b", text)})
    return out


AU_STATE = {"Sydney": "nsw", "Melbourne": "vic", "Brisbane": "qld", "Perth": "wa", "Adelaide": "sa",
            "Gold Coast": "qld", "Canberra": "act", "Hobart": "tas", "Newcastle": "nsw"}
OWN_HOSTS = ("thomsonlocal", "bluecatdigital", "truelocal", "yellow.com.au", "yellowpages", "thryv", "yp.com",
             "ypcdn") + SKIP_HOSTS


def _own_site(href):
    """A link to the business's own website (not the directory, an ad network or a social profile)."""
    href = (href or "").strip()
    return href.startswith("http") and not any(h in href.lower() for h in OWN_HOSTS)


def parse_cards(html, niche, card_sel, name_sel, site_sel, phone_sel, keep=None):
    """Generic listing-card parser: name, own website and phone text from each card (keep(card) filters)."""
    from .scrape import normalize_site
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for card in soup.select(card_sel):
        if keep and not keep(card):
            continue
        n = card.select_one(name_sel)
        name = n.get_text(" ", strip=True) if n else ""
        site = next((a["href"] for a in card.select(site_sel) if a.get("href") and _own_site(a["href"])), "")
        if not name or not site:
            continue
        site = normalize_site(site)
        if site in seen:
            continue
        seen.add(site)
        phones = [a["href"][4:] for a in card.select('a[href^="tel:"]')]
        phones += [p.get_text(" ", strip=True) for p in card.select(phone_sel)]
        out.append({"name": name, "website": site, "niche": niche, "osm_email": "", "osm_whatsapp": phones})
    return out


def parse_thomson(html, niche):
    """Thomson Local (UK) search page -> businesses with their own website + listed phone numbers."""
    return parse_cards(html, niche, "li.listing", "h2.businessName", "li.website a[href], a[href^='http']",
                       "[data-yext=phone]")


# True Local mixes paid ads from other trades into results (recruiters, universities on an interior-design
# page, 30 Nov live test). A card is kept only when its own category list mentions one of our niches.
NICHE_CATEGORY_WORDS = ("interior", "kitchen", "bathroom", "architect", "renovat", "builder", "building",
                        "real estate", "property", "joiner", "cabinet", "tiles", "design", "decorat")


def _truelocal_in_niche(card):
    cats = card.select_one(".categories")
    if not cats:
        return True
    return any(w in cats.get_text(" ", strip=True).lower() for w in NICHE_CATEGORY_WORDS)


def parse_truelocal(html, niche):
    """True Local (Australia) search page -> businesses with their own website + listed phone numbers."""
    return parse_cards(html, niche, "div.result", "a.business-name", "a.tl-website-cta[href]", ".phones",
                       keep=_truelocal_in_niche)


def page_for(day=None):
    """Which results page to read tonight (1-5, rotating), so the same top 25 aren't re-read every night."""
    import datetime as dt
    return (day or dt.date.today()).toordinal() % 5 + 1


def pages_for(country, pass_no=0, day=None):
    """Tonight's results pages for this country: DIRECTORY_PAGES of them in a row, starting at the nightly
    rotation (pass 1, the wide pass, reads the pages after those). Wraps within 1..DIRECTORY_MAX_PAGE."""
    n = config.DIRECTORY_PAGES.get(country, 1)
    top = max(config.DIRECTORY_MAX_PAGE, n)
    start = page_for(day) - 1 + pass_no * n
    return [(start + i) % top + 1 for i in range(n)]


def category_url(country, city, slug, page=1):
    if country == "UAE":
        return f"{BASE}/uae/{city_slug(city)}/{slug}"
    if country == "UK":
        q = f"?page={page}" if page > 1 else ""
        return f"https://www.thomsonlocal.com/search/{slug}/{city_slug(city)}{q}"
    if country == "Australia":
        q = f"?page={page}" if page > 1 else ""
        return f"https://www.truelocal.com.au/find/{slug}/{city_slug(city)}-{AU_STATE.get(city, 'nsw')}{q}"
    return ""


PARSERS = {"UAE": parse_listings, "UK": parse_thomson, "Australia": parse_truelocal}


def _get(url):
    try:
        return requests.get(url, headers=UA, timeout=30)
    except requests.RequestException as e:
        print(f"[directory] {url}: {type(e).__name__}")
        return None


def businesses(country, city, pass_no=0):
    """Tonight's directory results for one city (empty for countries without a directory).
    pass_no 0 = first pages, 1 = the next pages (the wide second pass)."""
    cats = config.DIRECTORY_CATEGORIES.get(country, [])
    if not cats or country not in PARSERS:
        return []
    if country == "UAE" and pass_no:            # Yellow Pages UAE category pages have no paging
        return []
    out, have = [], set()
    pages = pages_for(country, pass_no)
    for slug, niche in cats:
        got = 0
        for page in pages:
            url = category_url(country, city, slug, page)
            r = _get(url)
            if r is not None and r.status_code == 404 and page > 1:
                continue                        # fewer pages than that for this city/category
            if r is None or r.status_code != 200:
                if r is not None:
                    print(f"[directory] {url}: HTTP {r.status_code}")
                continue
            found = [b for b in PARSERS[country](r.text, niche) if b["website"] not in have]
            have.update(b["website"] for b in found)
            out += found
            got += len(found)
            time.sleep(3)                       # polite: one page every few seconds
            if country == "UAE":
                break                           # UAE: one page per category (no paging)
        if not got and pass_no == 0 and 1 not in pages:   # short category: its later pages don't exist
            r = _get(category_url(country, city, slug, 1))
            if r is not None and r.status_code == 200:
                found = [b for b in PARSERS[country](r.text, niche) if b["website"] not in have]
                have.update(b["website"] for b in found)
                out += found
                got = len(found)
                time.sleep(3)
        print(f"[directory] {city}/{slug} pages {pages}: {got} businesses with a website")
    return out
