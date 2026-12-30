"""알림음: 비서가 지금 듣기 시작했는지, 듣기를 멈췄는지를 소리로 알려 준다."""

from __future__ import annotations

import io
import sys
import wave

import numpy as np

RATE = 22050

# 이름: [(시작 음높이, 끝 음높이, 길이 초), ...]
CUES = {
    "boot": [(330, 660, 0.12), (660, 990, 0.12), (990, 1320, 0.18)],  # 켜질 때
    "wake": [(660, 990, 0.08), (990, 1320, 0.09)],  # 이름을 알아듣고 듣기 시작할 때 (올라가는 소리)
    "heard": [(1040, 1040, 0.06)],  # 이어서 한 말을 받아들였을 때 (짧은 소리)
    "sleep": [(880, 440, 0.16)],  # 듣기를 멈추고 대기로 돌아갈 때 (내려가는 소리)
    "error": [(300, 220, 0.22)],
}


def make_wav(segments, volume: float = 0.22) -> bytes:
    """음높이가 부드럽게 변하는 짧은 소리를 WAV 데이터로 만든다."""
    parts = []
    for start, end, seconds in segments:
        count = int(RATE * seconds)
        frequency = np.linspace(start, end, count)
        phase = 2 * np.pi * np.cumsum(frequency) / RATE
        wave_part = np.sin(phase)
        fade = min(int(RATE * 0.008), count // 2)  # 딱딱 끊기는 소리가 안 나게 앞뒤를 살짝 줄인다.
        envelope = np.ones(count)
        envelope[:fade] = np.linspace(0, 1, fade)
        envelope[-fade:] = np.linspace(1, 0, fade)
        parts.append(wave_part * envelope)
    samples = (np.concatenate(parts) * volume * 32767).astype(np.int16)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(samples.tobytes())
    return buffer.getvalue()


class Sounds:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled and sys.platform == "win32"
        self.data = {name: make_wav(segments) for name, segments in CUES.items()}

    def play(self, name: str) -> None:
        """소리가 끝날 때까지 기다린다(가장 긴 것도 0.4초)."""
        if not self.enabled:
            return
        import winsound

        try:
            winsound.PlaySound(self.data[name], winsound.SND_MEMORY)
        except RuntimeError:
            pass  # 소리 장치가 바쁘면 알림음은 건너뛴다.
