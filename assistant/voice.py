"""입: 글을 한국어 음성으로 바꿔 스피커로 들려준다.

목소리는 두 가지다. "edge"는 키 없이 쓰는 기본 음성이고, "gemini"는 GEMINI_API_KEY로 쓰는
더 사람 같은 음성이다. 어느 쪽이든 말하는 도중에 stop()으로 끊을 수 있다.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

IS_WINDOWS = sys.platform == "win32"

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
GEMINI_RATE = 24000  # Gemini가 보내는 소리: 초당 24000개, 한 채널, 16비트
# 소리를 이만큼 모은 뒤에 틀기 시작한다. 받는 속도가 잠깐 느려져도 말이 끊기지 않게 하려는 것이다.
PREBUFFER_BYTES = GEMINI_RATE * 2 * 3 // 10
# Gemini 음성이 실패하면 이 시간(초) 동안은 묻지 않고 기본 음성을 쓴다. 답할 때마다 기다리지 않게 하려는 것이다.
GEMINI_RETRY_AFTER = 120
# 사용 한도가 찼을 때(무료 등급은 하루 횟수가 정해져 있다)는 더 오래 쉰다.
GEMINI_QUOTA_RETRY_AFTER = 3600


def clean_for_speech(text: str) -> str:
    """소리 내어 읽기 어색한 기호(마크다운, 링크, 이모지)를 걷어낸다."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"^\s*([-*•]|\d+\.)\s+", "", text, flags=re.M)
    text = re.sub(r"^#+\s*", "", text, flags=re.M)
    text = re.sub(r"[*_`#>|]", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def split_first_sentence(text: str, min_total: int = 40, min_first: int = 8) -> list[str]:
    """긴 답은 첫 문장과 나머지로 나눈다. 첫 문장을 말하는 동안 나머지 소리를 만들면 첫마디가 빨리 나온다."""
    if len(text) < min_total:
        return [text]
    for match in re.finditer(r"(?<=[.!?…])\s+", text):
        first, rest = text[: match.start()], text[match.end():]
        if len(first) >= min_first and rest:
            return [first, rest]
    return [text]


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _play_mp3(path: str, stop: threading.Event | None = None, started=None) -> None:
    """Windows에 기본으로 들어 있는 재생 기능(MCI)으로 mp3를 재생한다. stop이 켜지면 바로 멈춘다."""
    import ctypes

    winmm = ctypes.windll.winmm
    alias = f"luon_voice_{threading.get_ident()}"

    def send(command: str) -> None:
        error = winmm.mciSendStringW(command, None, 0, None)
        if error:
            raise OSError(f"소리 재생 실패 (MCI 오류 {error}): {command}")

    send(f'open "{path}" type mpegvideo alias {alias}')
    try:
        send(f"play {alias}")
        if started:
            started()  # 소리가 실제로 나기 시작했다. 여기까지 못 오면 다른 목소리로 대신할 수 있다.
        mode = ctypes.create_unicode_buffer(32)
        while not (stop and stop.is_set()):
            winmm.mciSendStringW(f"status {alias} mode", mode, len(mode), None)
            if mode.value != "playing":
                break
            time.sleep(0.03)
    finally:
        winmm.mciSendStringW(f"close {alias}", None, 0, None)


def _speak_offline(text: str, stop: threading.Event | None = None) -> None:
    """인터넷이 안 될 때 쓰는 Windows 내장 음성."""
    script = (
        "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; "
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.Speak([Console]::In.ReadToEnd())"
    )
    process = subprocess.Popen(["powershell", "-NoProfile", "-Command", script], stdin=subprocess.PIPE)
    process.stdin.write(text.encode("utf-8"))
    process.stdin.close()
    deadline = time.time() + 120
    while process.poll() is None:
        if (stop and stop.is_set()) or time.time() > deadline:
            process.kill()
            process.wait()
            return
        time.sleep(0.05)
    if process.returncode:
        raise OSError(f"내장 음성이 오류로 끝났습니다 (코드 {process.returncode})")


def gemini_audio(lines):
    """Gemini가 조금씩 흘려보내는 응답에서 (초당 개수, 소리 조각)만 골라낸다."""
    for raw in lines:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        try:
            event = json.loads(line[5:])
        except ValueError:
            continue  # 끝을 알리는 "[DONE]"
        if not isinstance(event, dict):
            continue
        if event.get("error"):
            raise RuntimeError(f"Gemini 음성 오류: {str(event['error'])[:200]}")
        delta = event.get("delta") or {}
        if delta.get("type") == "audio" and delta.get("data"):
            yield int(delta.get("sample_rate") or GEMINI_RATE), base64.b64decode(delta["data"])


def describe_gemini_error(exc: Exception) -> str:
    """서버가 알려 준 실패 이유(예: 하루 사용 한도)를 꺼낸다."""
    if isinstance(exc, urllib.error.HTTPError):
        try:
            message = json.loads(exc.read().decode("utf-8", "replace"))["error"]["message"]
            return f"{exc.code}: {str(message)[:200]}"
        except Exception:
            pass
    return str(exc)


def open_speaker(rate: int):
    """소리 조각을 받는 대로 틀어 주는 스피커 출력을 연다."""
    import sounddevice as sd

    speaker = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16")
    speaker.start()
    return speaker


class Voice:
    def __init__(
        self,
        voice: str = "ko-KR-InJoonNeural",
        rate: str = "+6%",
        pitch: str = "-6Hz",
        *,
        engine: str = "edge",
        gemini_voice: str = "Leda",
        model: str = "gemini-3.8-flash-tts",
        style: str = "",
    ):
        self.voice = voice
        self.rate = rate
        self.pitch = pitch
        self.engine = engine
        self.gemini_voice = gemini_voice
        self.model = model
        self.style = style
        # 스피커로 소리가 나가는 동안 켜진다. 끼어들기를 듣는 쪽이 이걸 보고 듣기 시작한다.
        self.playing = threading.Event()
        self._stop = threading.Event()
        self._gemini_off_until = 0.0
        # 고른 목소리 대신 다른 목소리로 말하게 됐을 때 화면에 알릴 길. 창이 있으면 창이 바꿔 끼운다.
        self.on_notice = lambda message: None
        self._last_notice = ""

    def _notice(self, message: str) -> None:
        """같은 알림을 말할 때마다 되풀이하지 않는다. 빈 글은 '다시 정상'이라는 뜻이다."""
        if message and message != self._last_notice:
            self.on_notice(message)
        self._last_notice = message

    def stop(self) -> None:
        """지금 하고 있는 말을 멈춘다. 다른 스레드에서 불러도 된다."""
        self._stop.set()

    def say(self, text: str) -> None:
        """끝까지 말하거나 stop()으로 끊길 때까지 기다렸다가 돌아온다."""
        spoken = clean_for_speech(text)
        if not spoken or not IS_WINDOWS:
            return
        self._stop.clear()
        try:
            if self.engine == "gemini" and time.time() >= self._gemini_off_until:
                try:
                    self._say_gemini(spoken)
                    self._notice("")
                    return
                except Exception as exc:
                    if self.playing.is_set():
                        # 말하던 중에 끊겼다. 처음부터 다시 읽으면 더 어색하므로 여기서 그친다.
                        print(f"  (Gemini 음성이 도중에 끊겼습니다: {exc})")
                        return
                    out_of_quota = getattr(exc, "code", None) == 429
                    self._gemini_off_until = time.time() + (GEMINI_QUOTA_RETRY_AFTER if out_of_quota else GEMINI_RETRY_AFTER)
                    reason = "사용 한도" if out_of_quota else "키 없음" if not (
                        os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")) else "연결 오류"
                    self._notice(f"Gemini 음성 {reason} · 기본 음성으로 전환합니다.")
                    print(f"  (Gemini 음성 실패, 기본 음성으로 대신합니다: {describe_gemini_error(exc)})")
            self._say_fallback(spoken)
        finally:
            self.playing.clear()

    def _say_fallback(self, spoken: str) -> None:
        try:
            self._say_edge(spoken)
            if self.engine == "edge":
                self._notice("")
        except Exception as exc:
            if self.playing.is_set():
                print(f"  (온라인 음성이 도중에 끊겼습니다: {exc})")
                return
            self._notice("온라인 음성 연결 실패 · Windows 음성으로 전환합니다.")
            print(f"  (온라인 음성 실패, 내장 음성으로 대신합니다: {exc})")
            try:
                self.playing.set()
                _speak_offline(spoken, self._stop)
            except Exception as offline_exc:
                print(f"  (내장 음성도 실패했습니다: {offline_exc})")

    def _say_gemini(self, text: str) -> None:
        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not key:
            raise RuntimeError(".env에 GEMINI_API_KEY가 없습니다")
        part: dict = {"type": "text", "text": text}
        if self.style:
            part["annotations"] = [{"type": "speech_metadata", "style": self.style}]
        body = {
            "model": self.model,
            "stream": True,
            "input": [{"type": "user_input", "content": [part]}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": self.gemini_voice}]},
        }
        request = urllib.request.Request(
            GEMINI_URL,
            data=json.dumps(body).encode("utf-8"),
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            method="POST",
        )
        speaker = None
        rate = GEMINI_RATE
        waiting = b""
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                for rate, chunk in gemini_audio(response):
                    if self._stop.is_set():
                        break
                    waiting += chunk
                    if speaker is None:
                        if len(waiting) < PREBUFFER_BYTES:
                            continue
                        speaker = open_speaker(rate)
                        self.playing.set()
                    even = len(waiting) & ~1  # 16비트 소리라 두 바이트씩 넘겨야 한다
                    speaker.write(waiting[:even])
                    waiting = waiting[even:]
            if self._stop.is_set():
                return
            if len(waiting) >= 2:  # 짧은 답은 모으는 양을 못 채우고 끝난다
                if speaker is None:
                    speaker = open_speaker(rate)
                    self.playing.set()
                speaker.write(waiting[: len(waiting) & ~1])
            if speaker is None:
                raise RuntimeError("Gemini에서 소리가 오지 않았습니다")
        finally:
            if speaker is not None:
                # 끊을 때는 남은 소리를 버리고, 아니면 끝까지 틀고 닫는다.
                speaker.abort() if self._stop.is_set() else speaker.stop()
                speaker.close()

    def _say_edge(self, text: str) -> None:
        import edge_tts

        pieces = split_first_sentence(text)
        ready: queue.Queue = queue.Queue()
        cancel = threading.Event()

        def synthesize() -> None:
            for piece in pieces:
                if cancel.is_set() or self._stop.is_set():
                    break
                fd, path = tempfile.mkstemp(suffix=".mp3", prefix="luon_")
                os.close(fd)
                try:
                    asyncio.run(edge_tts.Communicate(piece, self.voice, rate=self.rate, pitch=self.pitch).save(path))
                except Exception as exc:
                    _remove(path)
                    ready.put(exc)
                    return
                if cancel.is_set():
                    _remove(path)
                    break
                ready.put(path)
            ready.put(None)

        threading.Thread(target=synthesize, daemon=True).start()
        try:
            while (item := ready.get()) is not None:
                if isinstance(item, Exception):
                    raise item
                try:
                    if not self._stop.is_set():
                        _play_mp3(item, self._stop, self.playing.set)
                finally:
                    _remove(item)
        finally:
            cancel.set()


def make_voice(config) -> Voice:
    """설정에 적힌 목소리를 만든다."""
    return Voice(
        config.voice,
        config.voice_rate,
        config.voice_pitch,
        engine=config.tts_engine,
        gemini_voice=config.gemini_voice,
        model=config.tts_model,
        style=config.voice_style,
    )
