"""Offline checks for the monthly scorecard."""
import datetime as dt

from pipeline import scorecard as sc


def test_scorecard_counts_per_source_and_both_sides():
    leads = [
        {"Channel": "WhatsApp", "Source": "", "Status": "Contacted", "Date contacted": "2027-01-05"},
        {"Channel": "WhatsApp", "Source": "", "Status": "Replied", "Date contacted": "2027-01-05",
         "Date replied": "2027-01-10", "Touches": 2, "Business": "Arc"},
        {"Channel": "WhatsApp", "Source": "Excel", "Status": "Meeting", "Date contacted": "2027-01-06",
         "Date replied": "2027-01-06", "Touches": 1, "Meeting date": "2027-01-09"},
        {"Channel": "WhatsApp", "Source": "Referral", "Status": "Dead", "Date contacted": "2026-12-28",
         "Last touch": "2027-01-11"},
        {"Channel": "Email", "Source": "", "Status": "Contacted", "Date contacted": "2027-01-05"},
    ]
    linkedin = [{"Date": "2027-01-03", "Status": "Accepted", "WhatsApp": "+44"},
                {"Date": "2027-01-04", "Status": "Sent"}, {"Date": "2026-12-30", "Status": "Accepted"}]
    runs = [{"Channel": "WhatsApp", "Date": "2027-01-05", "Done": 20},
            {"Channel": "LinkedIn", "Date": "2027-01-05", "Result": "Done"},
            {"Channel": "LinkedIn", "Date": "2027-01-06", "Result": "Failed"}]
    start, end = sc.month_bounds("2027-01")
    out = sc.summarize(leads, linkedin, runs, start, end, dt.date(2027, 2, 1))
    assert out.startswith("WhatsApp: 3 first messages, 2 replies (67%), 1 meetings booked.")
    assert "- Scraped: sent 2, replies 1 (50%) [after FU1 1], meetings 0, dead 0" in out
    assert "- Excel: sent 1, replies 1 (100%) [after 1st 1], meetings 1" in out
    assert "Referral" in out and "dead 1" in out
    assert "LinkedIn: 2 invites, 1 accepted (50%), 1 shared a WhatsApp number." in out
    assert "sender ran 1/26 send days, LinkedIn ran 1 days, failed runs 1" in out
    assert "Replies still marked Replied after 3+ days: 1 (Arc)" in out


def test_month_bounds_and_send_days():
    assert sc.month_bounds("2026-12") == (dt.date(2026, 12, 1), dt.date(2027, 1, 1))
    assert sc.send_days(dt.date(2026, 12, 1), dt.date(2027, 1, 1)) == 10     # 21-31 Dec minus Sunday 27th
