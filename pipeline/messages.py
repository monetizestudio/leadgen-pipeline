"""Fill the message templates for one lead."""
import re

from . import config


def display_name(name):
    """English-only name for an English email: 'Alrasikhoon Real Estate الراسخون للعقارات' -> 'Alrasikhoon Real Estate'."""
    name = (name or "").strip()
    latin = re.sub(r"\s+", " ", re.sub(r"[^\x00-\u024f]+", " ", name)).strip(" -|,")
    return latin if re.search(r"[A-Za-z]", latin) else name


def possessive(name):
    """CLAMROC Constructions -> CLAMROC Constructions' (not Constructions's)."""
    name = (name or "").strip()
    return name + ("'" if name.lower().endswith("s") else "'s")


def kind(niche):
    return "realestate" if niche == "Real Estate" else "design"


def fields(company, first_name, niche, city, observation):
    company = display_name(company)
    return {
        "company": company,
        "company_pos": possessive(company),
        "first_name": first_name or "there",
        "niche": config.NICHE_WORD.get(niche, "design"),
        "audience": config.AUDIENCE.get(niche, "design studios"),
        "city": city,
        "observation": re.sub(r"\s*https?://\S+", "", observation or "").strip(),   # first emails carry no links
        "sender": config.SENDER_NAME,
    }


def first_email(f, niche):
    k = kind(niche)
    subject = config.EMAIL_SUBJECT[k].format(**f)
    body = config.EMAIL_1[k].format(**f)
    return subject, body


def followup_email(f, touch):
    tpl = config.EMAIL_2 if touch == 2 else config.EMAIL_3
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
