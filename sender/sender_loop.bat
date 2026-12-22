@echo off
REM The WhatsApp lead sender's loop. Started hidden by run_hidden.vbs (no black window) or by Windows
REM itself after install_autostart.bat. Double-click start_sender.bat instead to watch it work in a window.
REM It restarts itself after an update from GitHub (instantly) or a crash, e.g. the WhatsApp window was closed
REM (after 1 minute). It stops for good after stop_sender.bat, or if another copy is already running.
REM Everything it does is written to sender_log.txt. Live status: Notion > Lead Gen HQ > WhatsApp Sender Control.
cd /d "%~dp0"
if exist STOP del STOP
:loop
python wa_sender.py >> console_log.txt 2>&1
if errorlevel 5 if not errorlevel 6 goto end
if exist STOP goto end
if errorlevel 3 if not errorlevel 4 goto loop
ping -n 61 127.0.0.1 >nul
if exist STOP goto end
goto loop
:end
