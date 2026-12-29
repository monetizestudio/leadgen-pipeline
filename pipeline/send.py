"""Regional email run: first emails to queued email leads, plus follow-ups on day 3, 7 and 14.

All regions together stay under config.email_cap(day). Every start counts what already went out that day, so a
late or repeated start only fills what is left. Runs in the order of config.EMAIL_ORDER: places one region can't
use move on to the next.

Email is the second choice (Azeem, 28 Dec 2026). Before a first email the business's site is searched for a
WhatsApp number once more: if there is one, the lead moves to the WhatsApp queue. A WhatsApp lead whose number is
not on WhatsApp moves to email. Nobody who said no, bounced, replied or is on the WhatsApp list gets an email.

GitHub starts scheduled runs up to 11 hours late and skips many, so an automatic start isn't tied to a region: it
serves every region that is open right now, then waits for the next one to open (config.SEND_WAIT_HOURS).

Usage:  python -m pipeline.send --region auto       (what the schedule runs)
        python -m pipeline.send --region uae        (regions: australia, uae, uk, na)
        python -m pipeline.send --region uk --max 2  (test: send at most 2 new emails)
The GitHub logs are public: print counts only, never a name or an address.
"""
import argparse
import datetime as dt
import html
import imaplib
import random
import smtplib
import time
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import requests

from . import config, messages, notion, notify, scrape


def build(to, subject, body, in_reply_to=None):
    """One email shaped like a normal Gmail message (deliverability, 29 Nov 2026):
    plain text + a matching simple HTML part (what Gmail itself sends), a List-Unsubscribe header
    (mailto, answered by the reply check as "not interested"), and Gmail's own Message-ID (we no longer
    invent one). A follow-up is a real reply in the same thread (In-Reply-To/References), never a bare
    "Re:" on a new thread, which filters treat as a fake reply."""
    text = body + messages.footer()
    msg = EmailMessage()
    msg["From"] = f"{config.SENDER_NAME} <{config.GMAIL_ADDRESS}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg["List-Unsubscribe"] = f"<mailto:{config.GMAIL_ADDRESS}?subject=unsubscribe>"
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(text)
    paras = "".join(f"<div>{html.escape(line) or '<br>'}</div>" for line in text.split("\n"))
    msg.add_alternative(f'<div dir="ltr">{paras}</div>', subtype="html")
    return msg


def _send(smtp, to, subject, body, in_reply_to=None):
    smtp.send_message(build(to, subject, body, in_reply_to))


_mx_cache = {}


def has_mail_server(address):
    """False only when DNS clearly says the domain can't receive email (no MX and no A record).
    Bounces hurt the sender's reputation, so these are skipped. Any DNS trouble -> True (send as before)."""
    domain = address.rsplit("@", 1)[-1].lower()
    if domain in _mx_cache:
        return _mx_cache[domain]
    ok = True
    try:
        for rtype in ("MX", "A"):
            r = requests.get("https://dns.google/resolve", params={"name": domain, "type": rtype}, timeout=10)
            data = r.json()
            if data.get("Status") == 3:          # NXDOMAIN: the domain does not exist
                ok = False
                break
            if any(a.get("type") in (15, 1) for a in data.get("Answer", [])):
                ok = True
                break
            ok = False
    except Exception:
        ok = True
    _mx_cache[domain] = ok
    return ok


class SentFolder:
    """Finds the Message-ID of our first email to a lead in Gmail's Sent Mail, so follow-ups thread."""

    def __init__(self):
        self.box = None

    def first_message_id(self, to, subject):
        try:
            if self.box is None:
                self.box = imaplib.IMAP4_SSL("imap.gmail.com")
                self.box.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
                self.box.select('"[Gmail]/Sent Mail"', readonly=True)
            _, ids = self.box.search(None, "TO", f'"{to}"')
            oldest = None
            for mid in ids[0].split():                     # oldest first: the first email
                _, data = self.box.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID SUBJECT)])")
                head = data[0][1].decode("utf-8", "ignore")
                got = {}
                for line in head.replace("\r\n ", " ").splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        got[k.strip().lower()] = v.strip()
                if got.get("message-id") and not got.get("subject", "").lower().startswith("re:"):
                    if got.get("subject", "").strip() == (subject or "").strip():
                        return got["message-id"]
                    oldest = oldest or got["message-id"]
            return oldest
        except Exception as e:
            print(f"[send] Sent Mail lookup failed ({config.redact(e)[:80]}), follow-up goes unthreaded")
            self.close()
        return None

    def close(self):
        if self.box is not None:
            try:
                self.box.logout()
            except Exception:
                pass
            self.box = None


