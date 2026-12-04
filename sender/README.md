# WhatsApp lead sender (runs on Azeem's laptop)

Sends the WhatsApp messages for the leads the nightly GitHub search saves in Notion. Fully automatic once started.

## What it does
- **First message** to every new WhatsApp lead (Notion Leads: Channel WhatsApp, Status Queued), up to 25 per region per day.
- **Follow-up 1 on day 3, follow-up 2 on day 7.** Three days after follow-up 2 with no reply: Status **Dead**.
- **Any reply stops everything for that lead:** Status **Replied** in Notion and a loud phone ping. You take over.
  (WhatsApp Business "thanks for contacting us" auto-greetings don't count as a reply.)
- **Gap:** 1 min 30 s plus a random 0-30 s between two messages, never faster.
- Only in the recipient's business hours (9 AM-8 PM their time, Monday-Saturday), so UAE goes out in your morning,
  UK in the afternoon, US at night, Australia early morning. Leaving it running all day and night covers all four.
- US/Canada numbers that aren't on WhatsApp get nothing (marked Bounced "Not on WhatsApp").
- Between messages it opens chats to look for replies. Pings: started, every reply (loud), daily summary, logged out (loud), crash (loud).

## One-time setup (about 10 minutes)
1. Install Python 3.12 or newer from python.org (tick **"Add python.exe to PATH"**).
2. Download this folder (`sender`) from GitHub: the repo page > green **Code** button > **Download ZIP**, unzip, open the `sender` folder.
3. Double-click **setup_windows.bat**.
4. Open the new file **.env** with Notepad. After `NOTION_TOKEN=` paste the Notion token
   (notion.so/my-integrations > **Lead Pipeline** > Internal Integration Secret > Show > Copy). Save.
5. Double-click **start_sender.bat**. A browser window opens WhatsApp Web: scan the QR code with the phone
   whose WhatsApp should send (WhatsApp > Settings > Linked devices > Link a device). Done.

## Every day
Keep the laptop on, plugged in, with sleep turned off, and the sender window open (minimised is fine).
If the laptop restarts, double-click **start_sender.bat** again. It continues where it stopped (Notion is the record).

## Change things
Settings at the top of `wa_sender.py`: GAP_SEC, NEW_PER_DAY, FOLLOWUP_DAYS, SEND_HOURS, SEND_WEEKDAYS and the follow-up wording.
