"""All settings for the Monetize Studio directory pipeline. Edit this file to change targets."""
import datetime as dt
import os
import re

# ---------- Secrets (set as GitHub Actions secrets, never commit them) ----------
NOTION_TOKEN = os.environ.get("NOTION_TOKEN", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
GMAIL_ADDRESS = os.environ.get("GMAIL_ADDRESS", "")
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
SENDER_NAME = os.environ.get("SENDER_NAME", "Azeem Danish")
SENDER_ADDRESS = os.environ.get("SENDER_ADDRESS", "Monetize Studio, Karachi, Pakistan")


def redact(text):
    """Remove secrets from any text before it is logged to Notion, ntfy or the console."""
    text = str(text)
    for secret in (GEMINI_API_KEY, NOTION_TOKEN, GMAIL_APP_PASSWORD):
        if secret:
            text = text.replace(secret, "***")
    return re.sub(r"key=[A-Za-z0-9._\-]+", "key=***", text)

# ---------- Notion databases (Lead Gen HQ) ----------
LEADS_DB = "41e3ff41f39f81bc9a1cc6646c5ba814"
RUNS_DB = "41e3ff41f39f8162bed5f2011e55ae06"
CHECKED_DB = "41e3ff41f39f814ea83dc87b7123cc2f"   # audit log: every business checked
WORK_PAGE = "4443ff41f39f81009e82c520df01c307"    # "Email work samples": the Drive folder a "yes" gets
WEBSITE = "https://monetizestudio.github.io/"
INSTAGRAM = "https://instagram.com/monetize.studio"
ALERTS_DB = "4403ff41f39f8186bbc0e7bbe2f4c5bf"    # every alert sent to Azeem's phone (pipeline/alert.py)

# ---------- Chrome days (Azeem, 1 Jan 2027: LinkedIn and new WhatsApp people on 3 days a week) ----------
CHROME_DAYS = (1, 3, 5)        # Tuesday, Thursday, Saturday, before 5 PM (Azeem chose the days)


def chrome_day(day):
    return day < dt.date(2027, 1, 2) or day.weekday() in CHROME_DAYS


# ---------- WhatsApp run plan (only for the "Tomorrow" line of the 9 PM report) ----------
# The rules themselves are in the project file whatsapp/weekday-run/weekday-whatsapp-run.md. Change both together.
WA_FOLLOW_UP_DAYS = (0, 2, 4)  # Monday, Wednesday, Friday
WA_FOLLOW_UPS_MAX = 120        # on one day, both numbers together


def whatsapp_plan(day, followups_due):
    """What WhatsApp does on this Karachi day, or "" for nothing. Azeem, 1 Jan 2027: from 2 January 50 new people (25
    from each of the two numbers) on Tuesday, Thursday, Saturday; follow-ups on Monday, Wednesday, Friday."""
    if day < dt.date(2027, 1, 2):
        return ""
    if day.weekday() in CHROME_DAYS:
        return "50 new people"
    if day.weekday() in WA_FOLLOW_UP_DAYS and followups_due:
        return f"{min(followups_due, WA_FOLLOW_UPS_MAX)} WhatsApp follow-ups"
    return ""


# ---------- Cold email (Azeem, 28 Dec 2026: "cold email start again because only WhatsApp is a very small rate") ----------
# Off from 4 to 28 December. WhatsApp stays first: the best brands go there. Email is only for good brands where a
# thorough search (scrape.deep_whatsapp) found no WhatsApp number, or whose number turned out not to be on WhatsApp.
# False stops every email at once and makes the search skip businesses without a WhatsApp number.
EMAIL_ON = True
# Azeem's weekly plan (4 Dec 2026 ~4 PM): on Sun/Tue/Thu nights top each region's unsent WhatsApp queue up to
# WA_QUEUE_PER_REGION (10; UK, US, UAE, Australia), however many businesses that takes. A night run that hits the GitHub time limit while a region is still short
# starts itself again ("round" 1, 2...) reading the next directory pages, up to FIND_MAX_ROUNDS runs per night.
FIND_MAX_ROUNDS = 3
WA_FIND_TIME_LIMIT_MIN = 320  # per run (job timeout 350; GitHub's hard cap is 360)
WA_MAX_CANDIDATES = 8000      # businesses checked per run (no real cap: keep going until 25 each)

# ---------- Targets ----------
# WhatsApp plan v2 (Azeem, 21 Dec 2026): the laptop sender sends up to 50 new a day (ramp 20/35/50) shared by
# all regions, about 12 per region at full speed. The finder now runs EVERY night and tops the unsent WhatsApp
# queue of each region up to this (about 2-3 days of stock), so the queue never runs dry.
# Azeem, 28 Dec 2026: "every day there should be 20 WhatsApp numbers of foreign regions", growing with the 35 and 50
# messages a day of the weekly plan. The WhatsApp run works on one to three regions a day, so each region needs more.
def wa_queue_per_region(day):
    """Unsent WhatsApp leads the nightly search keeps ready per region."""
    return 30 if day < dt.date(2027, 1, 4) else 40 if day < dt.date(2027, 1, 11) else 55


# Azeem, 28 Dec 2026: finish the people already waiting before new ones are searched ("finish both lists first").
# While more than this many foreign WhatsApp leads wait in total, the night searches only for email leads.
# Azeem, 29 Dec: a good business with a WhatsApp number that the email search comes across is still saved as a WhatsApp
# lead (once, see notion.lead_exists). It waits its turn and gets no email, so no good lead is lost.
WA_PAUSE_SEARCH_ABOVE = 0


def email_queue_per_region(day):
    """Unsent email leads the nightly search keeps ready per region: about a week of sending."""
    week = min(max(0, (day - EMAIL_START).days // 7), len(EMAIL_WEEKLY_CAP) - 1)
    return -(-EMAIL_WEEKLY_CAP[week] * 5 // len(EMAIL_ORDER))


EMAIL_FIND_LIMIT_MIN = 120    # the email part of the night runs after the WhatsApp part, for at most this long
# Which channel a brand gets, by AI fit score 1-10 (Azeem, 28 Dec 2026: "4 to 8 email, 6 to 10 WhatsApp"):
#   9-10  WhatsApp. No number found: the lead waits (send.held) until Claude has searched LinkedIn, Instagram, Facebook
#         and TikTok by hand and written HAND_SEARCHED in Fit notes. Only then it gets an email.
#   6-8   WhatsApp if there is a number, otherwise email.
#   4-5   email only, never WhatsApp.      Below 4: dropped.
MIN_FIT_SCORE = 4
MIN_WHATSAPP_SCORE = 6
HAND_SEARCH_SCORE = 9
HAND_SEARCHED = re.compile(r"Hand search \d{4}-\d\d-\d\d: no WhatsApp", re.I)
CITY_CHUNK = 60               # businesses checked in one city before giving the next region a turn
SEND_DELAY_SEC = (60, 120)    # random pause between emails: 1-2 minutes

# ---------- How many emails a day ----------
# Agreed with Azeem on 28 Dec 2026: 20 a day in total, follow-ups included, 20 more each week, never above 60.
# In November ~100 a day from this new Gmail put our emails in spam. Weekdays only, like the WhatsApp runs.
EMAIL_START = dt.date(2026, 12, 28)
EMAIL_WEEKLY_CAP = [20, 40, 60]           # week 1, week 2, week 3 and after
EMAIL_ORDER = ["australia", "uae", "uk", "na"]   # the order their mornings come in; unused places move to the next
EMAIL_HOURS = (8, 17)                     # the recipient's own local time
SEND_WAIT_HOURS = 3.5                     # an automatic start waits this long for the next region to open
FOLLOWUP_SHARE = 0.5                      # follow-ups use at most half of a region's places
FOLLOWUP_MAX_AGE_DAYS = 14                # older conversations are left alone (~650 people from Nov/early Dec)
MAX_BOUNCE_SHARE = 0.05                   # stop if more than this share of the last 7 days' first emails bounced
BOUNCE_MIN = 3                            # ... and at least this many bounced: 2 of 25 says little (29 Dec 2026)
BOUNCE_MIN_SENT = 20                      # ... once at least this many went out


def email_cap(day):
    """Emails allowed on this day, all regions together. 0 = no emails that day."""
    if not EMAIL_ON or day < EMAIL_START or day.weekday() > 4 or (day.month, day.day) in ((1, 1), (12, 25)):
        return 0
    week = (day - EMAIL_START).days // 7
    return EMAIL_WEEKLY_CAP[min(week, len(EMAIL_WEEKLY_CAP) - 1)]


GEMINI_DELAY_SEC = 7          # pause between AI calls (free tier rate limit)

# ---------- Countries and cities (rotated each night) ----------
CITIES = {  # city -> (latitude, longitude) of the centre; search radius below
    "UAE": {"Dubai": (25.2048, 55.2708), "Abu Dhabi": (24.4539, 54.3773), "Sharjah": (25.3463, 55.4209),
            "Ajman": (25.4052, 55.5136), "Ras Al Khaimah": (25.8007, 55.9762), "Al Ain": (24.2075, 55.7447),
            "Dubai Marina": (25.0805, 55.1403), "Fujairah": (25.1288, 56.3265), "Umm Al Quwain": (25.5647, 55.5552)},
    "UK": {"London": (51.5074, -0.1278), "Manchester": (53.4808, -2.2426), "Birmingham": (52.4862, -1.8904),
           "Leeds": (53.8008, -1.5491), "Bristol": (51.4545, -2.5879), "Glasgow": (55.8642, -4.2518),
           "Liverpool": (53.4084, -2.9916), "Edinburgh": (55.9533, -3.1883)},
    "US": {"New York": (40.7128, -74.0060), "Los Angeles": (34.0522, -118.2437), "Houston": (29.7604, -95.3698),
           "Dallas": (32.7767, -96.7970), "Miami": (25.7617, -80.1918), "Chicago": (41.8781, -87.6298),
           "Phoenix": (33.4484, -112.0740), "Atlanta": (33.7490, -84.3880), "San Diego": (32.7157, -117.1611),
           "Austin": (30.2672, -97.7431), "Denver": (39.7392, -104.9903), "Seattle": (47.6062, -122.3321),
           "Charlotte": (35.2271, -80.8431), "Tampa": (27.9506, -82.4572),
           # 25 Dec 2026: every business in the 14 cities above had been checked, so the 23 Dec search found nobody
           "Philadelphia": (39.9526, -75.1652), "Boston": (42.3601, -71.0589), "Washington": (38.9072, -77.0369),
           "San Francisco": (37.7749, -122.4194), "San Jose": (37.3382, -121.8863), "Portland": (45.5152, -122.6784),
           "Las Vegas": (36.1699, -115.1398), "Nashville": (36.1627, -86.7816), "Orlando": (28.5384, -81.3789),
           "Minneapolis": (44.9778, -93.2650), "San Antonio": (29.4241, -98.4936), "Raleigh": (35.7796, -78.6382),
           "Salt Lake City": (40.7608, -111.8910), "Sacramento": (38.5816, -121.4944),
           "Columbus": (39.9612, -82.9988), "Kansas City": (39.0997, -94.5786)},
    "Canada": {"Toronto": (43.6532, -79.3832), "Vancouver": (49.2827, -123.1207), "Calgary": (51.0447, -114.0719),
               "Ottawa": (45.4215, -75.6972), "Edmonton": (53.5461, -113.4938), "Mississauga": (43.5890, -79.6441)},
    "Australia": {"Sydney": (-33.8688, 151.2093), "Melbourne": (-37.8136, 144.9631), "Brisbane": (-27.4698, 153.0251),
                  "Perth": (-31.9505, 115.8605), "Adelaide": (-34.9285, 138.6007), "Gold Coast": (-28.0167, 153.4000),
                  # 25 Dec 2026: the 6 cities above had run dry too
                  "Canberra": (-35.2809, 149.1300), "Newcastle": (-32.9283, 151.7817),
                  "Sunshine Coast": (-26.6500, 153.0667), "Geelong": (-38.1499, 144.3617),
                  "Wollongong": (-34.4278, 150.8931), "Hobart": (-42.8821, 147.3272),
                  "Cairns": (-16.9186, 145.7781), "Townsville": (-19.2590, 146.8169)},
}
SEARCH_RADIUS_M = 20000

# Regional send runs -> which countries they email (each fires at that region's morning)
REGIONS = {
    "australia": ["Australia"],
    "uae": ["UAE"],
    "uk": ["UK"],
    "na": ["US", "Canada"],      # US is searched; Canada leads already queued still get sent
}
SEARCH_COUNTRIES = {"australia": ["Australia"], "uae": ["UAE"], "uk": ["UK"], "na": ["US"]}
REGION_TZ = {"australia": "Australia/Sydney", "uae": "Asia/Dubai", "uk": "Europe/London",
             "na": "America/New_York"}
WIDE_RADIUS_M = 40000         # second pass for a region whose cities ran dry

# ---------- Niches: OpenStreetMap tags -> Notion niche ----------
OSM_TAGS = [
    ("office", "architect", "Architecture"),
    ("office", "interior_design", "Interior Design"),
    ("shop", "interior_decoration", "Interior Design"),
    ("craft", "interior_decorator", "Interior Design"),
    ("shop", "kitchen", "Kitchen & Bath"),
    ("shop", "bathroom_furnishing", "Kitchen & Bath"),
    ("shop", "tiles", "Kitchen & Bath"),
    ("craft", "builder", "Remodeling"),
    ("office", "estate_agent", "Real Estate"),
    ("shop", "estate_agent", "Real Estate"),
]

# Extra map categories searched only in these countries (UAE ran dry on the main list, Nov 2026)
EXTRA_OSM_TAGS = {
    "UAE": [
        ("shop", "furniture", "Interior Design"),
        ("shop", "curtain", "Interior Design"),
        ("shop", "lighting", "Interior Design"),
        ("craft", "carpenter", "Interior Design"),
        ("office", "construction_company", "Remodeling"),
        ("craft", "tiler", "Kitchen & Bath"),
        ("office", "property_management", "Real Estate"),
    ],
}
# Free web search source (29 Nov 2026). OpenStreetMap only lists ~95 UAE businesses in our niches with a
# website, and every one of them was already checked by 25 Nov, so UAE found 0-1 new leads a night. For these
# countries each city is ALSO searched on Google (through the free Gemini API, Google Search grounding).
# Results are visited and qualified exactly like map results. Search terms rotate nightly, WEB_SEARCH_PER_CITY
# of them per city. Format: country -> [(what to search for, Notion niche), ...]
WEB_SEARCH = {
    "UAE": [
        ("interior design studio", "Interior Design"),
        ("interior fit-out company", "Interior Design"),
        ("villa renovation company", "Remodeling"),
        ("kitchen design showroom", "Kitchen & Bath"),
        ("architecture firm", "Architecture"),
        ("real estate brokerage", "Real Estate"),
        ("joinery and custom furniture company", "Interior Design"),
        ("bathroom design and tiles showroom", "Kitchen & Bath"),
        ("landscape design and swimming pool company", "Remodeling"),
        ("luxury real estate agency", "Real Estate"),
        ("residential interior designer", "Interior Design"),
        ("home renovation contractor", "Remodeling"),
    ],
}
# Dedicated directories, checked BEFORE the map: UAE Yellow Pages (29 Nov 2026), UK Thomson Local and
# Australia True Local (30 Nov 2026). Format: country -> [(category slug, Notion niche), ...]; see directory.py.
# Results pages read per category per city per night (1 Dec 2026: UK/AU need ~20 WhatsApp leads a day each while
# the email warm-up holds emails to ~3 a day, and one page gave only 2-9 WhatsApp leads a night). The wide second
# pass reads the next pages. Pages rotate over 1-DIRECTORY_MAX_PAGE so each night reads different names.
DIRECTORY_PAGES = {"UAE": 3, "UK": 3, "Australia": 3}
DIRECTORY_DELAY_SEC = 4        # pause between directory pages (a 1 s pace got Yellow Pages UAE to refuse us)
DIRECTORY_MAX_PAGE = 30       # 4 Dec 2026: was 10; continuation rounds read further pages
DIRECTORY_CATEGORIES = {
    # 4 Dec 2026: Yellow Pages UAE has 6-15 result pages per category in Dubai (probe), but only page 1 was
    # ever read, so every night re-checked the same ~170 businesses. Now pages rotate like UK/AU, listings
    # without a website but with a 05x mobile count, and more categories are read ("real-estate" was a dead slug).
    "UAE": [
        ("interior-decorators-and-designers", "Interior Design"),
        ("interior-designers-and-consultants", "Interior Design"),
        ("interior-fitouts", "Interior Design"),
        ("fitout-contractors", "Interior Design"),
        ("fitout-company", "Interior Design"),
        ("interior-company", "Interior Design"),
        ("carpenters-and-joiners", "Interior Design"),
        ("kitchen-cabinets", "Kitchen & Bath"),
        ("kitchens", "Kitchen & Bath"),
        ("villa-renovation", "Remodeling"),
        ("villa-renovation-dubai", "Remodeling"),
        ("landscaping", "Remodeling"),
        ("architects", "Architecture"),
        ("real-estate-broker", "Real Estate"),
    ],
    # 30 Nov 2026: Thomson Local, thomsonlocal.com/search/<slug>/<city>
    "UK": [
        ("interior-designers", "Interior Design"),
        ("kitchen-planners-and-furnishers", "Kitchen & Bath"),
        ("bathroom-design-and-installation", "Kitchen & Bath"),
        ("architects", "Architecture"),
        ("builders", "Remodeling"),
        ("estate-agents", "Real Estate"),
    ],
    # 30 Nov 2026: True Local, truelocal.com.au/find/<slug>/<city>-<state>
    "Australia": [
        ("interior-designers", "Interior Design"),
        ("kitchen-renovations", "Kitchen & Bath"),
        ("bathroom-renovations", "Kitchen & Bath"),
        ("architects", "Architecture"),
        ("home-renovations", "Remodeling"),
        ("real-estate-agents", "Real Estate"),
    ],
}
# "web" (Gemini Google Search) is OFF: the free Gemini key returns HTTP 429 for search grounding (29 Nov test),
# and each failed search cost ~2 min. Add "web" back only with a key that has search quota.
SOURCES = [s.strip() for s in (os.environ.get("FIND_SOURCES") or "directory,map").split(",") if s.strip()]
WEB_SEARCH_PER_CITY = 3        # search terms per city per night (each is one free Gemini call)
WEB_SEARCH_RESULTS = 15        # businesses asked for per search

# Generic "office=company" listings kept only when the name says what they do (UAE fit-out firms list like this)
COMPANY_NAME_NICHES = {
    # "UAE": [(r"fit[\s-]?out|interior|decor|joinery", "Interior Design"), ...]
    # Turned off 27 Nov 2026: the name-regex search over every office=company was too slow on the free
    # Overpass servers and stalled the 26 Nov night run. Format: country -> [(regex, niche), ...]
}
# Mobile numbers that count as WhatsApp, even with no wa.me link. Each pattern captures the national mobile
# number without its leading 0 (UAE 5XXXXXXXX, UK 7XXXXXXXXX, AU 4XXXXXXXX); the country code is added after.
# UAE since 25 Nov 2026. UK + Australia added 30 Nov 2026 (Azeem: "outreach using WhatsApp to everyone"):
# a UK 07... or AU 04... mobile on the website or directory listing now sends the lead to the WhatsApp queue,
# and email stays the fallback when there is no mobile or the number is not on WhatsApp.
MOBILE_AS_WHATSAPP = {
    "UAE": r"(?<!\d)(?:\+|00)?971[\s.-]?\(?0?\)?[\s.-]?(5[024568])[\s.-]?(\d{3})[\s.-]?(\d{4})|\b0(5[024568])[\s.-]?(\d{3})[\s.-]?(\d{4})\b",
    "UK": r"(?<!\d)(?:\+|00)44[\s.-]?\(?0?\)?[\s.-]?(7\d{3})[\s.-]?(\d{3})[\s.-]?(\d{3})(?!\d)|\b0(7\d{3})[\s.-]?(\d{3})[\s.-]?(\d{3})\b",
    # 4 Dec 2026 (Azeem: 25 WhatsApp leads a night from the US too): US/Canada mobiles can't be told from office
    # lines by the number, so ANY listed US/Canada business number (not toll-free) is kept as a WhatsApp
    # candidate. The laptop sender checks each one on WhatsApp Web before sending and marks the ones that aren't
    # on WhatsApp "Not on WhatsApp" (nothing is sent to them). Leads get "WhatsApp unverified" in Fit notes.
    "US": r"(?<![\d-])(?:\+?1[\s.-]?)?\(?([2-9]\d{2})\)?[\s.-]([2-9]\d{2})[\s.-](\d{4})(?![\d-])|tel:\+?1?([2-9]\d{2})([2-9]\d{2})(\d{4})(?!\d)",
    "Canada": r"(?<![\d-])(?:\+?1[\s.-]?)?\(?([2-9]\d{2})\)?[\s.-]([2-9]\d{2})[\s.-](\d{4})(?![\d-])|tel:\+?1?([2-9]\d{2})([2-9]\d{2})(\d{4})(?!\d)",
    "Australia": r"(?<!\d)(?:\+|00)61[\s.-]?\(?0?\)?[\s.-]?(4\d{2})[\s.-]?(\d{3})[\s.-]?(\d{3})(?!\d)|\b0(4\d{2})[\s.-]?(\d{3})[\s.-]?(\d{3})\b",
}
UNVERIFIED_WHATSAPP = {"US", "Canada"}   # numbers that may not be on WhatsApp: the sender checks them first
CONTACT_PATHS_EXTRA = {"UAE": ["/en", "/en/contact", "/en/contact-us"]}   # many UAE sites are bilingual
THIN_CHARS = {"UAE": 120}   # site text needed to judge fit (default 200); UAE sites are often image-heavy

NICHE_WORD = {
    "Architecture": "architecture",
    "Interior Design": "interior design",
    "Kitchen & Bath": "kitchen and bath",
    "Remodeling": "remodeling",
    "Real Estate": "real estate",
}

# ---------- Messages ----------
OPT_OUT = "Not relevant? Just reply 'no' and I won't follow up."

# 28 Dec 2026: tested in a Gmail inbox that never marked us "Not spam". The 29 Nov email (four paragraphs, "I run
# Monetize Studio. We turn finished projects into...") and a longer rewrite both landed in SPAM. The same sender with
# this short shape landed in the INBOX. Keep it short: what we saw, what we do, one question. Before changing the
# wording, send it to a test inbox first (Actions > Send test lead email).
# One pitch for every new lead (Azeem, 28 Dec 2026), the same as the foreign WhatsApp message: the videos a brand's
# ads leave out, and why they matter (trust). The brand is named at least twice, so someone who has left can say so.
# Only real past work is claimed: kitchen design brands. English only, Dubai too. Keep it this short: longer versions
# landed in Gmail spam. Show Azeem any new wording, and test it with test_lead.yml, before it goes to leads.
VIDEO_TYPES = {
    "design": "people talking on camera, tips for clients, behind the scenes",
    "realestate": "people talking on camera, tips for buyers, behind the scenes",
}
EMAIL_SUBJECT = {
    "design": "{company_pos} projects",
    "realestate": "{company_pos} listings",
}
_EMAIL_1 = (
    "Hi {first_name},\n\n{observation}\n\n"
    "I make social media videos. For {company}, I can make the ones ads usually leave out: {video_types}. "
    "They help people trust {company} before they get in touch.\n\n"
    "We have worked with kitchen design brands. Can I send you some of our work?\n\n"
    "{sender}\nMonetize Studio"
)
EMAIL_1 = {"design": _EMAIL_1, "realestate": _EMAIL_1}

# Words of every earlier first email, so queued leads still carrying one get the new copy when they are sent.
OLD_COPY_MARKERS = ("Meta's algorithm now pushes video", "Agents getting the most buyer enquiries right now",
                    "post great work as still photos", "The agents getting the most buyer enquiries in",
                    "I run Monetize Studio. We ", "I can go through how ",
                    "2-minute video audit of", "Would a 2-minute audit of how")
# What a "yes" to the audit gets. False (Azeem, 29 Nov evening): a reply booking a 15-minute call where our
# business representative presents the audit (their socials, website, how we can help double their sales).
# True: the PDF audit is attached instead (pipeline/audit.make).
AUDIT_AS_PDF = False

EMAIL_2 = ("Hi {first_name}, did my note about {company} reach you? Just reply \"yes\" and I'll send you some of our "
           "videos, so you can see what we could make for {company}.\n\n{sender}")
EMAIL_3 = ("Hi {first_name}, one more thought on {company}. People like to see who they will be dealing with before they "
           "get in touch, and a short video of your team shows them that. Want to see some of our videos first? Just reply "
           "\"yes\".\n\n{sender}")
EMAIL_4 = ("Hi {first_name}, last note from me about {company}. If videos aren't a priority right now, no problem at all. "
           "If that changes for {company}, I'm a reply away.\n\n{sender}")

# 4 Dec 2026 (Azeem's personal number for now): short, human, ends with a question that makes "no" easy.
# Keep in sync with FIRST in sender/wa_sender.py.
WHATSAPP_1 = ("Hi {first_name}, Azeem here from Monetize Studio. {observation} We help {niche} businesses get "
              "more enquiries with project videos and Meta ads. Would a quick audit of how {company} could win "
              "more enquiries be useful, or is it not a priority right now?")
# Opt-out (30 Nov): people who block or report a cold message get a number banned; the "not a priority" question is the easy out.

# Touch number -> days after the previous email: day 3, day 7 and day 14 (Azeem, 28 Dec 2026: three follow-ups, then an
# email lead can be forgotten. WhatsApp leads never are: they are kept for later offers).
FOLLOWUP_GAP_DAYS = {2: 3, 3: 4, 4: 7}
DROP_AFTER_DAYS = 7                   # no reply this many days after the last follow-up: Status Dead


def region_today(region):
    """Today's date in that region's own time zone, so late or repeated runs count the same day."""
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime.now(ZoneInfo(REGION_TZ[region])).date()


def region_of(country):
    return next((r for r, cs in REGIONS.items() if country in cs), None)
