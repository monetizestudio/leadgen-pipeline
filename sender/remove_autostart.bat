@echo off
REM Undo install_autostart.bat: the sender no longer starts by itself with Windows (it keeps running now).
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Monetize WhatsApp sender.vbs" 2>nul
echo Autostart removed. To stop the sender now as well, run stop_sender.bat.
pause
