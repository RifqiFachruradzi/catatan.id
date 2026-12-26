@echo off
rem catatan.id - development server: login skipped (runs as admin). Local use only.
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=py"
echo Starting catatan.id in development mode at http://127.0.0.1:8080 (login skipped)
"%PY%" server\app.py --dev %*
pause
