"""PDF audit of a lead's website and Instagram (Azeem, 29 Nov 2026).

The first email offers "a short PDF audit of your website and Instagram". When a lead says yes, the reply check
calls make(page): it reads their website, finds their Instagram from it, reads the public profile numbers,
has the AI write the audit from those facts only, builds a branded PDF and returns (email body, pdf bytes,
file name). The reply email is short and carries the PDF as an attachment plus the booking link.

Only facts we actually read go in the PDF. If Instagram can't be read (not linked on the site, private, or
Instagram blocks the request), the PDF says so plainly and the Instagram part is about what we could see.
"""
import datetime as dt
import io
import json
import os
import re
from urllib.parse import urljoin

import requests

from . import ai, config, links, notion, scrape

IG_SKIP = {"p", "reel", "reels", "explore", "stories", "tv", "accounts", "share", "about", "developer", "legal",
           "direct", "web", "instagram"}
IG_RE = re.compile(r"instagram\.com/([A-Za-z0-9_.]{2,30})/?", re.I)
BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/126.0 Safari/537.36", "Accept-Language": "en-GB,en;q=0.9"}


def no_instagram_line(handle):
    if not handle:
        return ("Your website doesn't link to an Instagram profile, so visitors who want to see more of your "
                "work have nowhere to go. A linked profile with short project videos fixes that.")
    return (f"Instagram didn't let us load @{handle} automatically, so I haven't judged the feed itself. "
            "On the call I'll go through it with you: how often you post, how many posts are Reels, and what "
            "gets the most engagement.")


def booking_link():
    return os.environ.get("BOOKING_LINK", "").strip().rstrip(links.TRAIL)


def instagram_handle(html):
    """First real profile link on the page: instagram.com/clamroc -> 'clamroc' (posts, reels etc. skipped)."""
    for m in IG_RE.finditer(html or ""):
        h = m.group(1).strip(".").lower()
        if h and h not in IG_SKIP:
            return h
    return ""


def find_instagram(site):
    """Look for an Instagram link on the home page, then the contact/about pages."""
    for path in ("", "contact", "contact-us", "about", "about-us"):
        try:
            r = requests.get(urljoin(site.rstrip("/") + "/", path), headers=BROWSER, timeout=15)
            if r.status_code == 200:
                h = instagram_handle(r.text)
                if h:
                    return h
        except requests.RequestException:
            continue
    return ""


# ---------- Audit on a call (Azeem, 29 Nov 2026 evening): this is what a "yes" gets now ----------
# The cold email asks them to reply "yes" for an audit. The yes gets this reply: our business representative
# presents the audit on a 15-minute call, covering their socials (named from the links on their website),
# their website and how we can help double their sales. No PDF is sent (the PDF code below is kept, unused).
SOCIALS = [("Instagram", r"instagram\.com/(?!p/|reel|explore|stories)[A-Za-z0-9_.]{2,}"),
           ("Facebook", r"facebook\.com/(?!sharer|share|dialog|plugins|tr\b)[A-Za-z0-9_.\-]{2,}"),
           ("LinkedIn", r"linkedin\.com/(?:company|in)/[A-Za-z0-9_\-]{2,}"),
           ("TikTok", r"tiktok\.com/@[A-Za-z0-9_.]{2,}"),
           ("YouTube", r"youtube\.com/(?:@|channel/|c/|user/)[A-Za-z0-9_\-]{2,}"),
           ("Pinterest", r"pinterest\.[a-z.]+/(?!pin/)[A-Za-z0-9_\-]{2,}"),
           ("Houzz", r"houzz\.[a-z.]+/(?:pro|professionals|user)/[A-Za-z0-9_\-]{2,}"),
           ("X", r"(?:twitter|x)\.com/(?!intent|share|home)[A-Za-z0-9_]{2,}")]


def socials_in(html):
    """Social profiles linked from a page, in a fixed order: ['Instagram', 'Facebook', ...]."""
    return [name for name, pat in SOCIALS if re.search(pat, html or "", re.I)]


def find_socials(site):
    found = []
    for path in ("", "contact", "contact-us", "about", "about-us"):
        try:
            r = requests.get(urljoin(site.rstrip("/") + "/", path), headers=BROWSER, timeout=15)
            if r.status_code == 200:
                found += [s for s in socials_in(r.text) if s not in found]
                if path == "" and found:
                    break                     # home page footer usually has them all
        except requests.RequestException:
            continue
    return [name for name, _ in SOCIALS if name in found]


