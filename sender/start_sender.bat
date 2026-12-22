@echo off
REM Runs the WhatsApp lead sender IN THIS WINDOW, so you can watch it (closing the window stops it).
REM Normal use is run_hidden.vbs (no window) or autostart after install_autostart.bat.
cd /d "%~dp0"
if exist sender_loop.bat goto run
echo sender_loop.bat is missing: download the sender folder again from GitHub (see README.md).
pause
goto :eof
:run
call sender_loop.bat
