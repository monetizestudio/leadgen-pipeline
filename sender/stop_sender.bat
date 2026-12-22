@echo off
REM Stops the WhatsApp lead sender completely (it writes "Stopped by you" in Notion first).
REM To pause sending but keep watching for replies, set Switch = Pause in Notion instead.
REM Start again: double-click run_hidden.vbs (or restart the laptop if autostart is installed).
cd /d "%~dp0"
echo stop> STOP
if not exist sender.pid goto done
echo Stopping the sender (up to 30 seconds)...
for /l %%i in (1,1,30) do (
  if not exist sender.pid goto done
  ping -n 2 127.0.0.1 >nul
)
set /p SPID=<sender.pid
taskkill /FI "PID eq %SPID%" /FI "IMAGENAME eq python.exe" /T /F >nul 2>&1
del sender.pid 2>nul
:done
echo Sender stopped.
if not "%1"=="quiet" pause
