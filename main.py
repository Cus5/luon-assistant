"""한국어 음성 비서 실행 파일.

    python main.py          마이크로 말하고 스피커로 듣는다
    python main.py --text   말하는 대신 키보드로 입력한다 (마이크 없이 시험할 때)
"""

from __future__ import annotations

import argparse
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from assistant.config import load_config, load_env  # noqa: E402

EXIT_WORDS = {"종료", "종료해", "종료해줘", "프로그램종료", "이제그만", "잘가", "잘자"}
YES_WORDS = ("네", "예", "응", "그래", "좋아", "맞아", "해줘", "해주세요", "진행", "부탁")
NO_WORDS = ("아니", "안돼", "안해", "취소", "하지마", "됐어", "그만", "싫어")

NO_KEY_HELP = """
AI를 쓰기 위한 키가 하나도 없습니다.

이 폴더의 ".env.example" 파일을 복사해서 이름을 ".env" 로 바꾸고,
가지고 있는 키를 적어 주세요. 셋 중 하나만 있어도 됩니다.

  ANTHROPIC_API_KEY=...   (Claude)
  OPENAI_API_KEY=...      (GPT)
  GEMINI_API_KEY=...      (Gemini)

키를 발급받는 곳은 README.md 에 적어 두었습니다.
"""


def squash(text: str) -> str:
    """띄어쓰기와 문장 부호를 없애 비교하기 쉽게 만든다."""
    return re.sub(r"[\s.,!?~]", "", text)


def is_yes(text: str) -> bool:
    flat = squash(text)
    if any(word in flat for word in NO_WORDS):
        return False
    return any(word in flat for word in YES_WORDS)


class Console:
    """키보드로 묻고 화면으로 답하는 방식. 스피커가 있으면 소리로도 읽어 준다."""

    def __init__(self, config, voice=None):
        self.config = config
        self.voice = voice

    def listen(self) -> str | None:
        try:
            return input("\n나> ").strip() or None
        except EOFError:
            return "종료"

    def say(self, text: str) -> None:
        print(f"{self.config.name}> {text}")
        if self.voice:
            self.voice.say(text)

    def confirm(self, question: str) -> bool:
        self.say(question)
        return is_yes(input("  (네/아니요)> "))

    def on_tool(self, name: str) -> None:
        print(f"  · {name} 사용 중…")

    def close(self) -> None:
        pass


class VoiceChat:
    """마이크로 듣고 스피커로 답하는 방식."""

    def __init__(self, config, ears, voice, timers):
        self.config = config
        self.ears = ears
        self.voice = voice
        self.timers = timers
        self.wake_words = config.all_wake_words()
        self.awake_until = 0.0
        self.speech_lock = threading.Lock()

    def say(self, text: str) -> None:
        print(f"{self.config.name}> {text}")
        with self.speech_lock:
            self.voice.say(text)
        # 방금 한 말이 마이크로 다시 들어온 것을 버리고, 잠시 동안은 이름을 안 불러도 듣는다.
        self.ears.flush()
        self.awake_until = time.time() + self.config.follow_up_seconds

    def listen(self) -> str | None:
        """호출어로 시작한 말(또는 대화가 이어지는 중의 말)을 돌려준다."""
        while True:
            self._announce_timers()
            try:
                heard = self.ears.listen(timeout=1.0)
            except ConnectionError as exc:
                print(f"  ({exc})")
                time.sleep(2)
                continue
            if not heard:
                continue
            called, rest = self._split(heard)
            if called and not rest:
                self.say("네, 말씀하세요.")
                continue
            if called or time.time() < self.awake_until:
                print(f"\n나> {rest}")
                return rest
            print(f"  (들었지만 부르지 않아 넘어감: {heard})")

    def _split(self, heard: str) -> tuple[bool, str]:
        from assistant.ears import split_wake_word

        return split_wake_word(heard, self.wake_words)

    def _announce_timers(self) -> None:
        while not self.timers.announcements.empty():
            self.say(self.timers.announcements.get())

    def confirm(self, question: str) -> bool:
        self.say(question)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                heard = self.ears.listen(timeout=1.0)
            except ConnectionError:
                return False
            if heard:
                print(f"나> {heard}")
                return is_yes(heard)
        return False

    def on_tool(self, name: str) -> None:
        print(f"  · {name} 사용 중…")
        if name == "consult_council":
            # 회의는 시간이 걸리므로, 기다리는 동안 무슨 일을 하는지 말해 준다.
            threading.Thread(target=self._say_aside, args=("다른 AI들과 상의해 보겠습니다.",), daemon=True).start()

    def _say_aside(self, text: str) -> None:
        with self.speech_lock:
            self.voice.say(text)

    def close(self) -> None:
        self.ears.close()


