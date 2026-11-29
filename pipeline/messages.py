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
