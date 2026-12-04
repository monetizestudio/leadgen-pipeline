# WhatsApp lead sender (runs on Azeem's laptop)

Sends the WhatsApp messages for the leads the nightly GitHub search saves in Notion. Fully automatic once started.

## What it does
- **New leads on Monday, Wednesday and Friday only:** 10 per region (US, UK, UAE, Australia) = 40 a day,
  120 a week, best fit score first.
- **Tuesday and Saturday are follow-up days only:** at most 50 follow-ups each day, **one per lead**, best fit
  score first. The first message must be at least 2 days old: Monday and Wednesday leads get Saturday,
  Friday leads get Tuesday.
- **Dead:** no follow-up within 14 days of the first message, or no reply 7 days after the follow-up.
- Nothing is sent on Thursday or Sunday. Total: at most 220 messages a week (120 new + 100 follow-ups).
- First messages are short and end with a question ("...useful, or is it not a priority right now?"). Leads saved
  with the older, longer wording are rewritten to the short one automatically, keeping their personal line.
- **Any reply stops everything for that lead:** Status **Replied** in Notion and a loud phone ping. You take over.
  (WhatsApp Business "thanks for contacting us" auto-greetings don't count as a reply.)
- **Gap:** 1 min 30 s plus a random 0-30 s between two messages, never faster.
- Only in the recipient's business hours (9 AM-8 PM their time, on their own Mon/Tue/Wed/Fri/Sat), so UAE goes out in your morning,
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
Settings at the top of `wa_sender.py`: GAP_SEC, NEW_PER_REGION, NEW_DAYS, FOLLOWUP_DAYS, FOLLOWUP_CAP, DEAD_* days, SEND_HOURS and the message wording (FIRST, FOLLOWUP).
