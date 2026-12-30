@echo off
chcp 65001 >nul
cd /d "%~dp0"

where git >nul 2>nul
if errorlevel 1 goto nogit
if not exist ".git" goto notclone

echo GitHub에서 최신 버전을 받아 옵니다...
git pull --ff-only
if errorlevel 1 goto failed

if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt

echo.
echo 최신 버전이 되었습니다. 실행.bat 을 누르세요.
goto end

:nogit
echo Git 이 설치되어 있지 않습니다. https://git-scm.com/download/win 에서 설치한 뒤 다시 실행하세요.
goto end

:notclone
echo 이 폴더는 GitHub 에서 받아 온 폴더가 아닙니다. README.md 의 설치 순서대로 다시 받아 주세요.
goto end

:failed
echo.
echo 받아 오지 못했습니다. 이 폴더의 파일을 직접 고쳤다면 그 변경과 겹쳤을 수 있습니다.
echo 위에 나온 내용을 Claude 에게 보여 주세요.

:end
pause
