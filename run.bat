@echo off
cd /d "%~dp0"

if not exist .venv (
    echo Creating virtual environment...
    python -m venv .venv
)

call .venv\Scripts\activate.bat

echo Installing dependencies...
python -m pip install --upgrade pip >nul
pip install -q -r requirements.txt

if not exist .env (
    copy .env.example .env >nul
    echo.
    echo Created .env - open it and paste your TELEGRAM_BOT_TOKEN.
    echo.
    pause
    exit /b
)

python bot.py
pause