def _fields(page):
    return messages.fields(notion.read(page, "Business"), notion.read(page, "First name"),
                           notion.read(page, "Niche"), notion.read(page, "City"), "")


GMAIL_LIMIT_SIGNS = ("5.4.5", "sending limit", "quota", "rate limit", "unusual", "suspended",
                     "try again later", "temporarily", "4.7.0")
# Gmail drops an SMTP session that stays open for a long run ("421 4.7.0 Connection expired").
# That is not a limit: log in again and resend. Only pause if Gmail still refuses on a fresh login.
DROPPED_SIGNS = ("connection expired", "try reconnecting", "connection unexpectedly closed",
                 "server not connected", "connection reset", "broken pipe", "timed out")


def is_dropped(err):
    if isinstance(err, (smtplib.SMTPServerDisconnected, ConnectionError, TimeoutError)):
        return True
    return any(sign in str(err).lower() for sign in DROPPED_SIGNS)


def is_limit(err):
    if isinstance(err, smtplib.SMTPAuthenticationError):
        return True             # app password rejected: stop and tell Azeem
    if is_dropped(err):
        return False
    return any(sign in str(err).lower() for sign in GMAIL_LIMIT_SIGNS)


class Mailer:
    """Gmail SMTP that logs in again whenever the connection has gone stale."""

    def __init__(self, connect=None):
        self._connect = connect or self._gmail
        self.smtp = None
        self.reconnects = 0

    @staticmethod
    def _gmail():
        smtp = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60)
        smtp.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
        return smtp

    def _fresh(self):
        self.close()
        self.smtp = self._connect()

    def send(self, to, subject, body, in_reply_to=None):
        if self.smtp is None:
            self._fresh()
        for attempt in range(3):
            try:
                return _send(self.smtp, to, subject, body, in_reply_to)
            except smtplib.SMTPRecipientsRefused:
                raise
            except Exception as e:
                # dropped session, or a 421 that may just be the old session: reconnect and retry
                if attempt == 2 or not (is_dropped(e) or "421" in str(e)):
                    raise
                print(f"[send] connection dropped ({config.redact(e)[:80]}), logging in again")
                self.reconnects += 1
                time.sleep(5 * (attempt + 1))
                self._fresh()

    def close(self):
        if self.smtp is not None:
            try:
                self.smtp.quit()
            except Exception:
                pass
            self.smtp = None


def _touches(page):
    return int(notion.read(page, "Touches") or 0)


def _is_test(page):
    return (notion.read(page, "Fit notes") or "").startswith("TEST LEAD")


def _in_region(page, region):
    return notion.read(page, "Country") in config.REGIONS[region]


def _due(page, touch, today):
    """This follow-up's turn has come, and the last email is recent enough to follow up on."""
    last = notion.read(page, "Last touch")
    if not last:
        return False
    days = (today - dt.date.fromisoformat(last[:10])).days
    return config.FOLLOWUP_GAP_DAYS[touch] <= days <= config.FOLLOWUP_MAX_AGE_DAYS


def sent_today(leads, today):
    """{region: emails sent today}, first emails and follow-ups. Both set Last touch to the region's own date."""
    out = dict.fromkeys(config.REGIONS, 0)
    for p in leads:
        region = config.region_of(notion.read(p, "Country"))
        if (region and notion.read(p, "Channel") == "Email" and _touches(p) and not _is_test(p)
                and (notion.read(p, "Last touch") or "")[:10] == today.isoformat()):
            out[region] += 1
    return out


def day_full(today, cap):
    """Two regions can be sending at the same time (GitHub starts late), so the day's total is read again."""
    rows = notion.query(config.LEADS_DB, {"and": [{"property": "Channel", "select": {"equals": "Email"}},
                                                  {"property": "Last touch", "date": {"equals": today.isoformat()}}]})
    return sum(sent_today(rows, today).values()) >= cap


