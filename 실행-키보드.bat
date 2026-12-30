@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto nosetup
start "" ".venv\Scripts\pythonw.exe" desktop.py --text
exit /b

:nosetup
echo 먼저 설치.bat 을 실행해 주세요.

:end
pause
