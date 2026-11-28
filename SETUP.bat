@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==========================================
echo     HUZAIFA - Automatic Setup
echo ==========================================
echo.

REM ---------- 1. Python ----------
py -3 --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [1/4] Python install ho raha hai...
    winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
) else (
    echo [1/4] Python pehle se install hai.
)

REM ---------- 2. Ollama ----------
set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not exist "%OLLAMA%" (
    echo [2/4] Ollama install ho raha hai...
    winget install -e --id Ollama.Ollama --accept-source-agreements --accept-package-agreements
) else (
    echo [2/4] Ollama pehle se install hai.
)

REM ---------- 3. Libraries ----------
echo [3/4] Python libraries install ho rahi hain...
py -3 -m pip install --upgrade pip
py -3 -m pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo.
    echo Libraries install karne mein masla aaya. Is window ki tasveer le kar Claude ko dikhayen.
    pause
    exit /b 1
)

REM ---------- 4. AI model ----------
echo [4/4] AI model download ho raha hai (takreeban 2 GB, thora waqt lagega)...
if exist "%OLLAMA%" (
    start "" "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe"
    timeout /t 5 >nul
    "%OLLAMA%" pull qwen2.5:3b
) else (
    ollama pull qwen2.5:3b
)

echo.
echo ==========================================
echo   Setup mukammal!
echo   Ab contacts.json mein apne contacts likhein,
echo   phir START_JARVIS.bat par double-click karein.
echo ==========================================
pause
