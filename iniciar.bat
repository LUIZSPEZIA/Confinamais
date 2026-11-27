@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Ambiente Python do projeto nao encontrado em .venv.
    pause
    exit /b 1
)
start "" ".venv\Scripts\python.exe" desktop.py