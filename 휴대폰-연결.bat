@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "TS=tailscale"
where tailscale >nul 2>nul
if not errorlevel 1 goto found
set "TS=%ProgramFiles%\Tailscale\tailscale.exe"
if exist "%TS%" goto found
goto notfound

:found
"%TS%" status >nul 2>nul
if errorlevel 1 goto notlogged

echo 루온의 휴대폰 창구를 내 기기들에게만 엽니다...
"%TS%" serve --bg 8765
if errorlevel 1 goto servefailed

echo.
echo 아래에 나온 https 주소를 휴대폰 브라우저에 입력하세요.
echo 휴대폰에도 Tailscale 앱을 설치하고 같은 계정으로 로그인해 두어야 합니다.
echo.
"%TS%" serve status
echo.
echo 접속 비밀번호:
if exist "data\remote_password.txt" type "data\remote_password.txt"
if not exist "data\remote_password.txt" echo 아직 없습니다. 실행.bat 으로 루온을 한 번 켜면 data 폴더의 remote_password.txt 에 만들어집니다.
echo.
echo 이 설정은 컴퓨터를 껐다 켜도 유지됩니다. 루온이 켜져 있을 때만 접속됩니다.
goto end

:notfound
echo Tailscale 이 설치되어 있지 않습니다.
echo https://tailscale.com/download 에서 설치하고 로그인한 뒤 다시 실행하세요.
goto end

:notlogged
echo Tailscale 에 로그인되어 있지 않습니다. 작업 표시줄의 Tailscale 아이콘을 눌러 로그인한 뒤 다시 실행하세요.
goto end

:servefailed
echo.
echo 창구를 열지 못했습니다. 위에 주소가 나왔다면 그 주소를 열어 HTTPS 사용을 켠 뒤 다시 실행하세요.
echo 그래도 안 되면 위에 나온 내용을 Claude 에게 보여 주세요.

:end
pause
