@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Primero crea .venv e instala requirements.txt según INSTALLATION.md.
  exit /b 1
)
start "InkFlow Studio - API" ".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
start "InkFlow Studio - Frontend" ".venv\Scripts\python.exe" -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
