@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" scripts\launch_local.py
) else if exist "..\..\.venv\Scripts\python.exe" (
  "..\..\.venv\Scripts\python.exe" scripts\launch_local.py
) else (
  py -3 scripts\launch_local.py
  if errorlevel 9009 python scripts\launch_local.py
)
if errorlevel 1 (
  echo.
  echo O NexoIT nao iniciou. Confira a mensagem acima.
  pause
)
