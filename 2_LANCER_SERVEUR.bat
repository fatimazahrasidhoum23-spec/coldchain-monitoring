@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ===============================================
echo   Adresse IP de ce PC (a mettre dans le code ESP8266) :
echo ===============================================
ipconfig | findstr /i "IPv4"
echo.
echo API   : http://localhost:8000/api/mesures/
echo Admin : http://localhost:8000/admin/
echo Ne fermez pas cette fenetre pendant la demo. (Ctrl+C pour arreter)
echo.
call venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
pause
