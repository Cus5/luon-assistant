"""목소리와 끼어들기 검사. 인터넷, 마이크, 스피커 없이 돈다."""

import base64
import json
import queue
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from assistant import bargein  # noqa: E402
from assistant import voice as voice_module  # noqa: E402
from assistant.bargein import is_echo, speak  # noqa: E402
from assistant.brain import ClaudeBrain  # noqa: E402
from assistant.config import Config  # noqa: E402
from assistant.context import Context, Timers  # noqa: E402
from assistant.ears import FRAME_SAMPLES  # noqa: E402
from assistant.memory import Memory  # noqa: E402
from assistant.voice import Voice, gemini_audio, make_voice, split_first_sentence  # noqa: E402

WAKE = ["루온"]


# ---- 목소리 -----------------------------------------------------------------


def sse(*events):
    lines = []
    for event in events:
        lines += [b"event: step.delta\n", ("data: " + (event if isinstance(event, str) else json.dumps(event)) + "\n").encode(), b"\n"]
    return lines


def audio_event(data: bytes):
    return {"event_type": "step.delta", "delta": {"type": "audio", "sample_rate": 24000, "data": base64.b64encode(data).decode()}}


class FakeResponse(list):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSpeaker:
    def __init__(self, on_write=None):
        self.written, self.calls, self.on_write = b"", [], on_write

    def write(self, data):
        self.written += bytes(data)
        if self.on_write:
            self.on_write()

    def stop(self):
        self.calls.append("stop")

    def abort(self):
        self.calls.append("abort")

    def close(self):
        self.calls.append("close")


