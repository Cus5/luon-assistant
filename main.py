"""한국어 음성 비서 실행 파일.

    python main.py          마이크로 말하고 스피커로 듣는다
    python main.py --text   말하는 대신 키보드로 입력한다 (마이크 없이 시험할 때)
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from assistant.config import load_config, load_env  # noqa: E402

# "이제 그만"은 말을 끊을 때 흔히 하는 말이라 프로그램을 끄는 말에서 뺐다.
EXIT_WORDS = {"종료", "종료해", "종료해줘", "프로그램종료", "잘가", "잘자"}
# 컴퓨터 끄기, 문 열기, 파일 지우기 앞의 확인에 쓴다. 분명한 승낙만 '네'로 치고, 애매하면 하지 않는다.
YES_FIRST = {"네", "네네", "넵", "넹", "예", "옙", "응", "그래", "그래요", "좋아", "좋아요", "맞아", "맞아요",
             "그럼", "그럼요", "당연하지", "물론", "오케이", "ok", "okay", "yes"}
YES_ENDING = re.compile(r"(해줘|해줘요|해주세요|해주십시오|진행|진행해|진행해줘|진행해주세요|부탁해|부탁해요|부탁합니다|부탁드려요|"
                        r"실행|실행해|실행해줘|실행해주세요|그렇게해|그렇게해줘)$")
NO_WORDS = ("아니", "아뇨", "안돼", "안되", "안해", "안하", "취소", "하지마", "하지말", "말아", "말고", "됐어", "그만", "싫어",
            "나중", "필요없", "모르겠", "글쎄", "잠깐", "잠시", "놔둬", "냅둬", "그대로")

NO_KEY_HELP = """
AI를 쓰기 위한 키가 하나도 없습니다.

이 폴더의 ".env.example" 파일을 복사해서 이름을 ".env" 로 바꾸고,
가지고 있는 키를 적어 주세요. 셋 중 하나만 있어도 됩니다.

  ANTHROPIC_API_KEY=...   (Claude)
  OPENAI_API_KEY=...      (GPT)
  GEMINI_API_KEY=...      (Gemini)

