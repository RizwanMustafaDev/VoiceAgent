@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Huzaifa

REM Laptop on hote waqt (AUTOSTART) internet aur awaaz ke tayyar hone ka intezar
if /i "%~1"=="auto" (
    echo Huzaifa 20 second mein shuru hoga...
    timeout /t 20 >nul
)

if exist "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe" start "" "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe"
timeout /t 3 >nul

REM Kisi ghalti se band hua (error) to 10 second baad dobara chalao, lekin lagataar zyada se zyada 5 dafa.
REM Exit code 0 ("band ho jao", ya Huzaifa pehle se chal raha hai) par dobara nahi.
set FAILS=0
set MAX_FAILS=5

:run
call :now START_SEC
py -3 jarvis.py
if not errorlevel 1 goto done
call :now END_SEC
set /a RAN=END_SEC-START_SEC
if %RAN% lss 0 set /a RAN+=86400
REM 2 minute se zyada theek chal kar band hua: pehle ki nakamiyan na gino, ye pehli nakami hai
if %RAN% geq 120 set FAILS=0
set /a FAILS+=1
if %FAILS% geq %MAX_FAILS% goto giveup
echo.
echo Huzaifa kisi masle se band ho gaya ^(koshish %FAILS%/%MAX_FAILS%^). 10 second mein dobara shuru ho raha hai... ^(rokne ke liye ye window band karein^)
timeout /t 10 >nul
goto run

:giveup
echo.
echo Huzaifa %MAX_FAILS% dafa lagataar band ho gaya, is liye ab dobara shuru nahi kar raha.
echo Wajah logs\huzaifa.log mein dekhein, masla theek karein, phir START_JARVIS.bat dobara chalayen.
pause
exit /b 1

:done
if /i "%~1"=="auto" exit
pause
exit /b 0

REM Abhi ka waqt second mein (din ke shuru se). %TIME% ke ghante ki khaali jagah 0 se, 08/09 ko octal na samjha jaye.
:now
set "NOW_T=%TIME: =0%"
for /f "tokens=1-3 delims=:.," %%a in ("%NOW_T%") do set /a %1=(1%%a-100)*3600+(1%%b-100)*60+(1%%c-100)
exit /b
