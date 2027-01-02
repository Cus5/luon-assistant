"""설정 파일(config.json)과 .env 파일을 읽는다."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    # 비서 이름이자 호출어. "자비스, 오늘 날씨 어때?" 처럼 부른다.
    name: str = "루온"
    # 음성 인식이 이름을 다르게 받아적는 경우를 대비한 추가 호출어.
    # 한 글자짜리("론")는 말의 맨 앞에 따로 나올 때만 이름으로 본다.
    wake_words: list[str] = field(default_factory=lambda: ["루온", "루 온", "luon", "ruon", "론"])
    # 이름과 발음이 한 군데만 다른 말(루원, 누온 등)도 이름으로 알아듣는다.
    wake_fuzzy: bool = True
    # 사용자를 부르는 호칭.
    user_title: str = "주인님"
    # 날씨 등을 물을 때 기본으로 쓰는 도시.
    city: str = "서울"

    # 두뇌 설정. main_brain이 "auto"면 키가 있는 AI 중 claude, gpt, gemini 순으로 고른다.
    main_brain: str = "auto"
    models: dict[str, str] = field(
        default_factory=lambda: {
            "claude": "claude-opus-5-6",
            "gpt": "gpt-6.3-astra",
            "gemini": "gemini-3.8-flash",
        }
    )
    # 회의에서 각 AI가 맡는 관점.
    roles: dict[str, str] = field(
        default_factory=lambda: {
            "claude": "논리의 빈틈과 위험을 따져 보는 신중한 검토자",
            "gpt": "실행하기 쉬운 방법과 새로운 아이디어를 내는 실용적인 조언자",
            "gemini": "사실과 수치가 맞는지 확인하는 꼼꼼한 조사자",
        }
    )
    council_timeout: float = 45.0
    # 아래 세 가지는 Claude가 두뇌일 때만 쓰인다.
    effort: str = "low"  # low / medium / high — 낮을수록 대답이 빠르다.
    use_fallback: bool = True
    web_search: bool = True

    # 귀(음성 인식) 설정. "google"은 가볍고 빠르지만 소리를 구글로 보낸다.
    # "whisper"는 내 컴퓨터에서만 처리한다(pip install faster-whisper 필요).
    stt_engine: str = "google"
    whisper_model: str = "small"
    # 답한 뒤 이 시간(초) 안에는 호출어 없이 이어서 말해도 듣는다.
    follow_up_seconds: float = 10.0
    # 말하다 이 시간(초)까지 쉬어도 한 문장으로 이어 듣는다. 천천히 말하는 사람이 쓰면 2.5~3으로 올린다.
    speech_pause_seconds: float = 1.8

    # 입(음성 합성) 설정. tts_engine이 "edge"면 키 없이 쓰는 기본 음성(아래 voice 세 줄)으로 말한다.
    # "gemini"면 GEMINI_API_KEY로 더 사람 같은 목소리를 내고, 안 될 때만 기본 음성으로 대신한다.
    tts_engine: str = "edge"
    voice: str = "ko-KR-InJoonNeural"
    voice_rate: str = "+6%"
    voice_pitch: str = "-6Hz"
    gemini_voice: str = "Leda"
    tts_model: str = "gemini-3.8-flash-tts"
    # Gemini 음성에게 주는 말하기 지시. 빠르기와 분위기를 말로 적는다.
    voice_style: str = "casual, warm, natural conversational Korean, like chatting with someone you know well, slightly brisk pace"
    # 말투. "butler"는 격식 있는 집사("~습니다"), "casual"은 편하게 이야기하는 말투("~해요").
    manner: str = "butler"
    # 말하는 중 끼어들기. "wake"는 이름을 부르면 멈추고, "voice"는 말소리가 나면 바로 멈춘다(헤드셋용). "off"는 끈다.
    barge_in: str = "wake"

    # 지금 듣고 있는지 알려 주는 장치들.
    hud: bool = True  # 상태 창
    hud_on_top: bool = True  # 상태 창을 다른 창 위에 항상 띄운다
    sound_cues: bool = True  # 듣기 시작/끝을 알리는 소리
    # 켜질 때 인사와 함께 시간·날씨를 알려 준다.
    startup_briefing: bool = True

    # 휴대폰 창구. 기본 주소 127.0.0.1은 이 컴퓨터 안에서만 열린다(밖에서는 Tailscale이 이어 준다).
    remote: bool = True
    remote_host: str = "127.0.0.1"
    remote_port: int = 8765

    # 데스크톱 창을 전체 화면으로 시작할지. F11로 작은 창과 오간다.
    hud_fullscreen: bool = True

    # 먼저 말 걸기. 배터리·디스크·메모리와 다가오는 일정을 지켜보다가 알릴 일이 생기면 먼저 말한다.
    proactive: bool = True
    watch_seconds: int = 60
    # 일정 시작 몇 분 전에 알릴지(0이면 알리지 않는다). 달력 주소(LUON_CALENDAR_ICS)를 넣었을 때만 쓰인다.
    calendar_reminder_minutes: int = 10
    # 카메라로 보기에 쓸 카메라 번호(보통 0이 기본 웹캠).
    camera_index: int = 0

    # 루온이 키보드와 마우스를 대신 움직여 다른 프로그램을 조작해도 되는지.
    pc_control: bool = True

    # 기억 설정.
    max_turns: int = 40
    recall_turns: int = 6

    data_dir: str = "data"
    morning_report: str = ""  # local JSON snapshot, opt in via config.local.json
    public_digest: bool = False
    project_folder: str = ""

    @property
    def data_path(self) -> Path:
        path = Path(self.data_dir)
        if not path.is_absolute():
            path = ROOT / path
        path.mkdir(parents=True, exist_ok=True)
        return path

    def all_wake_words(self) -> list[str]:
        words = [self.name, *self.wake_words]
        seen: list[str] = []
        for word in words:
            word = word.strip().lower()
            if word and word not in seen:
                seen.append(word)
        return seen


def _apply(config: Config, path: Path) -> None:
    if not path.exists():
        return
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path.name} 파일의 {exc.lineno}번째 줄 근처에 잘못 적힌 곳이 있어요. "
                         "쉼표나 따옴표가 빠지거나 남지 않았는지 확인해 주세요.") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name} 파일은 중괄호로 묶은 설정이어야 해요.")
    known = {f.name for f in fields(Config)}
    for key, value in raw.items():
        if key not in known:
            continue
        current = getattr(config, key)
        if isinstance(current, dict) and isinstance(value, dict):
            current.update(value)  # 일부만 적어도 나머지는 기본값이 남는다.
            continue
        if isinstance(current, list) and isinstance(value, str):
            value = [value]  # "wake_words": "루온"처럼 하나만 적은 경우. 그대로 두면 글자 하나하나가 호출어가 된다.
        elif isinstance(current, (int, float)) and not isinstance(current, bool) and isinstance(value, str):
            try:
                value = type(current)(float(value))  # "follow_up_seconds": "10"처럼 따옴표를 붙인 숫자
            except ValueError:
                raise ValueError(f"{path.name}의 {key}에는 숫자를 적어야 해요.") from None
        setattr(config, key, value)


def load_config(path: Path | None = None) -> Config:
    """config.json을 읽고, 그 옆에 config.local.json이 있으면 그 내용을 덮어씌운다.

    config.json은 업데이트 때 새 버전으로 바뀌므로, 내가 바꾼 설정은 config.local.json에 적는다.
    """
    path = path or ROOT / "config.json"
    config = Config()
    _apply(config, path)
    _apply(config, path.with_name("config.local.json"))
    return config


def load_env(path: Path | None = None) -> None:
    """.env 파일의 KEY=VALUE 줄을 환경 변수로 올린다. 이미 있는 값은 건드리지 않는다."""
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value
