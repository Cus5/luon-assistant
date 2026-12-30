@echo off
chcp 65001 >nul
cd /d "%~dp0"

set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY where python >nul 2>nul && set PY=python
if not defined PY goto nopython

echo [1/3] 비서 전용 파이썬 공간을 만듭니다...
%PY% -m venv .venv
if errorlevel 1 goto failed

echo [2/3] 필요한 프로그램을 내려받습니다. 몇 분 걸릴 수 있습니다...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed

echo [3/3] 키를 적을 파일을 준비합니다...
if not exist .env copy .env.example .env >nul

echo.
echo 설치가 끝났습니다.
echo 곧 열리는 메모장에 가지고 있는 AI 키를 적고 저장한 뒤, 실행.bat 을 누르세요.
notepad .env
goto end

:nopython
echo 파이썬이 설치되어 있지 않습니다.
echo https://www.python.org/downloads/ 에서 받아 설치하세요.
echo 설치 첫 화면에서 "Add python.exe to PATH" 를 꼭 체크한 뒤, 이 파일을 다시 실행하세요.
goto end

:failed
echo.
echo 설치 중 문제가 생겼습니다. 위에 나온 오류 내용을 확인해 주세요.

:end
pause
