@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3 jarvis.py --voice-test
pause
