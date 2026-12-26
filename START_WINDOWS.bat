@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -m venv .venv
if not exist .venv\Scripts\python.exe (
 echo Python was not found. Install Python 3.11 or 3.12 and enable Add Python to PATH.
 pause
 exit /b 1
)
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 (
 echo Installation failed. Check your internet connection.
 pause
 exit /b 1
)
echo Open http://127.0.0.1:5000 in your browser after the server starts.
.venv\Scripts\python.exe app.py
pause
