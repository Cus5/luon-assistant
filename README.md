# 루온 — 한국어 음성 비서

이름을 부르고 말하면 듣고, 생각하고, 컴퓨터를 다루고, 목소리로 답하는 Windows용 개인 비서입니다.
Claude, GPT, Gemini 가운데 키를 넣은 AI를 자동으로 쓰고, 어려운 질문은 여러 AI가 회의해서 답합니다.

## 설치 (처음 한 번)

1. [python.org](https://www.python.org/downloads/)에서 파이썬을 설치합니다. 첫 화면의 **Add python.exe to PATH**를 꼭 체크하세요.
2. 이 폴더의 `설치.bat`을 더블클릭합니다.
3. 메모장이 열리면 가지고 있는 AI 키를 `=` 뒤에 붙여 넣고 저장합니다. 하나만 있어도 됩니다.

| AI | 키 받는 곳 | 비용 |
|---|---|---|
| Claude | https://platform.claude.com | 쓴 만큼 유료 |
| GPT | https://platform.openai.com/api-keys | 쓴 만큼 유료 |
| Gemini | https://aistudio.google.com/apikey | 요금제는 발급 화면에서 확인 |

Claude는 키 대신 로그인으로도 쓸 수 있습니다: `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart`

## 사용

- `실행.bat` — 마이크로 대화합니다. **"루온, 오늘 날씨 어때?"**처럼 이름을 먼저 부릅니다.
  답을 들은 뒤 8초 동안은 이름 없이 이어서 말해도 됩니다.
- `실행-키보드.bat` — 말 대신 키보드로 입력합니다. 마이크 없이 시험할 때 씁니다.
- 끝내려면 "루온, 종료"라고 하거나 창을 닫습니다.

### 할 수 있는 일

| 이렇게 말하면 | 이렇게 합니다 |
|---|---|
| "메모장 켜 줘", "카카오톡 열어 줘" | 설치된 프로그램 실행 |
| "유튜브에서 재즈 찾아 줘", "네이버 열어 줘" | 브라우저에서 검색·사이트 열기 |
| "소리 좀 줄여 줘", "다음 곡" | 볼륨, 재생/일시정지, 곡 넘기기 |
| "내일 서울 날씨 어때?" | 날씨와 사흘 예보 |
| "10분 뒤에 알려 줘" | 타이머 (시간이 되면 먼저 말을 겁니다) |
| "우유 사야 한다고 적어 줘", "메모 읽어 줘" | 메모 (`data/notes.md`) |
| "화면 좀 봐 줘, 이거 뭐야?" | 화면을 캡처해서 보고 설명 |
| "나 매운 거 못 먹어, 기억해" | 장기 기억 (`data/memory.json`) |
| "요즘 뉴스 뭐 있어?" | 웹 검색 (Claude가 주 두뇌일 때만) |
| "이직할지 말지 고민이야" | 여러 AI와 회의 후 결론 (키가 2개 이상일 때) |
| "컴퓨터 꺼 줘", "화면 잠가 줘" | 종료(한 번 더 물어봄), 잠금 |

### 점점 발전하는 방식

- **기억**: 대화하다 알게 된 사용자의 취향과 사실을 스스로 저장하고, 다음 실행 때도 알고 있습니다.
- **이어지는 대화**: 껐다 켜도 지난 대화의 마지막 몇 마디를 이어 갑니다.
- **AI 추가**: `.env`에 다른 AI의 키를 더 적으면 다음 실행부터 회의에 합류합니다.
- **스킬 추가**: `skills` 폴더에 파일을 넣으면 새 능력이 됩니다 (아래 참고).

## 설정 (`config.json`)

| 항목 | 뜻 |
|---|---|
| `name`, `wake_words` | 비서 이름과, 음성 인식이 이름을 잘못 받아 적을 때를 위한 비슷한 발음들 |
| `user_title` | 비서가 나를 부르는 호칭 |
| `city` | 날씨의 기본 지역 |
| `main_brain` | `auto`(Claude → GPT → Gemini 순), 또는 `claude` / `gpt` / `gemini` |
| `models` | AI별 모델 이름. 모델을 찾지 못한다는 오류가 나면 여기를 고칩니다 |
| `effort` | Claude의 생각 깊이. `low`가 가장 빠르고 `high`가 가장 신중합니다 |
| `stt_engine` | `google`(빠름, 소리가 구글로 전송됨) 또는 `whisper`(내 PC에서만 처리) |
| `voice` | 목소리. 남성 `ko-KR-InJoonNeural`, 여성 `ko-KR-SunHiNeural` |

이름을 불러도 반응이 없으면 실행 창에 찍히는 "들었지만 부르지 않아 넘어감: …" 줄을 보고,
거기 적힌 대로 `wake_words`에 추가하세요.

`whisper`를 쓰려면 이 폴더에서 `.venv\Scripts\python.exe -m pip install faster-whisper`를 한 번 실행합니다.

## 스킬 추가하기

`skills` 폴더에 파이썬 파일을 만들고 함수를 `@skill`로 감싸면 됩니다.

```python
from assistant.skills import skill

@skill(
    "roll_dice",
    "주사위를 굴려 1부터 6 사이의 수를 뽑는다.",
)
def roll_dice(ctx):
    import random
    return f"{random.randint(1, 6)}이 나왔습니다."
```

설명 문장을 보고 AI가 언제 쓸지 스스로 판단합니다. 입력을 받는 예는 `skills/memory_skills.py`에 있습니다.

## 알아둘 점

- **마이크 소리**: 기본 설정에서는 마이크에 들어온 말소리가 글로 바뀌기 위해 구글로 전송됩니다. 이름을 부르지 않은 말도 포함됩니다.
- **대화 내용**: 질문과 대화는 답을 만들기 위해 주 두뇌 AI 회사로, 회의를 열면 참여한 모든 AI 회사로 전송됩니다. 화면 캡처는 화면을 봐 달라고 했을 때만 보냅니다.
- **목소리**: 마이크로소프트 Edge의 읽어 주기 음성을 씁니다. 인터넷이 끊기면 Windows 내장 음성으로 바뀝니다.
- **Claude 기본 모델**: `claude-opus-5-6`은 30일 데이터 보관이 켜진 계정에서 동작합니다. 안전 장치가 요청을 막으면 다른 Claude 모델이 대신 답하도록 해 두었습니다(`"use_fallback": false`로 끌 수 있음).
- **GPT·Gemini가 주 두뇌일 때**: 웹 검색 기능이 없습니다.
- 비서가 자기 목소리를 듣지 않도록, 말하는 동안에는 마이크를 듣지 않습니다. 그래서 말을 중간에 끊을 수는 없습니다.

## 검사

`tests` 폴더에 인터넷·마이크 없이 도는 검사가 있습니다.

```bash
.venv\Scripts\python.exe -m pip install pytest
```

```bash
.venv\Scripts\python.exe -m pytest tests
```
