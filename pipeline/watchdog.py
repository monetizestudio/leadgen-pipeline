"""Sender watchdog (22 Dec 2026, Azeem: "what control do we have if something goes wrong?").

Runs hourly in GitHub Actions (no Claude). Reads the Notion control panel "WhatsApp Sender Control"
(Lead Gen HQ), where the laptop sender writes a Heartbeat every 5 minutes. If the Heartbeat is older than
STALE_MIN, the sender is not running (laptop off or asleep, internet down, sender stopped or crashed) and
Azeem's phone gets a loud ping. To avoid a ping every hour all day, it pings for the first few hours of an
outage and then once a day at 9 AM Karachi time until it is fixed. Nothing is pinged at night, or when the
panel says "Stopped by you" (stop_sender.bat was used on purpose).
"""
import datetime as dt
from zoneinfo import ZoneInfo

from . import notify, notion

CONTROL_DB = "43e3ff41f39f81799133eccfa6bb9074"
HOME_TZ = ZoneInfo("Asia/Karachi")
STALE_MIN = 45                 # Heartbeat older than this = not running
LOUD_FOR_HOURS = 4             # hourly pings for the first hours of an outage...
DAILY_HOUR = 9                 # ...then one reminder a day at this hour (Karachi)
AWAKE_HOURS = (9, 23)          # never ping outside 9:00-22:59 Karachi


def decide(heartbeat, state, now):
    """Return the ping text, or "" for no ping. heartbeat: ISO string or ""; now: aware datetime."""
    local = now.astimezone(HOME_TZ)
    if not (AWAKE_HOURS[0] <= local.hour < AWAKE_HOURS[1]) or state == "Stopped by you":
        return ""
    if not heartbeat:
        return ("The WhatsApp sender has never checked in to the Notion control panel. Start it on the laptop "
                "(run_hidden.vbs) so messages go out.") if local.hour == DAILY_HOUR else ""
    beat = dt.datetime.fromisoformat(heartbeat)
    if beat.tzinfo is None:
        beat = beat.replace(tzinfo=HOME_TZ)
    age = now - beat
    if age < dt.timedelta(minutes=STALE_MIN):
        return ""
    if age >= dt.timedelta(hours=LOUD_FOR_HOURS) and local.hour != DAILY_HOUR:
        return ""
    hours, mins = divmod(int(age.total_seconds() // 60), 60)
    ago = f"{hours} h {mins} min" if hours else f"{mins} min"
    return (f"The WhatsApp sender on the laptop last checked in {ago} ago ({beat.astimezone(HOME_TZ):%d %b %H:%M}). "
            "No messages are going out. Check the laptop is on, awake and online, then double-click "
            "run_hidden.vbs in the sender folder (or restart the laptop). Last state: " + (state or "unknown") + ".")


def main():
    rows = notion.query(CONTROL_DB)
    if not rows:
        print("control panel row missing")
        return
    heartbeat = notion.read(rows[0], "Heartbeat") or ""
    state = notion.read(rows[0], "State") or ""
    msg = decide(heartbeat, state, dt.datetime.now(dt.timezone.utc))
    print(f"heartbeat={heartbeat!r} state={state!r} -> {'PING' if msg else 'ok'}")
    if msg:
        notify.action("WhatsApp sender is not running", msg)


if __name__ == "__main__":
    main()
