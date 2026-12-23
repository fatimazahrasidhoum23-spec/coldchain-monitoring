@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ===============================================
echo   Installation du projet Django ColdChain
echo ===============================================
python --version >nul 2>&1
if errorlevel 1 (
  echo [ERREUR] Python n'est pas installe ou pas dans le PATH.
  echo Installer Python depuis https://www.python.org/downloads/
  echo et cocher "Add Python to PATH" pendant l'installation.
  pause
  exit /b 1
)
echo [1/4] Creation de l'environnement virtuel...
python -m venv venv
echo [2/4] Installation de Django et Django REST Framework...
call venv\Scripts\python.exe -m pip install --upgrade pip
call venv\Scripts\python.exe -m pip install -r requirements.txt
echo [3/4] Creation de la base de donnees...
call venv\Scripts\python.exe manage.py migrate
echo [4/4] Creation du compte admin (pour /admin)...
call venv\Scripts\python.exe manage.py createsuperuser
echo.
echo Installation terminee ! Lancez maintenant 2_LANCER_SERVEUR.bat
pause