def describe_error(exc: Exception) -> str:
    """오류를 사용자가 무엇을 하면 되는지 알 수 있는 말로 바꾼다."""
    import anthropic
    import openai

    if isinstance(exc, (anthropic.AuthenticationError, openai.AuthenticationError)):
        return "AI 키가 올바르지 않습니다. .env 파일의 키를 확인해 주세요."
    if isinstance(exc, (anthropic.BadRequestError, openai.BadRequestError)):
        if "API key" in str(getattr(exc, "body", "")):
            return "AI 키가 올바르지 않습니다. .env 파일의 키를 확인해 주세요."
        return "AI가 요청을 받아들이지 않았습니다. config.json의 모델 이름과 설정을 확인해 주세요."
    if isinstance(exc, (anthropic.PermissionDeniedError, openai.PermissionDeniedError)):
        return "이 키로는 해당 AI 모델을 쓸 권한이 없습니다."
    if isinstance(exc, (anthropic.NotFoundError, openai.NotFoundError)):
        return "AI 모델 이름을 찾지 못했습니다. config.json의 models 항목을 확인해 주세요."
    if isinstance(exc, (anthropic.RateLimitError, openai.RateLimitError)):
        return "AI 사용량 한도에 걸렸습니다. 잠시 뒤에 다시 말씀해 주세요."
    if isinstance(exc, (anthropic.APIStatusError, openai.APIStatusError)):
        return f"AI 서버가 오류를 돌려줬습니다. 오류 번호는 {exc.status_code}입니다."
    if isinstance(exc, (anthropic.APIConnectionError, openai.APIConnectionError)):
        return "AI 서버에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요."
    return f"문제가 생겼습니다. {type(exc).__name__}"


def build(config, text_mode: bool, mute: bool):
    """설정에 맞춰 비서의 부품들을 조립한다."""
    from assistant import council as council_module
    from assistant.context import Context
    from assistant.memory import Memory
    from assistant.skills import load_skills
    from assistant.voice import IS_WINDOWS, Voice

    providers = council_module.available_providers()
    if not providers:
        print(NO_KEY_HELP)
        return None

    failed = load_skills(ROOT / "skills")
    if failed:
        print(f"불러오지 못한 스킬 파일: {', '.join(failed)}")

    memory = Memory(config.data_path)
    ctx = Context(config, memory)
    members = council_module.make_members(config, providers)
    if len(members) >= 2:
        council_module.register_council_skill(council_module.Council(members, config))
    main_key = council_module.pick_main(config, providers)
    main_member = next(m for m in members if m.key == main_key)

    voice = None if mute or not IS_WINDOWS else Voice(config.voice, config.voice_rate)
    if text_mode:
        chat = Console(config, voice)
    else:
        from assistant.ears import Ears, Transcriber

        if voice is None:
            voice = Voice(config.voice, config.voice_rate)
        chat = VoiceChat(config, Ears(Transcriber(config.stt_engine, config.whisper_model)), voice, ctx.timers)

    brain = council_module.make_brain(main_member, config, memory, ctx, chat.confirm, chat.on_tool)

    print(f"주 두뇌: {main_member.label} ({main_member.model})")
    if len(members) >= 2:
        print("회의 참여: " + ", ".join(f"{m.label} ({m.model})" for m in members))
    else:
        print("키가 하나뿐이라 회의 없이 혼자 답합니다. 다른 AI의 키를 .env에 추가하면 회의에 합류합니다.")
    print(f"기억해 둔 것: {len(memory.facts)}개")
    return chat, brain, ctx


def run(chat, brain, ctx, config, text_mode: bool) -> None:
    if text_mode:
        chat.say(f"{config.name}입니다. 무엇을 도와드릴까요?")
    else:
        chat.say(f"{config.name}입니다. 이름을 부르고 말씀하세요.")
    while True:
        if text_mode:
            while not ctx.timers.announcements.empty():
                chat.say(ctx.timers.announcements.get())
        text = chat.listen()
        if not text:
            continue
        if squash(text) in EXIT_WORDS:
            chat.say("알겠습니다. 다음에 또 불러 주세요.")
            return
        try:
            reply = brain.ask(text)
        except Exception as exc:
            print(f"  (오류: {type(exc).__name__}: {exc})")
            reply = describe_error(exc)
        chat.say(reply)


def main() -> int:
    parser = argparse.ArgumentParser(description="한국어 음성 비서")
    parser.add_argument("--text", action="store_true", help="말하는 대신 키보드로 입력한다")
    parser.add_argument("--mute", action="store_true", help="--text와 함께 쓰면 소리 없이 글로만 답한다")
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    load_env()
    config = load_config()
    try:
        built = build(config, args.text, args.mute)
    except ValueError as exc:
        print(f"설정 오류: {exc}")
        return 1
    except Exception as exc:
        if args.text:
            raise
        print(f"마이크나 음성 인식을 준비하지 못했습니다: {type(exc).__name__}: {exc}")
        print("마이크 연결을 확인하거나, 'python main.py --text'로 키보드 입력을 써 보세요.")
        return 1
    if built is None:
        return 1
    chat, brain, ctx = built
    try:
        run(chat, brain, ctx, config, args.text)
    except KeyboardInterrupt:
        print("\n종료합니다.")
    finally:
        chat.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
