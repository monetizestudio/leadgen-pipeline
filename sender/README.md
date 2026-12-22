# WhatsApp lead sender (runs on Azeem's laptop)

Sends every WhatsApp message for Monetize Studio's lead gen from the **business number +92 309 9222667**
through WhatsApp Web. Fully automatic once started and uses **no Claude tokens**. Plan v2, 21 Dec 2026, runs
until the end of June 2027.

## What it sends
All leads live in the Notion **Leads** database (Channel = WhatsApp). Seven sources:

| Source (Notion) | Who | What they get |
|---|---|---|
| empty / Scraped | UAE, UK, US, Australia businesses from the nightly GitHub search | first message + 3 follow-ups |
| Excel | Azeem's existing leads (Claude imports them) | first message + 3 follow-ups |
| Referral | the 284 referral contacts (Claude imports and sorts them) | first message + 3 follow-ups |
| LinkedIn | people who shared their number on LinkedIn | first message straight away (not capped) + 3 follow-ups |
| Status "Past client" | past project clients | one offer a month (offers.json), nothing else |

- **Warm-up ramp:** 20 new first messages a day in week 1, 35 in week 2, then 50 a day (all regions together).
- **Two batches a day per region** in the recipient's own time: batch 1 from 10:30 (half the day's share),
  batch 2 from 13:30 (the rest), so there's a 2-3 hour break. Countries come from the phone number, so UK numbers
  go out in UK hours, Pakistani numbers in Pakistan hours. Excel leads go first, then referrals, then scraped.
- **Follow-ups:** day 2, day 5 and day 10 after the first message (10 AM-6 PM their time). No reply by day 14 =
  Status **Dead**. One message per lead per day at most.
- **Any real reply stops everything for that lead:** Status **Replied** in Notion and a loud phone ping. You take
  over from there. WhatsApp Business "thanks for contacting us" greetings don't count. Old chat history (an Excel
  lead you talked to months ago) doesn't count either, only messages after our first one.
- **Gap:** 1 min 30 s plus a random 0-30 s between two messages, never faster. Monday-Saturday only.
- **Safety:** at most 4 x today's ramp messages a day (80 / 140 / 200). 5 failed sends in a row = it pauses
  itself for 6 hours and pings you (WhatsApp may be warning the number).
- Numbers that aren't on WhatsApp get nothing (Status Bounced, "Not on WhatsApp").
- Pings: started, every reply (loud), daily summary with how many leads are still queued per country
  (loud if empty), logged out (loud), crash (loud), self-pause (loud).

## Tracking (for the 4-month review)
- Each reply writes **Date replied** on the lead; Touches at that moment shows which message got the reply.
- Just after midnight it writes a **Daily Runs** row "WhatsApp daily YYYY-MM-DD" (new messages per source,
  follow-ups, offers, replies per source and per message, dead, not on WhatsApp, failed, queue left).
- On the 1st of each month GitHub writes "Monthly scorecard YYYY-MM" (workflow scorecard.yml), for that month
  and the running total since 21 Dec 2026.
- Azeem's part: when a lead books, set Status **Meeting** and fill **Meeting date**. Move replies you've worked to
  Interested / Later / Not interested so the scorecard can tell handled replies from forgotten ones.

## Control panel (Notion > Lead Gen HQ > WhatsApp Sender Control)
One row both Azeem and Claude can change from anywhere, including the Notion phone app:
- **Switch**: Run = send as planned. Pause = nothing goes out (replies are still watched). Read every 2 minutes,
  takes effect within about 2-5 minutes.
- **New per day**: empty = the ramp (20/35/50). A number caps new first messages per day (never above the ramp).
- Written by the sender every 5 minutes: **Heartbeat**, **State** (Sending, Waiting for batch time, Off hours,
  Paused by you, Self-paused (failures), Daily limit reached, Error, Stopped by you), **Sent / Failed / Replies
  today**, **Queue left**, **Last message**, **Last error**, **Version**, **Notes**.
- `.github/workflows/watchdog.yml` checks the Heartbeat every hour (9 AM-11 PM Karachi) and pings the phone if it
  is older than 45 minutes: first few hours of an outage, then once a day at 9 AM. Silent after stop_sender.bat.
