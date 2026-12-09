@echo off
cd /d "%~dp0"
echo ==========================================
echo          LECTOAI - SISTEMA WEB
echo ==========================================
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 server.py
) else (
  python server.py
)
pause
