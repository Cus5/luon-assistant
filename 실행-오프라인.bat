@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" goto missing
start "" ".venv\Scripts\pythonw.exe" desktop.py --local
exit /b
:missing
echo 먼저 설치.bat을 실행해 주세요.
pause
