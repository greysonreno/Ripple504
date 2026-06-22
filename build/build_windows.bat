@echo off
REM Build the Crescent HR Commission Calculator Windows executable.
REM Run this from the project root in a Command Prompt with Python 3.10+ installed.

echo === Creating virtual environment ===
python -m venv .venv
call .venv\Scripts\activate.bat

echo === Installing dependencies ===
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install pyinstaller==6.11.1 pywebview==5.3.2

echo === Building executable ===
pyinstaller --noconfirm build\CrescentCommission.spec

echo.
echo === Done ===
echo The app is in:  dist\CrescentCommission\CrescentCommission.exe
echo Double-click it to launch. To distribute, zip the whole dist\CrescentCommission folder.
pause
