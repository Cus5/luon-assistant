# 루온 — 한국어 음성 비서

Windows에서 도는 개인 음성 비서. 이름("루온")을 부르면 듣고, AI가 스킬을 골라 실행하고, 목소리로 답한다.

## 사용자와 일하는 방식

- 사용자는 한국어로 말하고 프로그래밍 초보다. 한국어로, 쉬운 말로 답한다.
- 어떻게 할지 확실하지 않은 결정(비용이 드는 것, 사생활과 관련된 것, 동작 방식이 크게 바뀌는 것)은 추측하지 말고 먼저 묻는다.
- 고친 뒤에는 테스트를 통과한 변경만 별도 브랜치에 커밋하고 검토용 PR을 만든다. `main`에 직접 푸시하거나 자동 병합하지 않는다. `pc-import`는 비교용으로만 둔다.
- 화면 배치를 변경할 때는 먼저 시안을 보여 주고 승인을 받는다. 실제 연결 정보, 개인 설정, 대화 기록, 화면 캡처, 작업 노트와 Git 번들은 공개하지 않는다.
- `.env`(AI 키)와 `data/`(기억, 메모)는 사용자의 것이다. 커밋하지 않고, 지우지 않는다.

## 실행과 검사

- 설치: `설치.bat` (가상 환경 `.venv` 생성 + `requirements.txt` 설치)
- 실행: `실행.bat` (음성), `실행-키보드.bat` (`main.py --text`, 마이크 없이 시험)
- 검사: `.venv\Scripts\python.exe -m pytest tests` — 인터넷·마이크·스피커 없이 가짜 AI 응답으로 돈다.
- 이 코드는 처음에 Linux에서 작성됐다. 마이크 입력(`sounddevice`), 음성 재생(MCI), 알림음(`winsound`),
  프로그램 실행·볼륨·화면 캡처는 Windows에서 실제로 돌려 확인한 적이 없으니, 그 부분을 고치면 직접 실행해 본다.
- GPT·Gemini 기본 모델 이름(`config.json`의 `models`)은 확인되지 않았다. 모델을 못 찾는다는 오류가 나면 공식 문서에서 현재 이름을 확인한다.
- 3D 화면(`assistant/web/viewer.html`)은 라이브러리 없이 WebGL2로 직접 그린다(그림자, 반사, 재질, 분해, 단면, 홀로그램).
  Linux의 Chromium(소프트웨어 렌더링)으로만 확인했다. Windows의 실제 그래픽 카드나 휴대폰에서 화면이 검게 나오거나
  "3D 화면을 그릴 수 없습니다"가 뜨면 브라우저 개발자 도구(F12)의 콘솔에 셰이더 오류가 찍히니 그것부터 본다.
  상태 창(`assistant/hud.py`)의 새 모습도 Linux 가상 화면에서만 확인했다.
- 만들기·배우기·휴대폰 창구는 Linux에서 가짜 AI 응답과 실제 브라우저(Chromium)로 확인했다. 아직 확인하지 못한 것:
  실제 AI가 쓴 3D 설계도의 품질, Windows에서 작업물이 브라우저로 열리는지(`os.startfile`), `휴대폰-연결.bat`과
  `tailscale serve --bg 8765` 명령, 휴대폰 브라우저의 음성 입력. 사용자의 컴퓨터에서 처음 쓸 때 직접 돌려 확인한다.
  휴대폰에서 로그인할 때 "허용되지 않는 요청입니다"가 나오면, Tailscale이 넘겨주는 `Host`/`X-Forwarded-Host`가
  브라우저의 `Origin`과 다른 것이니 `assistant/remote.py`의 `same_origin`에서 실제로 오는 값을 확인한다.
- 집 안 기기 조종(`skills/home.py`, `assistant/smartthings.py`)은 가짜 응답으로만 확인했다. 실제 스마트싱스 계정·기기로는
  돌려 보지 못했다(이 세션 네트워크는 `api.smartthings.com`을 막는다). 개인 토큰은 2024-12-30 이후 발급분이 24시간 만료라
  오래 쓰려면 OAuth 갱신이 필요하고(아직 구현 안 함), 2026-10부터 API에 유료 플랜이 필요할 수 있다. `control_device`는
  기기의 `main` 컴포넌트만 쓰고 흔한 기능(switch, switchLevel, audioVolume/Mute, lock, doorControl/windowShade,
  thermostat*Setpoint)만 다룬다. 세탁기 같은 가전의 '시작'은 기기별이라 장면(run_home_scene)으로 우회한다.
