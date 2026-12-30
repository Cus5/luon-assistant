"""입: 글을 한국어 음성으로 바꿔 스피커로 들려준다."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
import tempfile

IS_WINDOWS = sys.platform == "win32"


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


def _play_mp3(path: str) -> None:
    """Windows에 기본으로 들어 있는 재생 기능(MCI)으로 mp3를 끝까지 재생한다."""
    import ctypes

    winmm = ctypes.windll.winmm

    def send(command: str) -> None:
        error = winmm.mciSendStringW(command, None, 0, None)
        if error:
            raise OSError(f"소리 재생 실패 (MCI 오류 {error}): {command}")

    send(f'open "{path}" type mpegvideo alias jarvis_voice')
    try:
        send("play jarvis_voice wait")
    finally:
        winmm.mciSendStringW("close jarvis_voice", None, 0, None)


def _speak_offline(text: str) -> None:
    """인터넷이 안 될 때 쓰는 Windows 내장 음성."""
    script = (
        "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; "
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.Speak([Console]::In.ReadToEnd())"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        input=text.encode("utf-8"),
        check=True,
        timeout=120,
    )


class Voice:
    def __init__(self, voice: str = "ko-KR-InJoonNeural", rate: str = "+6%", pitch: str = "-6Hz"):
        self.voice = voice
        self.rate = rate
        self.pitch = pitch

    def say(self, text: str) -> None:
        spoken = clean_for_speech(text)
        if not spoken or not IS_WINDOWS:
            return
        try:
            self._say_online(spoken)
        except Exception as exc:
            print(f"  (온라인 음성 실패, 내장 음성으로 대신합니다: {exc})")
            try:
                _speak_offline(spoken)
            except Exception as offline_exc:
                print(f"  (내장 음성도 실패했습니다: {offline_exc})")

    def _say_online(self, text: str) -> None:
        import edge_tts

        fd, path = tempfile.mkstemp(suffix=".mp3", prefix="jarvis_")
        os.close(fd)
        try:
            asyncio.run(edge_tts.Communicate(text, self.voice, rate=self.rate, pitch=self.pitch).save(path))
            _play_mp3(path)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
