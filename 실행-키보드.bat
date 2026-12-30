@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto nosetup
".venv\Scripts\python.exe" main.py --text
goto end

:nosetup
echo 먼저 설치.bat 을 실행해 주세요.

:end
pause
