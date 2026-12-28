"""Fill the message templates for one lead."""
import re

from . import config


def display_name(name):
    """English-only name for an English email: 'Alrasikhoon Real Estate الراسخون للعقارات' -> 'Alrasikhoon Real Estate'."""
    name = (name or "").strip()
    latin = re.sub(r"\s+", " ", re.sub(r"[^\x00-\u024f]+", " ", name)).strip(" -|,")
    return latin if re.search(r"[A-Za-z]", latin) else name


def brand(name):
    """The name a person would use: no "Pty Ltd" or "LLC", and no shouting (MAZZANNA TILES -> Mazzanna Tiles)."""
    name = display_name(name)
    name = re.sub(r"[,\s]+(Pty\.?\s+Ltd|Ltd|Limited|LLC|L\.L\.C|Inc)\.?$", "", name, flags=re.I) or name
    if name.isupper() and " " in name:
        name = " ".join(w.capitalize() if len(w) > 3 else w for w in name.split())
    return name


SALES_WORDS = re.compile(r"cinematic|video (content|tours?|campaign|could|would)|walkthrough video|meta ads|on meta\b|"
                         r"visual material|social media", re.I)


def clean_observation(text):
    """A personal line without a link or a sales pitch at its end ("..., which would suit cinematic video on Meta ads").
    "" if nothing usable is left."""
    text = re.sub(r"\s*https?://\S+", "", text or "").strip()
    pitch = list(SALES_WORDS.finditer(text))
    if not pitch:
        return text
    kept = text[:max(text.rfind(",", 0, pitch[-1].start()), 0)].strip()
    if len(kept.split()) < 5 or kept.startswith("Since ") or SALES_WORDS.search(kept):
        return ""
    return kept + "."


def possessive(name):
    """CLAMROC Constructions -> CLAMROC Constructions' (not Constructions's)."""
    name = (name or "").strip()
    return name + ("'" if name.lower().endswith("s") else "'s")


def kind(niche):
    return "realestate" if niche == "Real Estate" else "design"


def fields(company, first_name, niche, city, observation):
    company = brand(company)
    return {
        "company": company,
        "company_pos": possessive(company),
        "first_name": first_name or "there",
        "niche": config.NICHE_WORD.get(niche, "design"),
        "video_types": config.VIDEO_TYPES[kind(niche)],
        "city": city,
        "observation": clean_observation(observation),   # first emails carry no links
        "sender": config.SENDER_NAME,
    }


def first_email(f, niche):
    k = kind(niche)
    subject = config.EMAIL_SUBJECT[k].format(**f)
    body = re.sub(r"\n{3,}", "\n\n", config.EMAIL_1[k].format(**f))
    return subject, body


def followup_email(f, touch):
    tpl = {2: config.EMAIL_2, 3: config.EMAIL_3, 4: config.EMAIL_4}[touch]
    return tpl.format(**f)


def whatsapp(f):
    return config.WHATSAPP_1.format(**f)


def footer():
    return f"\n\n--\n{config.OPT_OUT}\n{config.SENDER_ADDRESS}"


def refresh_first(subject, body, company, first_name, niche, city):
    """A queued lead written with an earlier first email gets the current subject and body at send time.
    Its personal line (paragraph 2) is kept. Anything else (new copy, hand-edited text) is left alone."""
    subject, body = subject or "", body or ""
    old_body = any(m in body for m in config.OLD_COPY_MARKERS)
    if not old_body and not subject.lower().startswith("quick idea for"):
        return subject, body
    observation = observation_of(body) if old_body else ""
    new_subject, new_body = first_email(fields(company, first_name, niche, city, observation), niche)
    new_body = re.sub(r"\n{3,}", "\n\n", new_body)
    return new_subject, (new_body if old_body else body)


def from_whatsapp(message):
    """The personal line inside a queued WhatsApp message (config.WHATSAPP_1), or "" if it has another shape."""
    m = re.search(r"Monetize Studio\.\s+(.+?)\s+We help ", message or "", re.S)
    return m.group(1).strip() if m else ""


def observation_of(email_body):
    """The personal line of a first email: always its second paragraph."""
    paras = (email_body or "").split("\n\n")
    return paras[1] if len(paras) > 2 and paras[0].startswith("Hi ") else ""
