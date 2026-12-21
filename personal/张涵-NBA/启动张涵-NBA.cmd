@echo off
cd /d "%~dp0"
if not exist ".venv-geocore\Scripts\python.exe" (
  python -m venv .venv-geocore
  .venv-geocore\Scripts\python.exe -m pip install -r requirements-geocore.lock.txt
)
.venv-geocore\Scripts\python.exe launch.py
pause