def _join(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def call_offer_email(greet, socials, website, link, sender_first):
    domain = re.sub(r"^https?://(www\.)?", "", website or "").strip("/")
    social_line = f"your socials ({_join(socials)})" if socials else "your social media presence"
    site_line = f"your website ({domain})" if domain else "your website"
    return (f"Hi {greet},\n\nGreat, your audit is being put together now.\n\n"
            f"On a quick 15-minute call, our business representative will present it to you. It covers:\n"
            f"- {social_line}\n- {site_line}\n- how we can help you double your sales\n\n"
            f"Pick a time that suits you here:\n\n{link}\n\n{sender_first}")


def call_offer(page):
    """(email body, note) for a lead who said yes to the audit. Never raises."""
    site = (page["properties"].get("Website") or {}).get("url") or ""
    socials = []
    if site:
        try:
            socials = find_socials(site)
        except Exception as e:
            print(f"[audit] socials lookup failed: {config.redact(e)[:80]}")
    body = call_offer_email(_greet(page), socials, site, booking_link(), config.SENDER_NAME.split()[0])
    return body, f"audit-on-call offer; socials found: {', '.join(socials) or 'none'}"


def _num(s):
    s = (s or "").replace(",", "").strip().lower()
    mult = 1000 if s.endswith("k") else 1_000_000 if s.endswith("m") else 1
    try:
        return int(float(s.rstrip("km")) * mult)
    except ValueError:
        return None


def parse_og(html):
    """Public profile page meta: '1,234 Followers, 56 Following, 78 Posts - See Instagram photos ...'."""
    m = re.search(r'<meta[^>]+property="og:description"[^>]+content="([^"]+)"', html or "")
    if not m:
        return None
    t = m.group(1)
    f = re.search(r"([\d.,]+[KkMm]?)\s+Followers", t)
    p = re.search(r"([\d.,]+[KkMm]?)\s+Posts", t)
    if not (f or p):
        return None
    return {"followers": _num(f.group(1)) if f else None, "posts": _num(p.group(1)) if p else None}


def parse_profile_json(data, today=None):
    """Instagram web profile JSON -> the few numbers the audit uses (recent posts: videos vs photos, dates)."""
    today = today or dt.date.today()
    u = (data or {}).get("data", {}).get("user") or {}
    if not u:
        return None
    edges = (u.get("edge_owner_to_timeline_media") or {}).get("edges") or []
    recent = []
    for e in edges[:12]:
        n = e.get("node") or {}
        ts = n.get("taken_at_timestamp")
        recent.append({
            "video": bool(n.get("is_video")),
            "date": dt.date.fromtimestamp(ts).isoformat() if ts else "",
            "likes": (n.get("edge_liked_by") or n.get("edge_media_preview_like") or {}).get("count"),
            "comments": (n.get("edge_media_to_comment") or {}).get("count"),
        })
    out = {
        "followers": (u.get("edge_followed_by") or {}).get("count"),
        "posts": (u.get("edge_owner_to_timeline_media") or {}).get("count"),
        "bio": (u.get("biography") or "")[:300],
        "private": bool(u.get("is_private")),
        "business": bool(u.get("is_business_account")),
        "category": u.get("category_name") or "",
        "recent": recent,
    }
    if recent and recent[0]["date"]:
        out["days_since_last_post"] = (today - dt.date.fromisoformat(recent[0]["date"])).days
    return out


def instagram_profile(handle):
    """Public numbers for one profile, or None if Instagram won't show them to a logged-out visitor."""
    for host in ("https://i.instagram.com", "https://www.instagram.com"):
        try:
            r = requests.get(f"{host}/api/v1/users/web_profile_info/",
                             params={"username": handle}, timeout=20,
                             headers={**BROWSER, "x-ig-app-id": "936619743392459",
                                      "Referer": f"https://www.instagram.com/{handle}/"})
            print(f"[audit] instagram {host[8:]}: HTTP {r.status_code}")
            if r.status_code == 200:
                prof = parse_profile_json(r.json())
                if prof:
                    return prof
        except (requests.RequestException, ValueError):
            pass
    try:
        r = requests.get(f"https://www.instagram.com/{handle}/", headers=BROWSER, timeout=20)
        if r.status_code == 200:
            return parse_og(r.text)
    except requests.RequestException:
        pass
    return None


def instagram_facts(handle, prof):
    """Plain-English facts for the AI (and nothing it could make up)."""
    if not handle:
        return "No Instagram link was found on their website."
    if not prof:
        return (f"Their website links to Instagram @{handle}, but the profile numbers could not be loaded "
                "automatically. Do not state any Instagram numbers or post details.")
    lines = [f"Instagram @{handle}."]
    if prof.get("private"):
        lines.append("The profile is private.")
    if prof.get("followers") is not None:
        lines.append(f"Followers: {prof['followers']:,}.")
    if prof.get("posts") is not None:
        lines.append(f"Total posts: {prof['posts']:,}.")
    rec = prof.get("recent") or []
    if rec:
        vids = sum(1 for p in rec if p["video"])
        lines.append(f"Of the last {len(rec)} posts, {vids} are videos/Reels and {len(rec) - vids} are photos.")
        likes = [p["likes"] for p in rec if isinstance(p.get("likes"), int)]
        if likes:
            lines.append(f"Average likes on those posts: {sum(likes) // len(likes)}.")
    if prof.get("days_since_last_post") is not None:
        lines.append(f"Last post was {prof['days_since_last_post']} days ago.")
    if prof.get("bio"):
        lines.append(f"Bio: \"{prof['bio']}\".")
    if not rec:
        lines.append("Individual posts could not be loaded, so do not describe specific posts.")
    return " ".join(lines)


AUDIT_PROMPT = """You write a short, honest audit for {sender} of Monetize Studio (cinematic project/property videos plus
Meta ads that turn them into enquiries). The lead asked for it after our email offered "a short PDF audit of how you
could win more enquiries online". It becomes a 1-2 page PDF, so write it for the business owner.

Lead: {company} ({niche}, {city}, {country}). Greet them as: {greet}
Website text (may be messy):
\"\"\"{site}\"\"\"
{ig_block}
Rules: use only what the website text{ig_rule} supports. Never invent numbers, posts, reviews, awards, clients
or results. Plain words, specific to this business, no fluff, no exclamation marks.

JSON only, keys:
- "summary": 2 sentences, the single biggest opportunity.
- "website_working": 1-3 short points.  - "website_gaps": 2-3 short, fixable points.
{ig_keys}- "plan": exactly 3 concrete first steps (video + Meta ads for their area), each one sentence.
- "email": the reply email body, 50-90 words: "Hi {greet}," then say their audit is attached as a PDF, one line
  with the biggest finding, one line that these fixes are what bring in a lot more enquiries from the work they
  already do, then invite them to a quick 15-minute call where you walk them through the full audit and plan,
  then the booking link exactly as {link} alone on its own line with a blank line above and below, then sign
  off "{first}". No other link. Never say a video is attached.
"""
IG_BLOCK = """Instagram facts (the ONLY Instagram information you may use):
\"\"\"{ig}\"\"\"
"""
IG_KEYS = """- "instagram_working": 0-2 short points. - "instagram_gaps": 1-3 short, fixable points.
"""
NO_IG_RULE = """
Do NOT mention Instagram or any social media profile anywhere (we could not open it), not in the summary, the
points, the plan or the email."""


def write_audit(page, site_text, ig_text, greet):
    """ig_text empty = Instagram couldn't be read: the audit doesn't mention it at all (Azeem, 29 Nov)."""
    first = config.SENDER_NAME.split()[0]
    ig_block = IG_BLOCK.format(ig=ig_text) if ig_text else NO_IG_RULE
    prompt = AUDIT_PROMPT.format(ig_block=ig_block, ig_rule=" and Instagram facts" if ig_text else "",
                                 ig_keys=IG_KEYS if ig_text else "",
        sender=config.SENDER_NAME, first=first, link=booking_link(),
        company=notion.read(page, "Business") or "", niche=notion.read(page, "Niche") or "",
        city=notion.read(page, "City") or "", country=notion.read(page, "Country") or "",
        greet=greet, site=site_text[:5000], ig=ig_text)
    data = ai._call(prompt)
    res = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
    if isinstance(res, list):
        res = next((x for x in res if isinstance(x, dict)), {})
    if not res.get("email") or not res.get("plan"):
        raise ValueError("audit answer missing email or plan")
    return res


def _greet(page):
    """The name our first email used ('Hi Tony,'), so the reply never switches names."""
    m = re.match(r"Hi ([^,\n]{1,40}),", notion.read(page, "Message") or "")
    return m.group(1).strip() if m else (notion.read(page, "First name") or "there")


def build_pdf(company, website, handle, audit, today=None):
    """Branded 1-2 page PDF (reportlab, free)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer
    from xml.sax.saxutils import escape

    today = today or dt.date.today()
    ink, accent, muted = colors.HexColor("#1b1b1f"), colors.HexColor("#c2410c"), colors.HexColor("#6b6b73")
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=20, leading=24,
                        textColor=ink, alignment=0, spaceAfter=2)
    sub = ParagraphStyle("sub", parent=ss["Normal"], fontSize=9.5, textColor=muted, leading=13)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=12.5, textColor=accent,
                        spaceBefore=10, spaceAfter=3)
    h3 = ParagraphStyle("h3", parent=ss["Normal"], fontName="Helvetica-Bold", fontSize=10, textColor=ink,
                        spaceBefore=4, spaceAfter=1)
    body = ParagraphStyle("body", parent=ss["Normal"], fontSize=10, leading=14, textColor=ink)
    item = ParagraphStyle("item", parent=body, leftIndent=10, bulletIndent=0, spaceAfter=2)

    def pts(items):
        return [Paragraph(escape(str(x)), item, bulletText="•") for x in (items or []) if str(x).strip()]

    show_ig = bool(audit.get("instagram_working") or audit.get("instagram_gaps"))
    story = [Paragraph(f"Growth audit: {escape(company)}", h1),
             Paragraph(f"Prepared by {escape(config.SENDER_NAME)}, Monetize Studio · {today:%d %B %Y}", sub),
             Paragraph(escape(" · ".join(x for x in (website, f"Instagram @{handle}" if handle and show_ig else "") if x)),
                       sub),
             Spacer(1, 4), HRFlowable(width="100%", color=accent, thickness=1.2), Spacer(1, 6),
             Paragraph("In short", h2), Paragraph(escape(audit.get("summary", "")), body),
             Paragraph("Website", h2), Paragraph("What's working", h3), *pts(audit.get("website_working")),
             Paragraph("Where enquiries are being lost", h3), *pts(audit.get("website_gaps")),
             ]
    if show_ig:
        story.append(Paragraph("Instagram", h2))
        if audit.get("instagram_working"):
            story += [Paragraph("What's working", h3), *pts(audit.get("instagram_working"))]
        story += [Paragraph("What to fix", h3), *pts(audit.get("instagram_gaps"))]
    story.append(Paragraph("What I'd do first", h2))
    story += [Paragraph(escape(str(s)), item, bulletText=f"{i}.") for i, s in enumerate(audit.get("plan") or [], 1)]
    link = booking_link()
    story += [Spacer(1, 8), HRFlowable(width="100%", color=colors.HexColor("#e5e5ea"), thickness=0.8),
              Paragraph("Next step", h2),
              Paragraph("A quick 15-minute call where I walk you through your full audit and plan (video ideas, ad "
                        "targeting, budget). These fixes are what bring in a lot more enquiries from the work you "
                        "already do."
                        + (f' Book a time: <link href="{escape(link)}" color="#c2410c">{escape(link)}</link>'
                           if link else ""), body)]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm, title=f"{company} audit", author="Monetize Studio")
    doc.build(story)
    return buf.getvalue()


def filename(company):
    slug = re.sub(r"[^A-Za-z0-9]+", "-", company or "audit").strip("-")[:40] or "audit"
    return f"{slug}-growth-audit.pdf"


def make(page):
    """(email body, pdf bytes, file name, note) for one lead. Raises if the audit can't be written."""
    site = (page["properties"].get("Website") or {}).get("url") or ""
    company = notion.read(page, "Business") or ""
    site_text, handle, prof = "", "", None
    if site:
        try:
            site_text = scrape.fetch_site(site)["text"][:5000]
        except Exception as e:
            print(f"[audit] could not read site: {config.redact(e)[:100]}")
        handle = find_instagram(site)
    if handle:
        prof = instagram_profile(handle)
    ig_text = instagram_facts(handle, prof) if prof else ""     # can't read it -> don't mention it
    print(f"[audit] {company}: instagram @{handle or '-'}, numbers {'yes' if prof else 'no'}")
    res = write_audit(page, site_text, ig_text, _greet(page))
    if not prof:
        # nothing read from Instagram: the PDF leaves Instagram out completely (Azeem, 29 Nov)
        res["instagram_working"], res["instagram_gaps"] = [], []
    pdf = build_pdf(company, site, handle, res)
    note = f"Instagram @{handle}: {'numbers read' if prof else 'numbers not available'}" if handle \
        else "No Instagram linked on their site"
    return res["email"].strip(), pdf, filename(company), note
