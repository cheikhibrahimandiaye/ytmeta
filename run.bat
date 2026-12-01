@echo off
REM Lance ytmeta : installe les dependances si besoin, puis demarre le serveur.
cd /d "%~dp0"

echo Verification des dependances...
py -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo.
  echo Echec de l'installation des dependances.
  pause
  exit /b 1
)

echo Demarrage du serveur...
py -m ytmeta.server
pause
