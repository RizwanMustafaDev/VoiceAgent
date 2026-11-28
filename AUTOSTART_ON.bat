@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\Huzaifa.lnk'); $s.TargetPath='%~dp0START_JARVIS.bat'; $s.Arguments='auto'; $s.WorkingDirectory='%~dp0'; $s.WindowStyle=7; $s.Description='Huzaifa voice assistant'; $s.Save()"
if %errorlevel%==0 (
    echo Ho gaya! Ab laptop on hote hi Huzaifa khud chal jayega ^(chhoti window mein^).
    echo Band karna ho to AUTOSTART_OFF.bat chalayen.
) else (
    echo Masla aa gaya, shortcut nahi bana.
)
pause
