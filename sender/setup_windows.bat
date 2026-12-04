@echo off
REM Run ONCE. Installs what the sender needs. Python 3.12+ must already be installed (python.org, tick "Add to PATH").
cd /d "%~dp0"
python -m pip install -r requirements.txt
python -m playwright install chromium
if not exist .env copy env.example .env
echo.
echo Done. Now open the file ".env" in this folder with Notepad and paste your Notion token after NOTION_TOKEN=
pause
