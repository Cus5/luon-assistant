@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "C:\luon-assistant\.venv\Scripts\pythonw.exe" goto missing
start "" "C:\luon-assistant\.venv\Scripts\pythonw.exe" -B desktop.py --installed
exit /b
:missing
echo 기존 설치본을 찾지 못했습니다. 실행.bat을 사용해 주세요.
pause
