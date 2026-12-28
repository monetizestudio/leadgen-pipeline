"""Find businesses on OpenStreetMap and pull contact details from their websites."""
import re
import time
from urllib.parse import unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from . import config

UA = {"User-Agent": "MonetizeStudioLeadFinder/1.0 (contact: monetizestudio.github.io)"}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
WA_RE = re.compile(r"(?:wa\.me/|api\.whatsapp\.com/send\?phone=|whatsapp\.com/send\?phone=)\+?(\d{8,15})")
JUNK_EMAIL = ("example.", "sentry", "wixpress", "domain.com", "email.com", "yourname", "@2x", ".png",
              ".jpg", ".jpeg", ".gif", ".svg", ".webp", "noreply", "no-reply", "godaddy", "schema.org",
              # website theme / builder / agency addresses found in site footers
              "-themes.", "themeforest", "themeisle", "themerex", "envato", "wordpress", "wpengine", "squarespace", "wix.com", "weebly", "shopify",
              "qodeinteractive", "webflow", "hubspot", "mailchimp", "sentry.io", "cloudflare")
EMAIL_OK = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$")
CONTACT_PATHS = ["", "/contact", "/contact-us", "/about", "/about-us"]


def normalize_site(url):
    if not url:
        return ""
    url = url.strip()
    if not url.startswith("http"):
        url = "https://" + url
    p = urlparse(url)
    host = p.netloc.lower().removeprefix("www.")
    return f"https://{host}" if host else ""


def clean_emails(found, site=""):
    host = urlparse(site).netloc.removeprefix("www.") if site else ""
    out = []
    for e in found:
        e = unquote(str(e)).strip().strip(".").lower()
        e = re.sub(r"^(mailto:|email:|e-mail:|e:)\s*", "", e)
        if not EMAIL_OK.match(e) or any(j in e for j in JUNK_EMAIL):
            continue
        if e not in out:
            out.append(e)
    # prefer an address on the business's own domain
    out.sort(key=lambda e: 0 if host and e.endswith("@" + host) else 1)
    return out


COUNTRY_CODE = {"US": "1", "Canada": "1", "UK": "44", "UAE": "971", "Australia": "61"}
MOBILE_E164 = {   # what a WhatsApp-able mobile looks like in each country, digits only, with country code
    "UAE": r"9715[024568]\d{7}",
    "UK": r"447\d{9}",
    "Australia": r"614\d{8}",
    "US": r"1[2-9]\d{2}[2-9]\d{6}",      # US/Canada can't tell mobile from landline by number
    "Canada": r"1[2-9]\d{2}[2-9]\d{6}",
}
NANP_TOLL_FREE = ("800", "833", "844", "855", "866", "877", "888")


def whatsapp_number(raw, country):
    """A WhatsApp number in E.164 digits (no +) for this lead's country, or None if it can't be one.
    Fixes the 29 Nov batch: '9297641733' (US, missing 1) -> 19297641733; UAE 800 toll-free and 04 landlines,
    UK/AU landlines are rejected so those leads get an email instead."""
    d = re.sub(r"\D", "", str(raw or ""))
    d = d[2:] if d.startswith("00") else d
    cc = COUNTRY_CODE.get(country)
    if not cc or not d:
        return None
    if not d.startswith(cc) or (cc == "1" and len(d) == 10):
        if d.startswith("0"):
            d = cc + d.lstrip("0")                   # national format: 050..., 07..., 04...
        elif not (cc == "1" and len(d) == 11 and d.startswith("1")):
            d = cc + d                               # missing country code
    if cc == "1" and d[1:4] in NANP_TOLL_FREE:
        return None
    return d if re.fullmatch(MOBILE_E164[country], d) else None


def whatsapp_numbers(raws, country):
    out = []
    for r in raws:
        n = whatsapp_number(r, country)
        if n and n not in out:
            out.append(n)
    return out


def uae_style_mobiles(text, country):
    """Mobile numbers that count as WhatsApp in this country (UAE 05x, UK 07x, AU 04x), as E.164 digits."""
    pattern = config.MOBILE_AS_WHATSAPP.get(country)
    if not pattern or not text:
        return []
    out = []
    for groups in re.findall(pattern, text):
        n = whatsapp_number(COUNTRY_CODE[country] + "".join(g for g in groups if g), country)
        if n and n not in out:
            out.append(n)
    return out


