"""귀: 마이크 소리에서 말소리 구간을 잘라내고 글로 바꾼다."""

from __future__ import annotations

import queue
import re
from collections import deque
from difflib import SequenceMatcher

import numpy as np

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000
CALIBRATION_FRAMES = 15
MAX_PIECES = 8  # 쉬어 가며 말한 토막을 이만큼까지 한 문장으로 붙인다


class UtteranceDetector:
    """소리 크기로 말의 시작과 끝을 찾는다.

    30ms짜리 조각(frame)을 차례로 넣으면, 한 마디가 끝났을 때 그 구간의 소리를 돌려준다.
    주변 소음 크기를 계속 재서 그보다 충분히 큰 소리만 말로 본다.
    """

    def __init__(
        self,
        start_frames: int = 3,
        end_silence_ms: int = 800,
        max_ms: int = 25000,
        min_speech_ms: int = 240,
        pre_roll_ms: int = 300,
        min_threshold: float = 350.0,
        ratio: float = 3.0,
    ):
        self.start_frames = start_frames
        self.end_silence_frames = end_silence_ms // FRAME_MS
        self.max_frames = max_ms // FRAME_MS
        self.min_speech_frames = min_speech_ms // FRAME_MS
        self.min_threshold = min_threshold
        self.ratio = ratio
        self.noise = min_threshold / ratio
        self.calibration: list[float] = []
        self.pre_roll: deque = deque(maxlen=pre_roll_ms // FRAME_MS)
        self.reset()

    def reset(self) -> None:
        self.frames: list[np.ndarray] = []
        self.speaking = False
        self.loud_run = 0
        self.silent_run = 0
        self.voiced = 0
        self.level_sum = 0.0
        self.pre_roll.clear()

    @property
    def threshold(self) -> float:
        return max(self.min_threshold, self.noise * self.ratio)

    def loudness(self, frame: np.ndarray) -> float:
        """화면 막대에 쓸 소리 크기. 말로 인정되는 크기의 두 배를 1로 본다."""
        level = float(np.sqrt(np.mean(frame.astype(np.float64) ** 2)))
        return min(1.0, level / (self.threshold * 2))

    def feed(self, frame: np.ndarray) -> np.ndarray | None:
        level = float(np.sqrt(np.mean(frame.astype(np.float64) ** 2)))
        # 처음 0.5초쯤은 듣기만 하면서 방의 소음 크기를 잰다.
        if len(self.calibration) < CALIBRATION_FRAMES:
            self.calibration.append(level)
            self.noise = max(self.noise, float(np.mean(self.calibration)))
            return None

        loud = level > self.threshold

        if not self.speaking:
            if loud:
                self.loud_run += 1
            else:
                self.loud_run = 0
                self.noise = 0.95 * self.noise + 0.05 * level
            self.pre_roll.append(frame)
            if self.loud_run >= self.start_frames:
                self.speaking = True
                self.frames = list(self.pre_roll)
                self.voiced = self.loud_run
                self.silent_run = 0
            return None

        self.frames.append(frame)
        self.level_sum += level
        if loud:
            self.voiced += 1
            self.silent_run = 0
        else:
            self.silent_run += 1

        too_long = len(self.frames) >= self.max_frames
        if self.silent_run >= self.end_silence_frames or too_long:
            audio = np.concatenate(self.frames)
            enough = self.voiced >= self.min_speech_frames
            if too_long:
                # 끝없이 이어지는 소리는 말이 아니라 소음일 수 있으니, 그 크기를 새 소음 기준으로 삼는다.
                # 진짜 말이었다면 조용해지는 순간 기준이 금세 다시 내려간다.
                self.noise = max(self.noise, self.level_sum / len(self.frames))
            self.reset()
            return audio if enough else None
        return None


class Transcriber:
    """소리를 한국어 글로 바꾼다. engine은 "google" 또는 "whisper"."""

    def __init__(self, engine: str = "google", whisper_model: str = "small"):
        self.engine = engine
        self._whisper = None
        if engine == "whisper":
            from faster_whisper import WhisperModel

            self._whisper = WhisperModel(whisper_model, device="cpu", compute_type="int8")
        elif engine == "google":
            import speech_recognition as sr

            self._sr = sr
            self._recognizer = sr.Recognizer()
            self._recognizer.operation_timeout = 8  # 연결이 멎으면 '알아듣는 중'에서 끝없이 기다리게 된다
        else:
            raise ValueError(f"stt_engine은 google 또는 whisper여야 합니다: {engine}")

    def transcribe(self, audio: np.ndarray) -> str:
        """알아듣지 못하면 빈 문자열을 돌려준다. 네트워크 문제는 ConnectionError로 올린다."""
        if self._whisper is not None:
            samples = audio.astype(np.float32) / 32768.0
            segments, _ = self._whisper.transcribe(samples, language="ko", beam_size=3)
            return "".join(segment.text for segment in segments).strip()

        sr = self._sr
        data = sr.AudioData(audio.astype(np.int16).tobytes(), SAMPLE_RATE, 2)
        try:
            return self._recognizer.recognize_google(data, language="ko-KR").strip()
        except sr.UnknownValueError:
            return ""
        except (sr.RequestError, OSError) as exc:
            raise ConnectionError(f"음성 인식 서버에 연결하지 못했습니다: {exc}") from exc


class Ears:
    """마이크를 열어 두고, 한 마디씩 글로 바꿔 돌려준다."""

    def __init__(self, transcriber: Transcriber, pause_seconds: float = 1.8):
        import sounddevice as sd

        self.transcriber = transcriber
        self.detector = UtteranceDetector()
        self.set_pause(pause_seconds)
        self.queue: queue.Queue = queue.Queue()
        # 화면 표시용 고리: on_frame(소리 크기 0~1, 말소리가 들어오는 중인지), on_transcribing()
        self.on_frame = lambda level, hearing: None
        self.on_transcribing = lambda: None
        self.stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=FRAME_SAMPLES,
            callback=self._on_audio,
        )
        self.stream.start()

    def _on_audio(self, indata, frames, time_info, status) -> None:
        self.queue.put(indata[:, 0].copy())

    def flush(self) -> None:
        """쌓여 있던 소리를 버린다. 비서가 말한 직후, 자기 목소리를 듣지 않게 할 때 쓴다."""
        while True:
            try:
                self.queue.get_nowait()
            except queue.Empty:
                break
        self.detector.reset()

    def set_pause(self, seconds: float) -> None:
        """말하다 쉬어도 한 문장으로 이어 듣는 시간(초)을 정한다.

        소리가 끊기고 0.8초면 일단 한 토막으로 끊어 글로 바꾸기 시작하고, 그사이에 말이 이어지면 뒤에 붙인다.
        그래서 이 시간을 늘려도 빨리 말하는 사람의 대답이 그만큼 늦어지지는 않는다.
        """
        silence = min(0.8, max(0.3, float(seconds)))
        self.detector.end_silence_frames = int(silence * 1000) // FRAME_MS
        self.pause_grace = max(0.0, float(seconds) - silence)

    def listen(self, timeout: float = 1.0) -> str | None:
        """한 마디를 듣고 글로 돌려준다. timeout초 안에 말이 시작되지 않으면 None.

        천천히 말하는 사람은 낱말 사이를 길게 쉰다. 한 토막을 들은 뒤 잠깐 더 기다려, 이어지는 말을 한 문장으로 붙인다.
        """
        heard = self._listen_once(timeout)
        if not heard:
            return heard
        pieces = [heard]
        while self.pause_grace > 0 and len(pieces) < MAX_PIECES:
            try:
                more = self._listen_once(self.pause_grace)
            except ConnectionError:
                break  # 뒤 토막을 못 바꿨어도 앞에 들은 말은 살린다
            if not more:
                break
            pieces.append(more)
        return " ".join(pieces)

    def _listen_once(self, timeout: float) -> str | None:
        waited = 0.0
        while True:
            try:
                frame = self.queue.get(timeout=0.2)
            except queue.Empty:
                waited += 0.2
                if waited >= timeout and not self.detector.speaking:
                    return None
                continue
            audio = self.detector.feed(frame)
            self.on_frame(self.detector.loudness(frame), self.detector.speaking)
            if audio is not None:
                self.on_transcribing()
                return self.transcriber.transcribe(audio) or None
            if not self.detector.speaking:
                waited += FRAME_MS / 1000
                if waited >= timeout:
                    return None

    def close(self) -> None:
        self.stream.stop()
        self.stream.close()


