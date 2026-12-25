@echo off
rem Double-click this file on Windows to start PicturePlayoff.
rem The first run creates a private Python environment in .venv and installs what the game needs.
rem Extra options are passed through, e.g.  start.bat --port 9000
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto :install

set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 (
  set "PY=py -3"
  goto :create
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 (
  set "PY=python"
  goto :create
)
goto :nopython

:create
echo First run: setting up PicturePlayoff (this takes a minute)...
%PY% -m venv .venv
if errorlevel 1 goto :failed

:install
fc /b requirements.txt .venv\installed-requirements.txt >nul 2>nul
if not errorlevel 1 goto :run
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --quiet --upgrade pip
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :failed
copy /y requirements.txt .venv\installed-requirements.txt >nul

:run
".venv\Scripts\python.exe" -m pictureplayoff %*
echo.
echo PicturePlayoff has stopped.
pause
exit /b 0

:nopython
echo PicturePlayoff needs Python 3.10 or newer.
echo Get it from https://www.python.org/downloads/windows/
echo During setup, tick "Add python.exe to PATH", then run this file again.
pause
exit /b 1

:failed
echo.
echo Setting up PicturePlayoff failed. Check your internet connection and try again.
echo If it keeps failing, delete the .venv folder and run this file again.
pause
exit /b 1
