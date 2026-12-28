"""Send the next outreach email to a TEST lead, exactly as a real lead gets it, without counting it.

The first run sends the first email; running it again on the same lead sends the three follow-ups, one per run, in the same thread.

A test lead is a normal Leads row whose "Fit notes" starts with "TEST LEAD". It gets the same sender, subject,
body and footer as a real first email, and from then on the normal reply check handles its replies (audit,
booking link, nudges). It never gets an "Outreach day", so it is not counted in any region's daily 25.

Usage: python -m pipeline.test_lead <notion page id>
"""
import sys

from . import config, messages, notion, send


def run(page_id):
    page = notion.get_page(page_id)
    if not (notion.read(page, "Fit notes") or "").startswith("TEST LEAD"):
        raise SystemExit("Refusing: this page is not marked TEST LEAD in Fit notes.")
    to = page["properties"]["Email"]["email"]
    touch = send._touches(page) + 1
    if touch > 4:
        raise SystemExit("This test lead already had all four emails.")
    if touch > 1:
        return follow_up(page, to, touch)
    mailer = send.Mailer()
    try:
        subject, body = messages.refresh_first(
            notion.read(page, "Subject"), notion.read(page, "Message"), notion.read(page, "Business"),
            notion.read(page, "First name"), notion.read(page, "Niche"), notion.read(page, "City"))
        mailer.send(to, subject, body)
    finally:
        mailer.close()
    today = config.region_today(config.region_of(notion.read(page, "Country")) or "uk")
    notion.update_page(page["id"], {"Status": notion.select("Contacted"), "Touches": {"number": 1},
                                    "Subject": notion.text(subject), "Message": notion.text(body),
                                    "Date contacted": notion.date(today), "Last touch": notion.date(today)})
    print("Test email sent")   # the logs are public: never print an address


def follow_up(page, to, touch):
    subject = notion.read(page, "Subject")
    sent_mail, mailer = send.SentFolder(), send.Mailer()
    try:
        first_id = sent_mail.first_message_id(to, subject)
        mailer.send(to, ("Re: " + subject) if first_id else subject,
                    messages.followup_email(send._fields(page), touch), first_id)
    finally:
        mailer.close()
        sent_mail.close()
    today = config.region_today(config.region_of(notion.read(page, "Country")) or "uk")
    notion.update_page(page["id"], {"Touches": {"number": touch}, "Last touch": notion.date(today)})
    print(f"Test follow-up {touch} sent, {'same thread' if first_id else 'NOT threaded'}")


if __name__ == "__main__":
    run(sys.argv[1])
