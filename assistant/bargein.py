"""끼어들기: 비서가 말하는 동안에도 마이크를 듣다가, 사용자가 끼어들면 하던 말을 멈춘다.

방식은 두 가지다.
- "wake": 이름을 부르면 멈춘다. 스피커 소리가 마이크로 다시 들어오는 환경에서도 쓸 수 있다.
- "voice": 말소리가 나면 바로 멈추고 그 말을 명령으로 받는다. 스피커 소리가 마이크에 안 들어가는 헤드셋용이다.
"""

from __future__ import annotations

import queue
import re
import threading
from difflib import SequenceMatcher

from .ears import UtteranceDetector, split_wake_word

MODES = ("wake", "voice")
# 이 말로 끼어들면 새 요청이 아니라 그냥 멈추라는 뜻이다.
STOP_WORDS = {"그만", "그만해", "그만해줘", "멈춰", "멈춰줘", "조용", "조용히", "조용히해", "조용히해줘", "됐어", "됐어요", "스톱", "stop", "잠깐", "잠깐만"}


def _squash(text: str) -> str:
    return re.sub(r"[\s.,!?~…]", "", text).lower()


def is_echo(heard: str, spoken: str) -> bool:
    """들린 말이 비서가 하던 말 그대로인지 본다. 스피커 소리가 마이크로 되돌아온 것을 걸러 낸다."""
    heard, spoken = _squash(heard), _squash(spoken)
    if not heard:
        return True
    blocks = SequenceMatcher(None, heard, spoken, autojunk=False).get_matching_blocks()
    # 한 글자씩 우연히 겹치는 것은 세지 않는다.
    same = sum(block.size for block in blocks if block.size >= 2)
    return same / len(heard) >= 0.6


def speak(voice, text: str, ears=None, *, mode: str = "wake", wake_words=(), fuzzy: bool = True, should_stop=None):
    """voice로 text를 말한다.

    끝까지 말했으면 None을, 사용자가 끼어들었으면 그때 한 말(이름만 불렀으면 "")을 돌려준다.
    should_stop()이 참이 되면(키를 눌렀거나 글로 새 요청을 보냈을 때) 조용히 멈추고 None을 돌려준다.
    """
    stop = getattr(voice, "stop", None)
    listening = ears is not None and mode in MODES
    if stop is None or not (listening or should_stop):
        voice.say(text)
        return None

    done = threading.Event()

    def run() -> None:
        try:
            voice.say(text)
        finally:
            done.set()

    threading.Thread(target=run, daemon=True).start()

    playing = getattr(voice, "playing", None)
    detector = None
    if listening:
        # 이름만 찾을 때는 짧게 끊어 자주 확인하고, 말을 통째로 받을 때는 평소 듣기와 같은 기준을 쓴다.
        detector = UtteranceDetector(start_frames=6) if mode == "voice" else UtteranceDetector(end_silence_ms=400, max_ms=3000)
        ears.flush()  # 생각하는 동안 쌓인 소리는 버린다
    heard = None
    cut = False  # 말소리를 듣고 이미 말을 끊었는가
    while True:
        if should_stop and should_stop():
            stop()
            break
        if done.is_set() and not (cut and detector.speaking):
            break
        if not listening:
            done.wait(0.05)
            continue
        try:
            frame = ears.queue.get(timeout=0.05)
        except queue.Empty:
            continue
        if not cut and playing is not None and not playing.is_set():
            # 소리가 나가기 전에는 듣지 않는다. 그래야 감지기가 스피커 소리 크기를 기준으로 잡는다.
            continue
        audio = detector.feed(frame)
        if mode == "voice" and detector.speaking and not cut:
            stop()
            cut, heard = True, ""
        if audio is None:
            continue
        try:
            words = ears.transcriber.transcribe(audio)
        except ConnectionError:
            words = ""
        echo = is_echo(words, text)
        called, rest = split_wake_word(words, list(wake_words), fuzzy) if words else (False, "")
        if not called and _squash(words) in STOP_WORDS:
            words = ""
        if _squash(rest) in STOP_WORDS:
            rest = ""
        if cut:
            heard = "" if echo else (rest if called else words)
            break
        if called and not echo:
            stop()
            heard = rest
            break
    done.wait(5)
    return heard
