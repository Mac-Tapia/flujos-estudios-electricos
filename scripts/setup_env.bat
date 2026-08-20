@echo off
REM Crea .venv con Python 3.11 e instala requirements (wrapper de setup_env.ps1)
cd /d "%~dp0\.."
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_env.ps1" %*
