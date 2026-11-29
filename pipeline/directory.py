"""Yellow Pages UAE (yellowpages-uae.com): a dedicated UAE business directory, free to read.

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


def businesses(country, city):
    """Tonight's directory results for one city (empty for countries without a directory)."""
    cats = config.DIRECTORY_CATEGORIES.get(country, [])
    if not cats:
        return []
    out, have = [], set()
    for slug, niche in cats:
        url = f"{BASE}/uae/{city_slug(city)}/{slug}"
        try:
            r = requests.get(url, headers=UA, timeout=30)
        except requests.RequestException as e:
            print(f"[directory] {url}: {type(e).__name__}")
            continue
        if r.status_code != 200:
            print(f"[directory] {url}: HTTP {r.status_code}")
            continue
        found = [b for b in parse_listings(r.text, niche) if b["website"] not in have]
        have.update(b["website"] for b in found)
        out += found
        print(f"[directory] {city}/{slug}: {len(found)} businesses with a website")
        time.sleep(3)                           # polite: one page every few seconds
    return out
