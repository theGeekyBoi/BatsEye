@echo off
title BatsEye (calibration rehearsal)
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup.bat first.
  pause
  exit /b 1
)
rem keep packages in step with requirements.txt (fast when nothing changed)
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt
.venv\Scripts\python.exe -m batseye --source synthetic-board %*
pause
