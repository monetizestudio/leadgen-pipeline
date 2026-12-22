@echo off
REM Run ONCE (double-click). From now on the sender starts by itself, with no black window, every time
REM Windows starts. It also restarts it right now without the black window. Undo: remove_autostart.bat.
cd /d "%~dp0"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
> "%STARTUP%\Monetize WhatsApp sender.vbs" echo CreateObject("WScript.Shell").Run "wscript ""%~dp0run_hidden.vbs""", 0, False
echo Autostart installed: the sender will start by itself whenever the laptop starts.
echo Restarting the sender without the black window...
call "%~dp0stop_sender.bat" quiet
ping -n 4 127.0.0.1 >nul
if exist STOP del STOP
wscript "%~dp0run_hidden.vbs"
echo.
echo Done. The WhatsApp window opens in a few seconds. Leave it open (minimise is fine).
echo Check it is running: Notion ^> Lead Gen HQ ^> WhatsApp Sender Control (Heartbeat updates every 5 minutes).
pause