@pytest.fixture
def gemini(monkeypatch):
    """Gemini 음성으로 말하는 Voice와, 가짜 서버 응답·스피커를 준비한다."""
    monkeypatch.setattr(voice_module, "IS_WINDOWS", True)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    box = NS(lines=[], requests=[], speaker=FakeSpeaker(), edge=[], error=None)

    def urlopen(request, timeout=None):
        box.requests.append(request)
        if box.error:
            raise box.error
        return FakeResponse(box.lines)

    monkeypatch.setattr(voice_module.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(voice_module, "open_speaker", lambda rate: box.speaker)
    box.voice = Voice(engine="gemini", gemini_voice="Leda", style="편하게")
    monkeypatch.setattr(box.voice, "_say_edge", box.edge.append)
    return box


def test_long_answers_split_after_the_first_sentence():
    assert split_first_sentence("네, 켰어요.") == ["네, 켰어요."]
    long = "오늘은 대체로 맑아요. 다만 저녁부터는 기온이 3.5도까지 내려가니 겉옷을 챙기세요. 우산은 필요 없어요."
    first, rest = split_first_sentence(long)
    assert first == "오늘은 대체로 맑아요." and rest.startswith("다만") and "3.5도" in rest


def test_gemini_stream_keeps_only_audio():
    lines = sse({"event_type": "interaction.created"}, audio_event(b"\x01\x02"), {"delta": {"type": "text", "text": "x"}}, "[DONE]")
    assert list(gemini_audio(lines)) == [(24000, b"\x01\x02")]
    with pytest.raises(RuntimeError):
        list(gemini_audio(sse({"error": {"message": "quota"}})))


def test_gemini_voice_plays_the_stream(gemini):
    big, small = b"\x01\x00" * 9000, b"\x02\x00" * 10 + b"\x03"  # 끝의 홀수 바이트는 반쪽짜리라 버린다
    gemini.lines = sse(audio_event(big), audio_event(small), "[DONE]")
    gemini.voice.say("**안녕**하세요")
    body = json.loads(gemini.requests[0].data)
    assert body["model"] == "gemini-3.8-flash-tts" and body["stream"] is True
    assert body["generation_config"] == {"speech_config": [{"voice": "Leda"}]}
    part = body["input"][0]["content"][0]
    assert part["text"] == "안녕하세요" and part["annotations"][0]["style"] == "편하게"
    assert gemini.speaker.written == big + small[:-1]
    assert gemini.speaker.calls == ["stop", "close"]
    assert not gemini.voice.playing.is_set() and gemini.edge == []


def test_short_gemini_answer_still_plays(gemini):
    gemini.lines = sse(audio_event(b"\x05\x00" * 50), "[DONE]")
    gemini.voice.say("네")
    assert gemini.speaker.written == b"\x05\x00" * 50


def test_stop_cuts_gemini_speech(gemini):
    chunk = b"\x01\x00" * 9000
    gemini.lines = sse(audio_event(chunk), audio_event(chunk), audio_event(chunk))
    gemini.speaker.on_write = gemini.voice.stop
    gemini.voice.say("긴 이야기")
    assert gemini.speaker.written == chunk
    assert gemini.speaker.calls == ["abort", "close"]


def test_gemini_failure_falls_back_to_the_free_voice(gemini):
    gemini.error = OSError("HTTP Error 429")
    gemini.voice.say("첫 번째")
    gemini.voice.say("두 번째")
    assert gemini.edge == ["첫 번째", "두 번째"]
    assert len(gemini.requests) == 1  # 한 번 실패하면 한동안은 묻지 않고 기본 음성을 쓴다


def test_gemini_daily_limit_rests_longer_and_says_why(gemini, capsys):
    import io
    import urllib.error

    body = json.dumps({"error": {"message": "limit: 10 requests per day on Free Tier"}}).encode()
    gemini.error = urllib.error.HTTPError("https://example.invalid", 429, "Too Many Requests", {}, io.BytesIO(body))
    gemini.voice.say("안녕")
    assert gemini.edge == ["안녕"]
    assert gemini.voice._gemini_off_until - time.time() > 3000
    assert "10 requests per day" in capsys.readouterr().out


def test_gemini_without_a_key_uses_the_free_voice(gemini, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    gemini.voice.say("안녕")
    assert gemini.edge == ["안녕"] and gemini.requests == []


def test_voice_is_built_from_config():
    voice = make_voice(Config(tts_engine="gemini", gemini_voice="Kore"))
    assert (voice.engine, voice.gemini_voice, voice.voice) == ("gemini", "Kore", "ko-KR-InJoonNeural")
    assert Config().tts_engine == "edge"  # 키가 없어도 되는 음성이 기본이다


# ---- 말투 -------------------------------------------------------------------


def test_manner_changes_the_tone_instructions(tmp_path):
    def system(**changes):
        config = Config(data_dir=str(tmp_path), **changes)
        memory = Memory(tmp_path)
        return ClaudeBrain(NS(), config, memory, Context(config, memory), lambda q: True, model="m").system

    assert "격식 있는 존댓말" in system() and "~해요" not in system()
    casual = system(manner="casual")
    assert "~해요" in casual and "격식 있는 존댓말" not in casual
    assert "격식 있는 존댓말" in system(manner="없는말투")
    assert "{manner}" not in casual


# ---- 끼어들기 ---------------------------------------------------------------

QUIET = np.full(FRAME_SAMPLES, 20, dtype=np.int16)
LOUD = np.full(FRAME_SAMPLES, 6000, dtype=np.int16)
UTTERANCE = [QUIET] * 20 + [LOUD] * 15 + [QUIET] * 40


class FakeVoice:
    """소리가 나가기 시작하면 마이크에 frames가 들어오게 한다."""

    def __init__(self, ears=None, frames=(), seconds=3.0):
        self.playing, self.halt = threading.Event(), threading.Event()
        self.ears, self.frames, self.seconds = ears, frames, seconds
        self.stopped = False

    def say(self, text):
        self.playing.set()
        for frame in self.frames:
            self.ears.queue.put(frame)
        self.stopped = self.halt.wait(self.seconds)
        self.playing.clear()

    def stop(self):
        self.halt.set()


def make_ears(*heard):
    answers = list(heard)
    return NS(queue=queue.Queue(), flush=lambda: None, transcriber=NS(transcribe=lambda audio: answers.pop(0)))


def test_echo_of_own_speech_is_recognised():
    spoken = "루온입니다. 오늘은 대체로 맑고 조금 쌀쌀해요."
    assert is_echo("오늘은 대체로 맑고", spoken) and is_echo("루온입니다", spoken) and is_echo("", spoken)
    assert not is_echo("루온 내일 날씨 알려 줘", spoken)


def test_calling_the_name_stops_the_speech():
    ears = make_ears("루온 내일 날씨는")
    voice = FakeVoice(ears, UTTERANCE)
    started = time.time()
    assert speak(voice, "오늘은 맑아요.", ears, mode="wake", wake_words=WAKE) == "내일 날씨는"
    assert voice.stopped and time.time() - started < 2


@pytest.mark.parametrize("heard", ["루온", "루온 그만", "루온아 잠깐만"])
def test_name_alone_or_a_stop_word_just_stops(heard):
    ears = make_ears(heard)
    voice = FakeVoice(ears, UTTERANCE)
    assert speak(voice, "오늘은 맑아요.", ears, mode="wake", wake_words=WAKE) == ""
    assert voice.stopped


def test_other_talk_and_own_echo_do_not_interrupt():
    ears = make_ears("텔레비전 소리", "루온입니다 오늘은 맑아요")
    voice = FakeVoice(ears, UTTERANCE * 2, seconds=0.6)
    assert speak(voice, "루온입니다. 오늘은 맑아요.", ears, mode="wake", wake_words=WAKE) is None
    assert not voice.stopped


def test_voice_mode_stops_as_soon_as_someone_talks():
    ears = make_ears("내일 날씨 알려 줘")
    voice = FakeVoice(ears, UTTERANCE)
    assert speak(voice, "오늘은 맑아요.", ears, mode="voice", wake_words=WAKE) == "내일 날씨 알려 줘"
    assert voice.stopped


def test_key_press_or_new_request_stops_quietly():
    voice = FakeVoice()
    pressed = iter([False, False, True])
    assert speak(voice, "긴 이야기", None, should_stop=lambda: next(pressed)) is None
    assert voice.stopped


def test_without_barge_in_the_voice_is_called_directly():
    spoken = []
    assert speak(NS(say=spoken.append), "안녕", make_ears(), mode="wake") is None  # 멈출 줄 모르는 목소리
    voice = FakeVoice(seconds=0.01)
    assert speak(voice, "안녕", make_ears(), mode="off") is None
    assert spoken == ["안녕"] and not voice.stopped


def test_voice_chat_takes_the_interruption_as_the_next_request(monkeypatch):
    import main as main_module
    from assistant.hud import Board

    cues = []
    ears = NS(detector=NS(speaking=False), flush=lambda: None, listen=lambda timeout=1.0: pytest.fail("이미 들은 말이 있다"))
    chat = main_module.VoiceChat(Config(), ears, NS(say=lambda text: None), Timers(), Board(), NS(play=cues.append))
    monkeypatch.setattr(bargein, "speak", lambda voice, text, ears, **kw: "내일 날씨는")
    chat.say("오늘은 맑습니다.")
    assert cues == ["wake"] and chat.listen() == "내일 날씨는"
    monkeypatch.setattr(bargein, "speak", lambda voice, text, ears, **kw: "아니 하지 마")
    assert chat.confirm("지울까요?") is False


def test_window_session_queues_the_interruption(tmp_path, monkeypatch):
    from ui import session as session_module

    s = session_module.Session(Config(data_dir=str(tmp_path)), mic=True, sound=True, local=True)
    s.voice = NS(say=lambda text: None)
    seen = {}

    def fake_speak(voice, text, ears, **kw):
        seen.update(kw, ears=ears, state=s.state, hush=s.hush(), stop=kw["should_stop"]())
        return "내일 날씨는"

    monkeypatch.setattr(session_module, "speak", fake_speak)
    s._say("오늘은 맑아요.")
    assert s.requests.get_nowait() == "내일 날씨는"
    assert seen["mode"] == "wake" and seen["state"] == "speaking"
    assert seen["hush"] is True and seen["stop"] is True  # Esc를 누르면 멈춘다
    assert not s.hush() or s.state == "speaking"