def extract_contacts(html, site="", country=""):
    """Return (emails, whatsapp_numbers, visible_text) from one HTML page."""
    soup = BeautifulSoup(html, "html.parser")
    hrefs = " ".join(a.get("href", "") for a in soup.find_all("a"))
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    text = " ".join(soup.get_text(" ").split())
    mailtos = re.findall(r"mailto:([^?\"'\s]+)", hrefs)
    emails = clean_emails(mailtos + EMAIL_RE.findall(text), site)
    was = list(dict.fromkeys(WA_RE.findall(hrefs + " " + text)))
    for n in uae_style_mobiles(hrefs + " " + text, country):
        if n not in was:
            was.append(n)
    return emails, was, text


OVERPASS_SERVERS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]


def _ask_overpass(q, deadline):
    """Run one Overpass query, trying each free server in turn. Raises with every server's error."""
    errors = []
    for server in OVERPASS_SERVERS:
        for attempt in range(2):
            if time.time() > deadline:
                errors.append("out of time")
                raise RuntimeError("; ".join(errors))
            try:
                r = requests.post(server, data={"data": q}, headers=UA, timeout=120)
            except requests.RequestException as e:
                errors.append(f"{server.split('/')[2]}: {type(e).__name__}")
                break
            if r.status_code in (429, 502, 503, 504):
                errors.append(f"{server.split('/')[2]}: HTTP {r.status_code}")
                time.sleep(15 * (attempt + 1))
                continue
            if r.status_code != 200:
                errors.append(f"{server.split('/')[2]}: HTTP {r.status_code}")
                break
            try:
                return r.json()
            except ValueError:          # HTTP 200 with an error page instead of data: a busy server, ask the next
                errors.append(f"{server.split('/')[2]}: no data in the answer")
                break
    raise RuntimeError("; ".join(errors) or "no server answered")


def overpass_businesses(lat, lon, radius=None, country=""):
    """Businesses in our niches within `radius` metres of a city centre that list a website.
    The main niche list is one query (as it always was); a country's extra categories are a second,
    separate query, so if the extras are slow or fail the main search still works."""
    radius = radius or config.SEARCH_RADIUS_M
    around = f"(around:{radius},{lat},{lon})"
    has_site = '[~"^(website|contact:website)$"~"."]'
    extra = config.EXTRA_OSM_TAGS.get(country, [])
    tags = config.OSM_TAGS + extra
    name_rules = config.COMPANY_NAME_NICHES.get(country, [])

    def query(tag_list, more=""):
        parts = "".join(f'nwr["{k}"="{v}"]{has_site}{around};' for k, v, _ in tag_list) + more
        return f"[out:json][timeout:90];({parts});out center tags 400;"

    deadline = time.time() + 360          # give up on a city after 6 min, so one slow city can't eat the night
    try:
        data = _ask_overpass(query(config.OSM_TAGS), deadline)
    except RuntimeError as e:
        raise RuntimeError(f"OpenStreetMap search failed ({e})")
    more = ""
    if name_rules:
        names = "|".join(rx for rx, _ in name_rules).replace("[\\s-]?", ".?").replace('"', "")
        more = f'nwr["office"="company"]["name"~"{names}",i]{has_site}{around};'
    if extra or more:
        try:
            data["elements"] = data.get("elements", []) + \
                _ask_overpass(query(extra, more), deadline).get("elements", [])
        except RuntimeError as e:  # extras are a bonus: keep the main results
            print(f"extra categories skipped ({e})")
    out = []
    for el in data.get("elements", []):
        t = el.get("tags", {})
        niche = next((nm for k, v, nm in tags if t.get(k) == v), None)
        if not niche and t.get("office") == "company":
            niche = next((nm for rx, nm in name_rules if re.search(rx, t.get("name", ""), re.I)), None)
        phones = " ".join(t.get(k, "") for k in ("contact:whatsapp", "whatsapp", "mobile", "contact:mobile",
                                                  "phone", "contact:phone"))

        site = normalize_site(t.get("website") or t.get("contact:website"))
        if not (t.get("name") and site and niche):
            continue
        out.append({
            "name": t["name"],
            "website": site,
            "niche": niche,
            "osm_email": t.get("email") or t.get("contact:email") or "",
            "osm_whatsapp": uae_style_mobiles(phones, country),
        })
    time.sleep(5)  # be gentle with the free Overpass servers
    return out


