@echo off
setlocal
cd /d "%~dp0"
echo === LocalBuddy AI installer ===
where python >nul 2>nul || (echo Python not found. Install Python 3.11+ first.& pause & exit /b 1)
if not exist .venv ( python -m venv .venv )
call .venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
if not exist .env ( copy .env.example .env )
echo.
echo Optional advanced features (Playwright, voice, desktop control):
choice /M "Install optional packages now?"
if errorlevel 2 goto :done
pip install -r requirements-optional.txt
choice /M "Install Playwright Chromium browser?"
if errorlevel 2 goto :done
python -m playwright install chromium
:done
echo.
echo Done. Run start.bat to launch LocalBuddy AI.
pause
