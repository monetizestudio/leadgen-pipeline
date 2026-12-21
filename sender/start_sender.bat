@echo off
REM Double-click to start the WhatsApp lead sender. Keep this window open (minimise it is fine).
REM It restarts itself after an update from GitHub (instantly) or a crash (after 1 minute).
REM To stop it: close this window.
cd /d "%~dp0"
:loop
python wa_sender.py
if errorlevel 3 if not errorlevel 4 goto loop
echo Sender stopped. Starting again in 60 seconds (close this window to stop it for good)...
timeout /t 60
goto loop
