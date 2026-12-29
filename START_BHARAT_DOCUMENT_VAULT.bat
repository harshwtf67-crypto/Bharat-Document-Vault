@echo off
setlocal
cd /d "%~dp0"
echo ================================================
echo       Bharat Document Vault - Local Launcher
echo ================================================
if not exist "venv\Scripts\python.exe" (
  echo Creating Python virtual environment...
  py -3 -m venv venv
  if errorlevel 1 goto failed
)
echo Installing required packages...
"venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
echo.
echo Starting the local server. Use the Phone address printed in the server window on your Wi-Fi.
start "Bharat Document Vault Server" cmd /k "cd /d ""%~dp0"" ^& ""%~dp0venv\Scripts\python.exe"" app.py"
timeout /t 3 /nobreak >nul
start "" http://127.0.0.1:5000
echo Browser opened at http://127.0.0.1:5000
echo Keep the server window open while using the app.
pause
exit /b 0
:failed
echo.
echo Setup failed. Make sure Python 3.10+ is installed and available as 'py'.
pause
exit /b 1
