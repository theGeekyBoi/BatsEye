@echo off
setlocal
cd /d "%~dp0"
echo.
echo  === BatsEye setup ===
echo.
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python was not found. Install Python 3.10 or newer from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during install. Then run setup.bat again.
  pause
  exit /b 1
)
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 (
  echo Python 3.10 or newer is required. Found:
  %PY% --version
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe (
  echo Creating virtual environment in .venv ...
  %PY% -m venv .venv
  if errorlevel 1 goto fail
)
echo Installing packages (first run takes a minute or two) ...
.venv\Scripts\python.exe -m pip install --upgrade pip --quiet
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo.
echo  Setup complete.
echo    find_cameras.bat   check which camera indices are your two webcams
echo    run.bat            start BatsEye with the webcams
echo    run_demo.bat       start BatsEye on the synthetic demo scene (no cameras needed)
echo.
pause
exit /b 0
:fail
echo.
echo Setup failed. Scroll up for the error.
pause
exit /b 1