- Emergency stop that works even if the laptop or code misbehaves: business phone > WhatsApp > Linked devices >
  tap the computer > **Log out**. Nothing can be sent after that (scan the QR again to resume).

## Running in the background
- **run_hidden.vbs** starts the sender with no black window. **install_autostart.bat** (run once) makes Windows
  start it at every boot. **remove_autostart.bat** undoes that. **stop_sender.bat** stops it completely.
- The WhatsApp (Chrome) window has to exist (it is how messages are sent). Minimise it. If it is closed, the
  sender restarts and reopens it within about a minute.
- Only one copy can run (a second one exits at once), so double starts never double-send.
- `sender_loop.bat` is the restart loop (instant after an update, 1 minute after a crash). `start_sender.bat`
  runs the same loop in a visible window, for watching. Log: `sender_log.txt` (and `console_log.txt`).
- The helper files above are downloaded from GitHub by the sender itself if they are missing.

## Updates without touching the laptop
Every 30 minutes it downloads the newest `wa_sender.py`, `offers.json`, `test.json` and helper files from GitHub
(monetizestudio/leadgen-pipeline, main branch) and restarts itself if they changed. Claude makes every change on
GitHub. A broken file is never installed. If Claude adds a file called `sender/PAUSED` to the repo, all sending
stops until it's removed.

## One-time setup (about 15 minutes, together with Claude)
1. Install Python 3.12 or newer from python.org (tick **"Add python.exe to PATH"**).
2. Download the repo: github.com/monetizestudio/leadgen-pipeline > green **Code** button > **Download ZIP**.
   Unzip it, open the `sender` folder and move it somewhere safe, like `Documents\sender`.
3. Double-click **setup_windows.bat** (installs everything, takes a few minutes).
4. Open the new file **.env** with Notepad. After `NOTION_TOKEN=` paste the Notion token
   (notion.so/my-integrations > **Lead Pipeline** > Internal Integration Secret > Show > Copy). Save.
5. Double-click **start_sender.bat**. A browser window opens WhatsApp Web: on the business phone open WhatsApp >
   Settings > **Linked devices** > **Link a device** and scan the QR code. Your phone gets a
   "WhatsApp sender started" ping.
6. Close the black window, then double-click **install_autostart.bat**. From now on it runs hidden and starts
   with Windows.

## Every day
Keep the laptop on, plugged in, sleep turned off, and the WhatsApp window open (minimised is fine). Nothing to
start: it starts with Windows and restarts itself after an update or a crash. Notion is the record, so it always
continues where it stopped. Check it on the control panel; pause it there.

## Change things
Settings are at the top of `wa_sender.py` (RAMP, BATCH_STARTS, SEND_HOURS, FOLLOWUP_AFTER, DEAD_AFTER_DAYS,
REGION_WEIGHT, the wording in FIRST and FOLLOWUP). The monthly past-client offer is in `offers.json`. Change them on
GitHub, not on the laptop: the laptop copy is replaced at the next update.

## Conversations: follow-up only, never answers (22 Dec 2026)
Azeem handles every reply. For leads talking to him (Status Replied / Interested / Azeem handling) the sender
opens the chat about once a day:
- the lead wrote last: no follow-up; Azeem gets one reminder ping after 24 h without an answer;
- the lead writes again: loud ping;
- Azeem wrote last and the lead has been quiet 3 days: the chat is copied to Notion "Chats to read (temporary)".
  A Claude scheduled task reads it once a day (rules: `sender/chat_reader.md`) and decides Nudge / No follow-up /
  Ask Azeem. The sender sends the nudge (max 2 per lead, only if nobody wrote since, 10 AM-10 PM their time,
  never money/offers/links), pings Azeem for "Ask Azeem", and deletes the copy.

## Test mode (sender/test.json)
`only: true` = nobody but the listed phones is messaged. `day_minutes: n` = for listed phones a "day" is n
minutes (follow-ups after 2n / 5n / 10n minutes, Dead after 14n, quiet-chat check after 3n).