키를 발급받는 곳은 README.md 에 적어 두었습니다.
"""


# 프로그램이 정해 두고 하는 말. 설정의 말투(manner)를 따른다.
LINES = {
    "butler": {
        "listening": "네, 듣고 있습니다.",
        "bye": "알겠습니다. 필요하시면 언제든 불러 주십시오.",
        "council": "다른 AI들과 상의해 보겠습니다.",
    },
    "casual": {
        "listening": "네, 듣고 있어요.",
        "bye": "네, 필요하면 언제든 불러 주세요.",
        "council": "다른 AI들이랑 상의해 볼게요.",
    },
}


def line(config, key: str) -> str:
    return LINES.get(config.manner, LINES["butler"])[key]


def squash(text: str) -> str:
    """띄어쓰기와 문장 부호를 없애 비교하기 쉽게 만든다."""
    return re.sub(r"[\s.,!?~]", "", text)


def is_yes(text: str) -> bool:
    flat = squash(text).lower()
    if not flat or "?" in text or "？" in text or any(word in flat for word in NO_WORDS):
        return False  # 되묻는 말("네?")도 승낙이 아니다
    first = re.sub(r"[\s.,!?~]+", " ", text).strip().lower().split(" ")[0]
    return first in YES_FIRST or flat in ("해", "해요", "하자") or bool(YES_ENDING.search(flat))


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

    def thinking(self) -> None:
        pass

    def close(self) -> None:
        pass


class VoiceChat:
    """마이크로 듣고 스피커로 답하는 방식.

    지금 듣고 있는지는 세 가지로 알려 준다: 상태 창(board), 알림음(sounds), 실행 창의 글.
    - 대기: 마이크는 켜져 있지만 이름을 불러야 반응한다.
    - 듣는 중: 이름을 불렀거나 방금 답한 직후라, 하는 말을 그대로 명령으로 받는다.
    """

    def __init__(self, config, ears, voice, timers, board, sounds):
        self.config = config
        self.ears = ears
        self.voice = voice
        self.timers = timers
        self.board = board
        self.sounds = sounds
        self.wake_words = config.all_wake_words()
        self.awake_until = 0.0
        self.was_awake = False
        self.speech_lock = threading.Lock()
        self.interrupted = ""  # 루온이 말하는 중에 끼어들어 한 말. 다음에 들을 때 먼저 돌려준다.
        ears.on_frame = self._on_frame
        ears.on_transcribing = lambda: board.set_state("recognizing")

    def _on_frame(self, level: float, hearing: bool) -> None:
        self.board.level = level
        self.board.hearing = hearing

    def say(self, text: str) -> None:
        print(f"{self.config.name}> {text}")
        self.board.reply = text
        self.board.set_state("speaking")
        from assistant.bargein import speak

        with self.speech_lock:
            heard = speak(
                self.voice, text, self.ears,
                mode=self.config.barge_in, wake_words=self.wake_words, fuzzy=self.config.wake_fuzzy,
            )
        # 방금 한 말이 마이크로 다시 들어온 것을 버리고, 잠시 동안은 이름을 안 불러도 듣는다.
        self.ears.flush()
        self.awake_until = time.time() + self.config.follow_up_seconds
        self.was_awake = True
        self.board.set_state("awake")
        if heard is not None:  # 말하는 중에 사용자가 끼어들었다
            self.sounds.play("wake")
            self.interrupted = heard

    def thinking(self) -> None:
        self.board.set_state("thinking")

    def listen(self) -> str | None:
        """호출어로 시작한 말(또는 대화가 이어지는 중의 말)을 돌려준다."""
        while True:
            if self.interrupted:
                rest, self.interrupted = self.interrupted, ""
                print(f"\n나> {rest}")
                self.board.heard = rest
                return rest
            self._announce_timers()
            awake = time.time() < self.awake_until
            if self.was_awake and not awake and not self.ears.detector.speaking:
                # 이어 듣는 시간이 끝났다. 내려가는 소리로 대기로 돌아감을 알린다.
                self.was_awake = False
                self.sounds.play("sleep")
            self.board.set_state("awake" if awake else "standby")
            try:
                heard = self.ears.listen(timeout=0.5)
            except ConnectionError as exc:
                print(f"  ({exc})")
                self.sounds.play("error")
                time.sleep(2)
                continue
            if not heard:
                continue
            called, rest = self._split(heard)
            if called and not rest:
                self.board.heard = heard
                self.sounds.play("wake")
                self.say(line(self.config, "listening"))
                continue
            if called or awake:
                self.sounds.play("wake" if called else "heard")
                print(f"\n나> {rest}")
                self.board.heard = rest
                self.board.ignored = ""
                return rest
            self.board.ignored = heard
            print(f"  (들었지만 부르지 않아 넘어감: {heard})")

    def _split(self, heard: str) -> tuple[bool, str]:
        from assistant.ears import split_wake_word

        return split_wake_word(heard, self.wake_words, self.config.wake_fuzzy)

    def _announce_timers(self) -> None:
        while not self.timers.announcements.empty():
            self.say(self.timers.announcements.get())

    def confirm(self, question: str) -> bool:
        self.say(question)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                # 질문이 끝나기 전에 끼어들어 답했으면 그 말을 답으로 받는다.
                heard, self.interrupted = self.interrupted or self.ears.listen(timeout=1.0), ""
            except ConnectionError:
                return False
            if heard:
                print(f"나> {heard}")
                self.board.heard = heard
                self.board.set_state("thinking")
                return is_yes(heard)
        self.board.set_state("thinking")
        return False

    def on_tool(self, name: str) -> None:
        print(f"  · {name} 사용 중…")
        if name == "consult_council":
            # 회의는 시간이 걸리므로, 기다리는 동안 무슨 일을 하는지 말해 준다.
            threading.Thread(target=self._say_aside, args=(line(self.config, "council"),), daemon=True).start()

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
    if isinstance(exc, (anthropic.APITimeoutError, openai.APITimeoutError)):
        return "AI의 답이 너무 오래 걸려서 끊겼습니다. 일을 조금 나눠서 다시 말씀해 주세요."
    if isinstance(exc, (anthropic.APIConnectionError, openai.APIConnectionError)):
        return "AI 서버에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요."
    return f"문제가 생겼습니다. {type(exc).__name__}"


def build(config, text_mode: bool, mute: bool):
    """설정에 맞춰 비서의 부품들을 조립한다."""
    from assistant import council as council_module
    from assistant.context import Context
    from assistant.memory import Memory
    from assistant.skills import load_skills
    from assistant.voice import IS_WINDOWS, make_voice as build_voice

    providers = council_module.available_providers()
    if not providers:
        print(NO_KEY_HELP)
        return None

    from assistant.skills import LEARNED_PREFIX
    from assistant.switchboard import Switchboard

    failed = load_skills(ROOT / "skills")
    learned_folder = config.data_path / "skills"
    learned = sorted(learned_folder.glob("*.py")) if learned_folder.is_dir() else []
    if learned:  # 루온이 스스로 만들어 둔 스킬들
        failed += load_skills(learned_folder, LEARNED_PREFIX)
    if failed:
        print(f"불러오지 못한 스킬 파일: {', '.join(failed)}")

    memory = Memory(config.data_path)
    ctx = Context(config, memory)
    members = council_module.make_members(config, providers)
    ctx.council_members = members
    if len(members) >= 2:
        council_module.register_council_skill(council_module.Council(members, config))
    main_key = council_module.pick_main(config, providers)
    main_member = next(m for m in members if m.key == main_key)

    from assistant.hud import Board
    from assistant.sounds import Sounds

    board = Board()
    make_voice = lambda: build_voice(config)  # noqa: E731
    voice = None if mute or not IS_WINDOWS else make_voice()
    if text_mode:
        chat = Console(config, voice)
    else:
        from assistant.ears import Ears, Transcriber

        ears = Ears(Transcriber(config.stt_engine, config.whisper_model), config.speech_pause_seconds)
        chat = VoiceChat(config, ears, voice or make_voice(), ctx.timers, board, Sounds(config.sound_cues))

    # 두뇌는 하나고 말을 거는 곳은 여럿(컴퓨터, 휴대폰)이라, 교환대를 사이에 둔다.
    desk = Switchboard(ctx, chat)
    desk.brain = council_module.make_brain(main_member, config, memory, ctx, desk.confirm, desk.on_tool)


    # 오래 걸리는 일을 뒤에서 맡을 두뇌. 묻고 답할 길이 없으니 확인이 필요한 일은 하지 않는다.
    ctx.make_worker = lambda worker_ctx: council_module.make_brain(
        main_member, worker_ctx.config, memory, worker_ctx, lambda question: False, lambda name: None
    )
    from assistant import watch

    watch.start(ctx)

    print(f"주 두뇌: {main_member.label} ({main_member.model})")
    if len(members) >= 2:
        print("회의 참여: " + ", ".join(f"{m.label} ({m.model})" for m in members))
    else:
        print("키가 하나뿐이라 회의 없이 혼자 답합니다. 다른 AI의 키를 .env에 추가하면 회의에 합류합니다.")
    print(f"기억해 둔 것: {len(memory.facts)}개, 스스로 배운 스킬: {len(learned)}개")
    return chat, desk, ctx, board


def start_remote(desk, config) -> None:
    """휴대폰에서 접속할 창구를 연다. 실패해도 비서는 그대로 쓴다."""
    if not config.remote:
        return
    try:
        from assistant.remote import Remote

        remote = Remote(desk, config, describe_error)
        remote.start()
    except OSError as exc:
        print(f"휴대폰 창구를 열지 못했습니다(포트 {config.remote_port}): {exc}")
        return
    print(f"휴대폰 창구: http://localhost:{remote.port} (비밀번호: {remote.password_source})")


BRIEFING_REQUEST = (
    "(사용자가 한 말이 아니라 프로그램이 보내는 알림입니다) 방금 켜졌습니다. 지금 시각에 어울리는 인사를 건네고, "
    "get_weather로 오늘 날씨를 확인해 한 문장으로 알려 준 뒤, 부르면 듣겠다고 짧게 덧붙이세요. 모두 합쳐 세 문장 이내로."
)


def briefing_request() -> str:
    """켜질 때 AI에게 보내는 부탁. 달력이 연결돼 있으면 오늘 일정도 알려 달라고 덧붙인다."""
    from assistant.skills import skill_module

    module = skill_module("calendar_mail")
    if module is None or not module.calendar_address():
        return BRIEFING_REQUEST
    return BRIEFING_REQUEST + " 달력이 연결돼 있으니 get_calendar로 오늘 일정도 확인해, 있으면 한 문장으로 덧붙이세요(없으면 말하지 않습니다)."


def greet(chat, brain, config, text_mode: bool) -> None:
    """켜질 때의 첫마디. 브리핑이 켜져 있으면 AI가 인사와 날씨를 전한다."""
    plain = f"{config.name}입니다. " + ("무엇을 도와드릴까요?" if text_mode else "이름을 부르시면 듣겠습니다.")
    if not config.startup_briefing:
        chat.say(plain)
        return
    chat.thinking()
    try:
        chat.say(brain.ask(briefing_request(), log=False))
    except Exception as exc:
        print(f"  (오류: {type(exc).__name__}: {exc})")
        chat.say(f"{plain} 다만 AI 연결에 문제가 있습니다. {describe_error(exc)}")


def run(chat, brain, ctx, config, text_mode: bool) -> None:
    if not text_mode:
        chat.sounds.play("boot")
        chat.ears.flush()
    greet(chat, brain, config, text_mode)
    while True:
        if text_mode:
            while not ctx.timers.announcements.empty():
                chat.say(ctx.timers.announcements.get())
        text = chat.listen()
        if not text:
            continue
        if squash(text) in EXIT_WORDS:
            chat.say(line(config, "bye"))
            return
        chat.thinking()
        try:
            reply = brain.ask(text)
        except Exception as exc:
            print(f"  (오류: {type(exc).__name__}: {exc})")
            reply = describe_error(exc)
        chat.say(reply)


def run_with_window(chat, brain, ctx, config, board) -> None:
    """상태 창을 띄우고, 비서는 뒤에서 따로 돌린다. 창을 닫으면 비서도 끝난다."""
    try:
        from assistant.hud import Hud

        hud = Hud(board, config.name, config.hud_on_top)
    except Exception as exc:
        print(f"  (상태 창을 띄우지 못해 창 없이 실행합니다: {type(exc).__name__}: {exc})")
        run(chat, brain, ctx, config, False)
        return

    def worker():
        try:
            run(chat, brain, ctx, config, False)
        except Exception:
            import traceback

            traceback.print_exc()
        finally:
            board.closed = True

    threading.Thread(target=worker, daemon=True).start()
    hud.run()


def main() -> int:
    parser = argparse.ArgumentParser(description="한국어 음성 비서")
    parser.add_argument("--text", action="store_true", help="말하는 대신 키보드로 입력한다")
    parser.add_argument("--mute", action="store_true", help="--text와 함께 쓰면 소리 없이 글로만 답한다")
    parser.add_argument("--no-hud", action="store_true", help="상태 창을 띄우지 않는다")
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    load_env()
    try:
        config = load_config()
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
    chat, brain, ctx, board = built
    start_remote(brain, config)
    try:
        if args.text or args.no_hud or not config.hud:
            run(chat, brain, ctx, config, args.text)
        else:
            run_with_window(chat, brain, ctx, config, board)
    except KeyboardInterrupt:
        print("\n종료합니다.")
    finally:
        chat.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