def allowance(region, cap, sent):
    """Emails this region may still send today. The places left by earlier regions are shared between this region
    and the later ones, so 20 a day is 5, 5, 5, 5, or 5, 0, 8, 7 when the UAE has nobody to email."""
    at = config.EMAIL_ORDER.index(region)
    before = sum(sent[r] for r in config.EMAIL_ORDER[:at])
    left_regions = len(config.EMAIL_ORDER) - at
    share = -(-max(0, cap - before) // left_regions)          # rounded up
    return max(0, min(share - sent[region], cap - sum(sent.values())))


SHARED_HOSTS = ("yellowpages", "facebook.", "instagram.", "linktr.ee", "google.", "wixsite.", "business.site")


def company_keys(page):
    """What identifies the company behind a lead: its email address, and the domain of its email and website."""
    from .replies import FREE_MAIL, _domain
    mail = (notion.read(page, "Email") or "").strip().lower()
    keys = {mail} if mail else set()
    for d in (_domain(mail), _domain(notion.read(page, "Website") or "")):
        if d and d not in FREE_MAIL and not any(h in d for h in SHARED_HOSTS):
            keys.add(d)
    return keys


def off_limits(leads):
    """{company key: lead ids} of everyone a first email must not reach: every lead that isn't itself a waiting
    email lead. That covers WhatsApp leads, people who said no, replied or bounced, and companies already emailed."""
    out = {}
    for p in leads:
        if notion.read(p, "Channel") == "Email" and notion.read(p, "Status") == "Queued":
            continue
        for k in company_keys(p):
            out.setdefault(k, set()).add(p["id"])
    return out


def is_taken(page, taken):
    return any(taken.get(k, set()) - {page["id"]} for k in company_keys(page))


def _score(page):
    return int(notion.read(page, "Fit score") or 0)


def held(page):
    """A top brand without a WhatsApp number: no email until the hand search for a number came back empty."""
    return _score(page) >= config.HAND_SEARCH_SCORE and not config.HAND_SEARCHED.search(notion.read(page, "Fit notes") or "")


def not_on_whatsapp(page):
    """The WhatsApp run found no WhatsApp on this number: Dead without a single message sent (Touches 0)."""
    return (notion.read(page, "Channel") == "WhatsApp" and notion.read(page, "Status") == "Dead"
            and not _touches(page) and bool(_address(page)))


def move_to_email(page):
    line = messages.from_whatsapp(notion.read(page, "Message"))
    if not line:
        return False
    f = {**_fields(page), "observation": line}
    subject, body = messages.first_email(f, notion.read(page, "Niche"))
    props = {"Channel": notion.select("Email"), "Status": notion.select("Queued"), "Touches": {"number": 0},
             "Subject": notion.text(subject), "Message": notion.text(body), "Last touch": {"date": None},
             "Fit notes": notion.text("Number not on WhatsApp, moved to email. " + (notion.read(page, "Fit notes") or ""))}
    notion.update_page(page["id"], props)
    return True


def move_to_whatsapp(page, number):
    f = {**_fields(page), "observation": messages.observation_of(notion.read(page, "Message"))}
    notion.update_page(page["id"], {
        "Channel": notion.select("WhatsApp"), "WhatsApp": {"phone_number": "+" + number},
        "Message": notion.text(messages.whatsapp(f)),
        "Fit notes": notion.text("WhatsApp number found before emailing. " + (notion.read(page, "Fit notes") or ""))})


def bounce_share(leads, today):
    """(first emails sent in the last 7 days, share of them that bounced)."""
    since = (today - dt.timedelta(days=7)).isoformat()
    recent = [p for p in leads if notion.read(p, "Channel") == "Email" and not _is_test(p)
              and (notion.read(p, "Date contacted") or "")[:10] >= since]
    bounced = sum(notion.read(p, "Status") == "Bounced" for p in recent)
    return len(recent), (bounced / len(recent) if recent else 0)


def finished(page, today):
    """An email lead that got all three follow-ups and stayed silent."""
    last = notion.read(page, "Last touch")
    return bool(notion.read(page, "Channel") == "Email" and notion.read(page, "Status") == "Contacted" and _touches(page) >= 4
                and last and not _is_test(page) and (today - dt.date.fromisoformat(last[:10])).days >= config.DROP_AFTER_DAYS)


def plan(region, today, leads):
    """(follow-ups due, email leads waiting) for one region. Best fit first."""
    mine = [p for p in leads if _in_region(p, region) and notion.read(p, "Channel") == "Email" and not _is_test(p)]
    followups = [(p, _touches(p) + 1) for p in mine if notion.read(p, "Status") == "Contacted"
                 and _touches(p) in (1, 2, 3) and _due(p, _touches(p) + 1, today)]
    followups.sort(key=lambda x: notion.read(x[0], "Last touch"))
    queued = [p for p in mine if notion.read(p, "Status") == "Queued" and not held(p)]
    queued.sort(key=lambda p: (-_score(p), notion.read(p, "Date found") or ""))
    return followups, queued


def _address(page):
    clean = scrape.clean_emails([notion.read(page, "Email") or ""])
    return clean[0] if clean else ""


PAUSED = "EMAILS PAUSED"       # the 9 PM report looks for this in the run's notes


def run(region, max_new=None):
    now = dt.datetime.now(ZoneInfo(config.REGION_TZ[region]))
    today, cap = now.date(), config.email_cap(now.date())
    if not cap:
        print(f"{region}: no emails today (email is off, or it is a weekend or holiday)")
        return
    if not config.EMAIL_HOURS[0] <= now.hour < config.EMAIL_HOURS[1]:
        print(f"{region}: {now:%H:%M} there, outside business hours. A later start will do it.")
        return
    leads = notion.query(config.LEADS_DB)
    room = allowance(region, cap, sent_today(leads, today))
    if not room:
        print(f"{region}: today's emails are already sent")
        return
    recent, share = bounce_share(leads, today)
    if (recent >= config.BOUNCE_MIN_SENT and share > config.MAX_BOUNCE_SHARE
            and round(share * recent) >= config.BOUNCE_MIN):
        notion.log_run(f"Send {region} {today}", "Directories send", room, 0, "Failed",
                       f"{PAUSED}: too many bounced ({share:.0%} of {recent} in 7 days). Check the queued addresses.")
        print(f"{region}: paused, too many bounces")
        return

    moved_in = 0
    for page in leads:
        if _in_region(page, region) and not_on_whatsapp(page) and move_to_email(page):
            moved_in += 1                              # goes out from the next run on, as a normal queued lead
    for page in leads:
        if _in_region(page, region) and finished(page, today):
            notion.update_page(page["id"], {"Status": notion.select("Dead")})
    followups, queued = plan(region, today, leads)
    waiting = sum(_in_region(p, region) and notion.read(p, "Channel") == "Email" and not _is_test(p)
                  and notion.read(p, "Status") == "Queued" and held(p) for p in leads)
    taken = off_limits(leads)
    followups = followups[:int(room * config.FOLLOWUP_SHARE)]
    to_email = room - len(followups) if max_new is None else min(max_new, room - len(followups))

    sent_new = sent_fu = skipped = moved_out = 0
    errors, paused, login_refused = [], "", False
    mailer, sent_box = Mailer(), SentFolder()

    def failed(e):
        nonlocal paused, login_refused
        errors.append(config.redact(e)[:100])
        if is_limit(e):
            paused, login_refused = config.redact(e)[:200], isinstance(e, smtplib.SMTPAuthenticationError)

    def pause():
        time.sleep(random.randint(*config.SEND_DELAY_SEC))

    try:
        for page, touch in followups:
            to = _address(page)
            if not to or paused:
                continue
            first_id = sent_box.first_message_id(to, notion.read(page, "Subject"))
            subject = notion.read(page, "Subject")
            subject = ("Re: " + subject) if first_id else subject   # no fake "Re:" without a real thread
            # Notion first, then the email: if Notion fails afterwards nobody can get the same email twice
            notion.update_page(page["id"], {"Touches": {"number": touch}, "Last touch": notion.date(today)})
            try:
                mailer.send(to, subject, messages.followup_email(_fields(page), touch), first_id)
            except Exception as e:  # keep going, one bad address shouldn't stop the run
                failed(e)
                notion.update_page(page["id"], {"Touches": {"number": touch - 1}, "Last touch": notion.date(
                    dt.date.fromisoformat(notion.read(page, "Last touch")[:10]))})
                continue
            sent_fu += 1
            pause()

        for page in queued:
            if paused or sent_new >= to_email or day_full(today, cap):
                break
            to = _address(page)
            if is_taken(page, taken):
                notion.update_page(page["id"], {"Status": notion.select("Dead"), "Reply": notion.text(
                    "Not emailed: we already reached this company another way")})
                skipped += 1
                continue
            if not to or not has_mail_server(to):
                why = "Not a usable email address" if not to else "Email domain has no mail server"
                notion.update_page(page["id"], {"Status": notion.select("Dead"), "Reply": notion.text(why)})
                skipped += 1
                continue
            numbers = [] if _score(page) < config.MIN_WHATSAPP_SCORE else \
                scrape.deep_whatsapp(notion.read(page, "Website") or "", notion.read(page, "Country"))
            if numbers:
                move_to_whatsapp(page, numbers[0])
                moved_out += 1
                continue
            subject, body = messages.refresh_first(
                notion.read(page, "Subject"), notion.read(page, "Message"), notion.read(page, "Business"),
                notion.read(page, "First name"), notion.read(page, "Niche"), notion.read(page, "City"))
            notion.update_page(page["id"], {
                "Email": {"email": to}, "Subject": notion.text(subject), "Message": notion.text(body),
                "Status": notion.select("Contacted"), "Touches": {"number": 1},
                "Date contacted": notion.date(today), "Last touch": notion.date(today),
                "Outreach day": notion.date(today)})
            try:
                mailer.send(to, subject, body)
            except smtplib.SMTPRecipientsRefused:
                notion.update_page(page["id"], {"Status": notion.select("Bounced")})
                skipped += 1
                continue
            except Exception as e:
                failed(e)
                notion.update_page(page["id"], {
                    "Status": notion.select("Queued"), "Touches": {"number": 0}, "Date contacted": {"date": None},
                    "Last touch": {"date": None}, "Outreach day": {"date": None}})
                continue
            for k in company_keys(page):
                taken.setdefault(k, set()).add(page["id"])
            sent_new += 1
            print(f"sent {sent_new}/{to_email}")
            pause()
    finally:
        mailer.close()
        sent_box.close()

    sent = sent_new + sent_fu
    short = max_new is None and not paused and sent_new < to_email
    result = "Failed" if paused else ("Partial" if short or errors else "Done")
    notes = (f"{region.upper()}: {sent_new} first emails, {sent_fu} follow-ups (up to {room} allowed, {cap} a day for "
             f"all regions). Moved to WhatsApp, number found: {moved_out}. Moved from WhatsApp, number not on it: "
             f"{moved_in}. Top brands waiting for the hand search: {waiting}. Skipped: {skipped}. Errors: {len(errors)}. Reconnects: {mailer.reconnects}.")
    if short:
        notes += f" Ran out of {region.upper()} email leads."
    if errors:
        notes += " | " + "; ".join(errors[:3])
    if paused:
        notes = f"{PAUSED}: Gmail refused to send: {paused}. " + notes
    notion.log_run(f"Send {region} {today}", "Directories send", room, sent, result, notes)
    print(f"{region}: {sent_new} first emails, {sent_fu} follow-ups, {len(errors)} errors")
    if login_refused:
        notify.alert("Needs you", "Gmail blocked our emails", "Google refused the password of the outreach Gmail, so "
                     "no emails go out.\nAnswer in the project chat and I'll tell you what to click.")


def next_opening(region, now):
    """When this region's next sending day starts, after now. None if there is none in the coming days."""
    local = now.astimezone(ZoneInfo(config.REGION_TZ[region]))
    for ahead in range(8):
        day = local.date() + dt.timedelta(days=ahead)
        opens = dt.datetime.combine(day, dt.time(config.EMAIL_HOURS[0]), ZoneInfo(config.REGION_TZ[region]))
        if opens > now and config.email_cap(day):
            return opens
    return None


def _utc_now():
    return dt.datetime.now(dt.timezone.utc)


def auto():
    """Email every region that is open now, once, and then each one that opens within SEND_WAIT_HOURS."""
    stop, served = _utc_now() + dt.timedelta(hours=config.SEND_WAIT_HOURS), set()
    while True:
        for region in config.EMAIL_ORDER:
            local = _utc_now().astimezone(ZoneInfo(config.REGION_TZ[region]))
            if (region not in served and config.email_cap(local.date())
                    and config.EMAIL_HOURS[0] <= local.hour < config.EMAIL_HOURS[1]):
                served.add(region)
                run(region)
        coming = [t for r in config.EMAIL_ORDER if r not in served and (t := next_opening(r, _utc_now()))]
        if not coming or min(coming) > stop:
            print("No other region opens soon. The next start goes on from here.")
            return
        print(f"Waiting for the next region to open at {min(coming).astimezone(dt.timezone.utc):%H:%M} UTC", flush=True)
        time.sleep(max(0, (min(coming) - _utc_now()).total_seconds()) + 30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", required=True, choices=["auto", *config.REGIONS])
    ap.add_argument("--max", type=int, default=None, help="test: at most this many new emails this run")
    args = ap.parse_args()
    auto() if args.region == "auto" else run(args.region, args.max)


if __name__ == "__main__":
    main()