def to_jamo(word: str) -> list:
    """한글을 자음과 모음 낱자로 푼다. '루온' -> ㄹ ㅜ ㅇ ㅗ ㄴ"""
    parts: list = []
    for ch in word:
        code = ord(ch) - 0xAC00
        if 0 <= code < 11172:
            parts += [("초", code // 588), ("중", code % 588 // 28)]
            if code % 28:
                parts.append(("종", code % 28))
        else:
            parts.append(ch)
    return parts


def sounds_like(word: str, wake_word: str, cutoff: float = 0.75) -> bool:
    """음성 인식이 이름을 살짝 다르게 받아 적은 경우(루온 -> 루원)를 같은 이름으로 본다."""
    if len(word) != len(wake_word):
        return False
    return SequenceMatcher(None, to_jamo(word), to_jamo(wake_word)).ratio() >= cutoff


def split_first_word(text: str) -> tuple[set, str]:
    """첫 낱말(조사 "아/야"를 뗀 꼴 포함)과 그 뒤의 말을 돌려준다."""
    words = text.split()
    if not words:
        return set(), text.strip()
    first = words[0].strip(" ,.!?~").lower()
    candidates = {first}
    if len(first) > 1 and first[-1] in "아야":
        candidates.add(first[:-1])  # "루원아"
    return candidates, " ".join(words[1:]).strip(" ,.!?~")


def split_fuzzy(text: str, wake_words: list[str]) -> tuple[bool, str]:
    """첫 낱말이 호출어와 발음이 비슷한지 본다. 한 글자짜리 호출어는 비슷한 말이 너무 많아 빼고 본다."""
    candidates, rest = split_first_word(text)
    if any(sounds_like(c, w) for c in candidates for w in wake_words if len(w) > 1):
        return True, rest
    return False, text.strip()


def split_wake_word(text: str, wake_words: list[str], fuzzy: bool = True) -> tuple[bool, str]:
    """글에서 호출어를 찾는다. (호출어가 있었는지, 호출어를 뺀 나머지 말)을 돌려준다."""
    lowered = text.lower()
    if "론" in wake_words:
        match = re.match(r"^\s*론(?:\s*[아야])?(?=$|[\s,.!?~…，。！？:])", text)
        if match:
            return True, text[match.end():].strip(" \t\r\n,.!?~…，。！？:")
    for word in sorted((w for w in wake_words if len(w) > 1), key=len, reverse=True):
        index = lowered.find(word)
        if index == -1:
            continue
        rest = text[index + len(word):]
        # "자비스야", "자비스," 처럼 붙는 조사와 문장 부호를 떼어 낸다.
        rest = rest.lstrip(" ,.!?~")
        for particle in ("야 ", "아 ", "야,", "아,"):
            if rest.startswith(particle):
                rest = rest[len(particle):]
                break
        else:
            if rest in ("야", "아"):
                rest = ""
        rest = rest.strip(" ,.!?~")
        before = text[:index].strip(" ,.!?~")
        if not rest and before:
            # "오늘 날씨 어때 자비스" 처럼 호출어가 뒤에 온 경우.
            rest = before
        return True, rest
    # 한 글자짜리 호출어("론")는 "물론", "결론"처럼 다른 낱말 속에 흔히 들어 있다.
    # 그래서 말의 맨 앞에 따로 떨어져 있을 때만 이름으로 본다.
    candidates, rest = split_first_word(text)
    if any(len(w) == 1 and w in candidates for w in wake_words):
        return True, rest
    if fuzzy:
        return split_fuzzy(text, wake_words)
    return False, text.strip()