- 설계도의 `shape`와 `use_learned_skill`의 `arguments`는 속성을 정해 두지 않은 객체다. Gemini가 주 두뇌일 때 이런 도구 정의를
  거부할 수 있다(확인 못 함). 거부하면 `assistant/brain_openai.py`의 `_build_tools`에서 그 두 항목만 문자열로 바꿔 보낸다.
- 물건 찾기는 꾸며 낸 페이지로 검사했고, 실제 쇼핑몰 상품 페이지를 읽어 화면에 띄워 보았다(2027-01-02). 읽힌 곳: 한샘몰, 코스트코,
  다나와, 에누리, 29CM, 무신사, 예스24, 알라딘, 삼성닷컴. 읽기를 거절한 곳: 쿠팡, 11번가, G마켓, 오늘의집, 올리브영, SSG,
  네이버 스마트스토어. 상품 정보를 나중에 채워 넣어 읽을 것이 없던 곳: 하이마트, 컬리, 롯데온, 교보문고. 쇼핑몰 사정에 따라 바뀔 수 있다.
  실제 AI가 검색한 뒤 `show_products`를 부르는 흐름은 아직 돌려 보지 못했다.
  네이버 쇼핑 검색(`shop.search_naver`)은 꾸며 낸 답으로만 검사했다. 실제 주소에 엉터리 키로 한 번 불러 401이 "키가 맞지 않음"으로
  처리되는 것까지만 확인했고, 진짜 키로 받은 답과 네이버가 주는 사진 주소는 아직 보지 못했다(공식 문서도 이 세션에서는 열리지 않았다).

## 구조

- `main.py` — 조립과 대화 루프. `Console`(키보드), `VoiceChat`(음성: 대기/듣는 중 상태, 알림음, 호출어 처리).
- `assistant/brain.py` — `BaseBrain`(대화 기록, 스킬 실행, 기억)과 `ClaudeBrain`.
- `assistant/brain_openai.py` — GPT와 Gemini(OpenAI 호환 주소)용 두뇌.
- `assistant/council.py` — 키가 있는 AI 찾기, 주 두뇌 고르기, 여러 AI 회의(`consult_council` 스킬).
- `assistant/ears.py` — 말소리 구간 검출, 음성 인식, 호출어 판별(비슷한 발음 허용).
- `assistant/voice.py`, `sounds.py`, `hud.py` — 목소리, 알림음, 상태 창.
- `assistant/switchboard.py` — 두뇌 하나를 컴퓨터 앞 대화와 휴대폰 요청이 차례로 쓰게 하는 교환대. 확인 질문을 말 건 쪽으로 보낸다.
- `assistant/cad.py` — 도형 설계도(JSON)를 입체로 만들고 STL·OBJ·화면용 자료로 내보낸다(`manifold3d`).
- `assistant/works.py` — 작업물 보관(`data/works/<이름>/`)과 화면에 띄우기. `assistant/web/`에 화면 틀(3D 보기, 문서, 휴대폰 앱)이 있다.
- `assistant/remote.py` — 휴대폰 창구(기본 `127.0.0.1:8765`). 비밀번호 로그인, 요청 처리, 작업물 파일 내주기.
- `assistant/smartthings.py` — 스마트싱스 REST API 클라이언트(기기 목록, 명령 보내기, 장면 실행). 토큰은 `.env`의 `SMARTTHINGS_TOKEN`.
- `skills/home.py` — 집 안 기기 조종 스킬(`control_device`, `list_devices`, `run_home_scene`, `unlock_door`).
- `check_home.py` / `스마트홈-확인.bat` — 스마트싱스 연결이 되는지(토큰·유료·기기 목록) 더블클릭으로 확인하는 작은 도구. 비밀번호는 띄우지 않는다.
- `skills/maker.py` — 3D 모델, 보고서, 그림, 웹페이지, 프로그램을 만드는 스킬. `skills/learning.py` — 스스로 스킬을 만들어 설치하는 스킬.
- `assistant/shop.py` — 물건 찾기. 쇼핑몰 상품 페이지의 공개 표식(og 태그, JSON-LD)과 보이는 글에서 이름·값·사진을 읽는다.
  찾은 것은 `BOARD`에 올려 두고 창이 가져가 그린다. `skills/shopping.py` — `show_products`, `show_product_detail` 스킬.
  `ui/shop_canvas.py` — 사진 비교표와 하나를 골랐을 때의 화면(전체 화면, 작은 창).
