"""Make sure every link we email works and can't be broken by the way it is written.

Why (29 Nov 2026): a lead (CLAMROC, Gold Coast) could not open the link in our AI-written reply. The booking
page itself works, but a link written mid-sentence with a full stop or bracket stuck to the end
("...book here: https://calendly.com/x/30min.") opens a Calendly 404 in most mail apps. So before any email
goes out:
  1. tidy()     puts every link on its own line with nothing glued to it (no full stop, bracket, quote,
                Markdown [text](url) wrapper),
  2. problems() lists links that are not allowed (the AI must not invent links) or don't open (HTTP check),
and the caller holds the email as a draft + pings instead of sending something broken.
"""
import re

import requests

URL_RE = re.compile(r"https?://[^\s<>\"'\]\[()]+", re.I)
TRAIL = ".,;:!?'\")]}>*_"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0 Safari/537.36"}
_cache = {}


def find(text):
    """Every link in the text, with any punctuation stuck to its end removed."""
    return [u.rstrip(TRAIL) for u in URL_RE.findall(text or "")]


def tidy(text):
    """Rewrite the text so each link stands alone on its own line, exactly as it should be clicked."""
    if not text:
        return text
    text = re.sub(r"\[([^\]]*)\]\((https?://[^)\s]+)\)", r"\2", text)       # Markdown link -> bare link
    text = re.sub(r"<(https?://[^>\s]+)>", r"\1", text)                       # <link> -> link

    text = URL_RE.sub(lambda m: "\n" + m.group(0).rstrip(TRAIL) + "\n", text)   # punctuation after it is dropped
    text = re.sub(r"\((\s*\n)", r"\1", text)                                     # "(" left before a link
    lines = [ln.strip() for ln in text.split("\n")]
    out = []
    for ln in lines:
        if re.fullmatch(r"[\s.,;:!?)\]>'\"*_-]*", ln):
            ln = ""
        if ln == "" and out and out[-1] == "":
            continue                                                           # no double blank lines
        out.append(ln.strip() if URL_RE.fullmatch(ln.strip() or "-") else ln)
    # a link line gets a blank line above and below it so mail apps can't join it to the text
    final = []
    for i, ln in enumerate(out):
        is_url = bool(URL_RE.fullmatch(ln or "-"))
        if is_url and final and final[-1] != "":
            final.append("")
        final.append(ln)
        if is_url and i + 1 < len(out) and out[i + 1] != "":
            final.append("")
    return "\n".join(final).strip()


def works(url, tries=2):
    """True if the link opens (HTTP status below 400 after redirects). Results are cached for the run."""
    if url in _cache:
        return _cache[url]
    ok = False
    for _ in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=20, allow_redirects=True)
            ok = r.status_code < 400
            if ok or r.status_code in (404, 410):
                break
        except requests.RequestException:
            continue
    _cache[url] = ok
    return ok


def problems(text, allowed=None, check=True):
    """Reasons this email must not go out as it is: links not on the allowed list, or links that don't open.
    allowed=None means any link is allowed (still checked)."""
    issues = []
    for url in dict.fromkeys(find(text)):
        if allowed is not None and url not in allowed:
            issues.append(f"link not allowed: {url}")
        elif check and "instagram.com" not in url and not works(url):   # Instagram refuses checks from GitHub
            issues.append(f"link does not open: {url}")
    return issues
