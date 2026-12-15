@echo off
cd /d "%~dp0"
echo Open http://127.0.0.1:8765/kpl_bp_strategy.html after Local appears.
if exist ".venv-bp\Scripts\python.exe" (
  ".venv-bp\Scripts\python.exe" -X utf8 bp_server_v8_11.py
) else if exist ".venv-v7\Scripts\python.exe" (
  ".venv-v7\Scripts\python.exe" -X utf8 bp_server_v8_11.py
) else (
  python -X utf8 bp_server_v8_11.py
)
pause