- `assistant/memory.py` — 장기 기억(`data/memory.json`)과 지난 대화(`data/history.jsonl`).
- `skills/*.py` — `@skill`로 등록하는 능력들. 파일을 추가하면 자동으로 불러온다. 루온이 스스로 만든 것은 `data/skills/*.py`에 쌓인다.
- 설정은 `config.json`(기본값) 위에 `config.local.json`(사용자 것, 커밋 안 함)을 덮어쓴다.

## 지켜야 할 것

- Claude 두뇌는 한 번의 실행 동안 시스템 프롬프트와 도구 목록을 바꾸지 않고, 대화 기록은 뒤에 덧붙이기만 한다.
  중간을 고치면 API가 이전 생각 블록을 거부한다. 앞부분을 잘라낼 때는 `_trim`처럼 생각 블록을 모두 지운다.
- 비서의 답은 소리로 읽힌다. 프롬프트와 스킬 결과 문구는 듣기 좋은 짧은 한국어로 쓴다.
- 되돌리기 어려운 스킬(컴퓨터 끄기 등)은 `confirm=`으로 실행 전에 사용자에게 묻게 한다.
- AI가 쓴 코드를 이 컴퓨터에서 실행하는 길은 `learn_skill`과 `run_program` 둘뿐이고, 둘 다 실행 전에 사용자에게 묻는다.
  사용자가 고른 방식이니 묻지 않고 실행하는 길을 새로 만들지 않는다. 실행 중에 배운 스킬을 도구 목록에 끼워 넣지도 않는다
  (`use_learned_skill`로 부른다. 도구 목록은 위의 이유로 고정이다).
- 휴대폰 창구는 로그인하면 이 컴퓨터를 조종할 수 있는 문이다. 기본 주소를 `127.0.0.1` 밖으로 넓히거나, 로그인 없이 되는 주소를
  늘리거나, 작업물 폴더 밖의 파일을 내주게 고치지 않는다. AI가 만든 페이지는 `sandbox` 헤더로 격리해 내준다.
- 스마트싱스 토큰은 비밀이다(`.env`, 커밋 금지). 집 안 기기 조종은 로그인한 사람이 집을 조종하는 문이므로,
  되돌리기 어렵거나 안전과 관련된 동작(문 잠금 풀기 등)은 `confirm=`으로 실행 전에 묻는다. 토큰이나 기기 목록을
  외부로 보내지 않는다.
- 물건 찾기는 AI가 준 주소를 이 컴퓨터가 직접 연다. `assistant/shop.py`의 `safe_url`이 이 컴퓨터와 집 안 기기의 주소를 막으니
  이를 거치지 않고 가져오는 길을 만들지 않는다. 값과 사진은 페이지에서 읽은 것만 보여 주고, 못 읽은 칸은 지어내지 않는다.
  쇼핑몰이 읽기를 막으면 브라우저인 척해서 뚫지 않는다. 그때는 AI가 검색 결과에서 본 이름과 값을 '검색에 나온 값'이라고 표시해
  사진 없이 보여 주고, '가장 쌈' 표시는 직접 읽은 값에만 붙인다. 물건 종류별로 어느 쇼핑몰을 볼지는 `shop.GUIDE`에 적는다.
  네이버 검색 키(`.env`의 `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET`)는 `shop.NAVER` 주소로만 보내고, 넘겨 주기를 따라가지 않으며,
  AI에게 돌려주는 글이나 화면에 싣지 않는다. 네이버에는 검색어만 보낸다.
  상품 사진은 화면에만 쓰고 저장하지 않는다. 결제, 장바구니, 로그인은 하지 않고 쇼핑몰을 브라우저로 열어 주기만 한다.
- 문서와 그림 틀(`assistant/web/page.html`)은 스크립트를 모두 막는다. AI가 쓴 내용이 그대로 들어가기 때문이다.
- `.bat` 파일은 UTF-8, CRLF 줄바꿈이어야 한다(`.gitattributes`가 맞춰 준다). 괄호 블록 안에서 `echo`에 괄호를 쓰지 않는다.
