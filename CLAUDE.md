# 루온 — 한국어 음성 비서

Windows에서 도는 개인 음성 비서. 이름("루온")을 부르면 듣고, AI가 스킬을 골라 실행하고, 목소리로 답한다.

## 사용자와 일하는 방식

- 사용자는 한국어로 말하고 프로그래밍 초보다. 한국어로, 쉬운 말로 답한다.
- 어떻게 할지 확실하지 않은 결정(비용이 드는 것, 사생활과 관련된 것, 동작 방식이 크게 바뀌는 것)은 추측하지 말고 먼저 묻는다.
- 고친 뒤에는 검사를 돌리고, 커밋해서 `main`에 바로 푸시한다. 풀 리퀘스트는 만들지 않는다.
- `.env`(AI 키)와 `data/`(기억, 메모)는 사용자의 것이다. 커밋하지 않고, 지우지 않는다.

## 실행과 검사

- 설치: `설치.bat` (가상 환경 `.venv` 생성 + `requirements.txt` 설치)
- 실행: `실행.bat` (음성), `실행-키보드.bat` (`main.py --text`, 마이크 없이 시험)
- 검사: `.venv\Scripts\python.exe -m pytest tests` — 인터넷·마이크·스피커 없이 가짜 AI 응답으로 돈다.
- 이 코드는 처음에 Linux에서 작성됐다. 마이크 입력(`sounddevice`), 음성 재생(MCI), 알림음(`winsound`),
  프로그램 실행·볼륨·화면 캡처는 Windows에서 실제로 돌려 확인한 적이 없으니, 그 부분을 고치면 직접 실행해 본다.
- GPT·Gemini 기본 모델 이름(`config.json`의 `models`)은 확인되지 않았다. 모델을 못 찾는다는 오류가 나면 공식 문서에서 현재 이름을 확인한다.

## 구조

- `main.py` — 조립과 대화 루프. `Console`(키보드), `VoiceChat`(음성: 대기/듣는 중 상태, 알림음, 호출어 처리).
- `assistant/brain.py` — `BaseBrain`(대화 기록, 스킬 실행, 기억)과 `ClaudeBrain`.
- `assistant/brain_openai.py` — GPT와 Gemini(OpenAI 호환 주소)용 두뇌.
- `assistant/council.py` — 키가 있는 AI 찾기, 주 두뇌 고르기, 여러 AI 회의(`consult_council` 스킬).
- `assistant/ears.py` — 말소리 구간 검출, 음성 인식, 호출어 판별(비슷한 발음 허용).
- `assistant/voice.py`, `sounds.py`, `hud.py` — 목소리, 알림음, 상태 창.
- `assistant/memory.py` — 장기 기억(`data/memory.json`)과 지난 대화(`data/history.jsonl`).
- `skills/*.py` — `@skill`로 등록하는 능력들. 파일을 추가하면 자동으로 불러온다.
- 설정은 `config.json`(기본값) 위에 `config.local.json`(사용자 것, 커밋 안 함)을 덮어쓴다.

## 지켜야 할 것

- Claude 두뇌는 한 번의 실행 동안 시스템 프롬프트와 도구 목록을 바꾸지 않고, 대화 기록은 뒤에 덧붙이기만 한다.
  중간을 고치면 API가 이전 생각 블록을 거부한다. 앞부분을 잘라낼 때는 `_trim`처럼 생각 블록을 모두 지운다.
- 비서의 답은 소리로 읽힌다. 프롬프트와 스킬 결과 문구는 듣기 좋은 짧은 한국어로 쓴다.
- 되돌리기 어려운 스킬(컴퓨터 끄기 등)은 `confirm=`으로 실행 전에 사용자에게 묻게 한다.
- `.bat` 파일은 UTF-8, CRLF 줄바꿈이어야 한다(`.gitattributes`가 맞춰 준다). 괄호 블록 안에서 `echo`에 괄호를 쓰지 않는다.
