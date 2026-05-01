@echo off
REM Launch Guide with the animated terminal UI (no browser, no tray).
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python main.py --tui --no-browser --no-tray
