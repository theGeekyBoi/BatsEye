@echo off
title BatsEye camera diagnosis
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run setup.bat first.
  pause
  exit /b 1
)
echo Close BatsEye and any other app using the webcams, then press a key.
pause >nul
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt
.venv\Scripts\python.exe tools\diagnose_cameras.py
pause