WA_ANY_RE = re.compile(r"(?:wa\.me/|whatsapp\.com/send/?\?(?:[^\"'\s<>]*?&(?:amp;)?)?phone=|whatsapp://send/?\?"
                       r"(?:[^\"'\s<>]*?&(?:amp;)?)?phone=)(?:%2B|\+)?(\d[\d\s-]{7,16})", re.I)
WA_WIDGET_RE = re.compile(r"whats?app[\w-]{0,20}[\"']?\s*[:=]\s*[\"']\s*(\+?\d[\d\s()-]{7,18})[\"']", re.I)
PHONE_FIELD_RE = re.compile(r"[\"']telephone[\"']\s*:\s*[\"']([^\"']{8,24})[\"']", re.I)
CONTACT_LINK_RE = re.compile(r"contact|get-?in-?touch|about|team|people|staff|whatsapp|enquir|book", re.I)
BIO_HOSTS = ("linktr.ee", "beacons.ai", "bio.link", "instagram.com", "facebook.com")


def _page(url):
    try:
        r = requests.get(url, headers=UA, timeout=12)
        return r.text if r.status_code == 200 and "html" in r.headers.get("content-type", "") else ""
    except requests.RequestException:
        return ""


def whatsapp_in(html, country):
    """WhatsApp numbers anywhere in a page, also in chat buttons and hidden data that the normal read skips.
    Where a mobile can be told from a landline (UAE, UK, Australia) a listed mobile counts too. A US or Canadian
    number counts only when the page itself says it is WhatsApp."""
    nums = whatsapp_numbers(WA_ANY_RE.findall(html) + WA_WIDGET_RE.findall(html), country)
    if country not in config.UNVERIFIED_WHATSAPP:
        _, listed, _ = extract_contacts(html, "", country)
        nums += whatsapp_numbers(listed + PHONE_FIELD_RE.findall(html), country)
    return list(dict.fromkeys(nums))


def deep_whatsapp(site, country, max_pages=12):
    """The thorough search before a business is emailed (Azeem, 28 Dec 2026): the home page, every contact, about
    and team page it links to, and its link-in-bio, Instagram and Facebook pages when they open. [] = none found."""
    home = _page(site)
    if not home:
        return []
    host = urlparse(site).netloc.removeprefix("www.")
    own = [urljoin(site + "/", p.lstrip("/")) for p in CONTACT_PATHS[1:]]
    bio = []
    for a in BeautifulSoup(home, "html.parser").find_all("a", href=True):
        url = urljoin(site + "/", a["href"]).split("#")[0]
        where = urlparse(url).netloc.lower().removeprefix("www.")
        if where == host and CONTACT_LINK_RE.search(a["href"] + " " + a.get_text(" ")):
            own.append(url)
        elif any(where == h or where.endswith("." + h) for h in BIO_HOSTS):
            bio.append(url)
    deadline = time.time() + 90
    urls = list(dict.fromkeys(own))[:max_pages] + list(dict.fromkeys(bio))[:4]
    found = whatsapp_in(home, country)
    for url in urls:
        if found or time.time() > deadline:
            break
        found = whatsapp_in(_page(url), country)
    return found


def fetch_site(site, country=""):
    """Visit home + contact/about pages. Returns dict with emails, whatsapp, text."""
    emails, was, texts = [], [], []
    deadline = time.time() + 60             # a slow site gets at most a minute
    for path in CONTACT_PATHS + config.CONTACT_PATHS_EXTRA.get(country, []):
        if time.time() > deadline:
            break
        try:
            r = requests.get(urljoin(site + "/", path.lstrip("/")), headers=UA, timeout=15)
            if r.status_code != 200 or "text/html" not in r.headers.get("content-type", ""):
                continue
            e, w, t = extract_contacts(r.text, site, country)
            emails += [x for x in e if x not in emails]
            was += [x for x in w if x not in was]
            texts.append(t[:3000])
        except requests.RequestException:
            continue
    return {"emails": clean_emails(emails, site), "whatsapp": was, "text": " ".join(texts)[:8000]}
