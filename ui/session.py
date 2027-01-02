"""The assistant runs on a worker. Tk owns the window and drains events on its own thread."""
from __future__ import annotations

import queue
import re
import threading
import time
from datetime import datetime
from contextlib import nullcontext
from pathlib import Path

import main
from assistant.ears import Ears, Transcriber, split_wake_word
from assistant.skills import run_skill
from assistant import explain as explaining
from assistant import shop as shopping
try:
    from assistant.bargein import speak
except ImportError:  # an older assistant package without barge-in
    speak = None
from local_brain import LocalBrain, OfflineVoice, build_local
from reflection import Reflection
from .desk import Desk
from .morning import KST


class _LocalTranscriber:
    """Never let an offline launch download a missing model."""

    def __init__(self, model):
        from faster_whisper import WhisperModel
        self.decoder = WhisperModel(model, device="cpu", compute_type="int8", local_files_only=True)

    def transcribe(self, audio):
        segments, _ = self.decoder.transcribe(audio.astype("float32") / 32768, language="ko", beam_size=3)
        return "".join(segment.text for segment in segments).strip()


class _Interrupted(Exception):
    """A keyboard command or a mute request interrupted audio capture."""


class Session:
    def __init__(self, config, *, mic, sound, local=False):
        self.config = config
        self.local = local
        self.offline_launch = local
        self.desk = None
        self.mic, self.sound = mic, sound
        self.events = queue.SimpleQueue()
        self.requests = queue.Queue(maxsize=1)
        self.stop = threading.Event()
        self.hushed = threading.Event()
        self.decision = queue.Queue(maxsize=1)
        self.state, self.provider = "starting", ""
        self.level, self.until = 0., 0.
        self.ears = self.voice = self.brain = self.ctx = self.cues = None
        self.tool = ""
        self.transcriber = None
        self.switchboard = None
        self.wake_words = config.all_wake_words()

    def start(self):
        threading.Thread(target=self._worker, daemon=True).start()

    def close(self):
        self.stop.set()
        if self.desk:
            self.desk.stop.set()
        self.mic = False
        self.decide(False)

    def submit(self, text):
        if self.desk and text.strip() == "긴급 정지":
            self.hush()
            self.decide(False)
            self.events.put(("notice", self.desk.pause(True)))
            return True
        if not text.strip() or not self.brain or self.state in ("confirm", "thinking", "closing", "failed"):
            return False  # 멈춘 뒤에 받아 두면 아무도 읽지 않는 요청이 된다
        try:
            self.requests.put_nowait(text.strip())
        except queue.Full:
            return False
        return True

    def decide(self, yes):
        if self.state == "confirm" and self.decision.empty():
            self.decision.put_nowait(yes is True)

    def _silent_confirm(self, question):
        return self._confirm(question, silent=True)

    def _confirm(self, question, silent=False):
        if self.stop.is_set():
            return False
        self.state = "confirm"
        self.events.put(("confirm", question))
        if not silent and self.sound and self.voice:
            self._speak(question, listen=False)
        while not self.stop.is_set():
            try:
                result = self.decision.get(timeout=.2)
                self.state = "thinking"
                return result and not self.stop.is_set()
            except queue.Empty:
                pass
        return False

    def _tool(self, name):
        if self.brain:
            # A tool result may include private mail, calendar, file or screen data.
            self.brain.used_tool = True
        self.tool = name
        self.events.put(("refresh", ""))

    def _prepare(self):
        # Reuse the CLI's configured model, prompts, tools, history and speech engine.
        built = None if self.local else main.build(self.config, text_mode=True, mute=False)
        if not built:
            self.local = True
            self.brain = build_local(self.config, self._confirm, self._tool)
            self.ctx = self.brain.ctx
            self.config = self.ctx.config
            self.voice = OfflineVoice()
        else:
            chat, remote, self.ctx = built[:3]
            self.voice = chat.voice
            if hasattr(self.voice, "on_notice"):  # 고른 목소리 대신 다른 목소리로 바뀌면 화면에 알린다
                self.voice.on_notice = lambda message: self.events.put(("notice", message))
            if hasattr(remote, "ask_remote"):
                # In the phone-enabled build the switchboard owns the lock and callbacks.
                # Leave its routing intact when the phone is the active requester.
                remote.local = self
                remote._on_tool, remote._confirm = self._tool, self._confirm
                self.switchboard = remote
                main.start_remote(remote, self.config)
                remote = remote.brain
            else:
                remote.on_tool, remote.confirm = self._tool, self._confirm
            self.brain = LocalBrain(self.ctx, self._confirm, self._tool, remote)
            # Both desktop launchers share one allowance, including the existing installation.
            ledger = Path(__file__).resolve().parent.parent / "data" / "review_budget.sqlite3"
            ledger.parent.mkdir(exist_ok=True)
            self.brain.reflection = Reflection(self.brain.db, ledger, remote)
        self.provider = self.brain.label
        self.desk = Desk(self.config.data_path, getattr(self.ctx, "council_members", ()))
        if not self.offline_launch and getattr(self.config, "public_digest", False):
            threading.Thread(target=self._digest, daemon=True).start()
        if getattr(self.config, "sound_cues", False):
            from assistant.sounds import Sounds
            self.cues = Sounds(True)
        if self.mic:
            self._cue("boot")
        if (not self.local and getattr(self.config, "startup_briefing", False)
                and not getattr(self.config, "morning_report", "")):
            request = main.briefing_request() if hasattr(main, "briefing_request") else main.BRIEFING_REQUEST
            self._ask(request, briefing=True)

    def _digest(self):
        while not self.stop.is_set():
            if not self.desk.stop.is_set():
                try:
                    self.desk.book.tick(datetime.now(KST), tasks=[t[1] for t in self.brain.tasks()])
                except Exception:
                    self.events.put(("notice", "동향 기록을 갱신하지 못했어요."))
            self.stop.wait(60)

    def confirm(self, question):
        return self._confirm(question)

    def on_tool(self, name):
        self._tool(name)

    def _cue(self, name):
        if self.cues and self.sound:
            self.cues.play(name)

    def hush(self):
        """Stop the sentence being spoken. Returns whether there was one."""
        speaking = self.state in ("speaking", "confirm")  # 확인 질문을 읽는 중에도 멈출 수 있다
        if speaking:
            self.hushed.set()
        return speaking

    def _speak(self, text, listen=True):
        """Speak until done, or until the user calls out, types a request, mutes or presses stop."""
        if speak is None:
            return self.voice.say(text)
        self.hushed.clear()
        return speak(
            self.voice, text, self.ears if listen and self.mic else None,
            mode=getattr(self.config, "barge_in", "off"), wake_words=self.wake_words,
            fuzzy=getattr(self.config, "wake_fuzzy", True),
            # 확인 질문을 읽는 도중에 실행·취소를 누르면 끝까지 읽지 않고 바로 따른다.
            should_stop=lambda: (self.hushed.is_set() or self.stop.is_set() or not self.sound
                                 or not self.decision.empty() or (listen and not self.requests.empty())),
        )

    def _say(self, text, kind="assistant"):
        if self.stop.is_set():
            return
        self.events.put((kind, text))
        heard = None
        if self.sound and self.voice:
            self.state = "speaking"
            heard = self._speak(text)
        if self.ears:
            self.ears.flush()
        if self.mic:
            self.until = time.monotonic() + self.config.follow_up_seconds
        if heard is not None:
            # The user cut in while the assistant was speaking.
            self._cue("wake")
            if heard and self.requests.empty():
                self.requests.put_nowait(heard)

    def _compare_products(self, text):
        parts = text.split(maxsplit=2)
        query = parts[2].strip()
        limit = None
        match = re.fullmatch(r"(\d+)\s+(.+)", query)
        if text.startswith("상품 비교") and match and len(match[1]) <= 12:
            limit, query = int(match[1]), match[2]
        label = query if limit is None else f"{query} · {limit:,}원 이하"
        try:
            if not self._silent_confirm(f"‘{label}’ 상품을 온라인에서 찾아 사진과 표로 비교할까요?"):
                return
            if self.stop.is_set() or self.desk.stop.is_set():
                return
            self.state = "thinking"
            if shopping.naver_keys():
                result = shopping.gather(label, search=query, max_price=limit)
                if self.stop.is_set() or self.desk.stop.is_set():
                    return
                if result.items:
                    shopping.BOARD.post("show", result)
                    return
            if self.local:
                self.events.put(("desk", "상품을 조회할 수 없어요. 쇼핑 검색 연결을 확인해 주세요."))
                return
            self._ask(f"다음 제품을 실제 상품 페이지에서 찾아 사진 비교표로 보여 줘. {label}")
        except Exception:
            self.events.put(("desk", "상품 조회에 실패했어요. 연결과 검색어를 확인해 주세요."))
        finally:
            self.state = "standby" if self.mic else "keyboard"

    def _ask(self, text, briefing=False):
        if not briefing:
            if self.desk and re.fullmatch(r"(?:쇼핑 검색|상품 비교)\s+\S.*", text):
                if not self.offline_launch and not self.desk.stop.is_set():
                    return self._compare_products(text)
            if self.desk:
                try:
                    result = self.desk.command(text, self._silent_confirm, self.config, self.offline_launch)
                except Exception as exc:
                    result = "이 요청을 처리하지 못했어요. 입력 형식과 연결 상태를 확인해 주세요."
                    if isinstance(exc, ValueError) and re.search("[가-힣]", str(exc)):
                        result = str(exc)  # "서로 다른 기록 두 개를 지정해 주세요."처럼 무엇이 틀렸는지 알려 주는 말
                if result is not None:
                    self.events.put(("desk", result))
                    self.state = "standby" if self.mic else "keyboard"
                    return
            if getattr(self.config, "morning_report", "") and main.squash(text) in (
                "오늘브리핑", "오늘브리핑보여줘", "아침브리핑", "아침브리핑보여줘"
            ):
                self.events.put(("morning", ""))
                return
            self.events.put(("user", text))
            if main.squash(text) in main.EXIT_WORDS:
                self._say("다음에 또 불러 주세요.")
                self.state = "closing"
                self.events.put(("close", ""))
                return
            picked = shopping.BOARD.heard(text)   # 물건 찾기 화면이 떠 있을 때의 "2번 자세히"
            if picked:
                self.events.put(("notice", picked))
                self.state = "standby" if self.mic else "keyboard"
                return
            step = explaining.BOARD.heard(text)   # 하는 법이 떠 있을 때의 "다음", "2번 다시"
            if step:
                self._say(step)
                self.state = "standby" if self.mic else "keyboard"
                return
        self.state, self.tool = "thinking", ""
        try:
            with self.switchboard.lock if self.switchboard else nullcontext():
                if self.stop.is_set():
                    return
                if self.switchboard:
                    self.ctx.produced = []
                answer = self.brain.remote.ask(text, log=False) if briefing else self.brain.ask(text)
        except Exception as exc:
            self.events.put(("error", main.describe_error(exc)))
        else:
            try:
                self._say(answer, "briefing" if briefing else "assistant")
            except Exception as exc:  # noqa: BLE001 - 소리를 못 내도 다음 말은 받을 수 있어야 한다
                self.events.put(("error", f"답을 소리로 읽지 못했어요. ({type(exc).__name__})"))
        finally:
            self.tool = ""
            self.events.put(("refresh", ""))

    def _frame(self, level, hearing):
        if not self.mic or not self.requests.empty():
            raise _Interrupted
        self.level = level
        if hearing:
            self.state = "hearing"

    def _transcribing(self):
        self.state = "recognizing"

    def _release(self):
        if self.ears:
            self.ears.close()
            self.ears = None
        self.level = self.until = 0.

    def _listen(self):
        if not self.ears:
            self.state = "starting"
            if not self.transcriber:
                model = self.config.whisper_model
                self.transcriber = (_LocalTranscriber(model) if self.local
                                    else Transcriber(self.config.stt_engine, model))
            if not self.mic:
                return
            if hasattr(self.config, "speech_pause_seconds"):
                self.ears = Ears(self.transcriber, self.config.speech_pause_seconds)
            else:
                self.ears = Ears(self.transcriber)
            self.ears.on_frame = self._frame
            self.ears.on_transcribing = self._transcribing
        awake = time.monotonic() < self.until
        # A short "론" can end after 150 ms. Preserve the normal command threshold.
        detector = getattr(self.ears, "detector", None)
        if detector is not None and "론" in self.wake_words:
            from assistant.ears import FRAME_MS
            detector.min_speech_frames = (240 if awake else 150) // FRAME_MS
        if self.until and not awake:
            self.until = 0
            self._cue("sleep")
        self.state = "awake" if awake else "standby"
        try:
            heard = self.ears.listen(timeout=.2)
        except _Interrupted:
            self.ears.flush()
            return
        if not heard or not self.mic or not self.requests.empty():
            return
        if hasattr(self.config, "wake_fuzzy"):
            called, rest = split_wake_word(heard, self.wake_words, self.config.wake_fuzzy)
        else:
            called, rest = split_wake_word(heard, self.wake_words)
        if called or awake:
            self._cue("wake" if called else "heard")
            if rest:
                self._ask(rest)
            else:
                self._say("네, 듣고 있어요.", "wake")
        else:
            self.events.put(("ignored", heard))

    def _worker(self):
        watcher = None
        try:
            self._prepare()
            if self.local and getattr(self.config, "proactive", False):
                from assistant import watch
                watcher = watch.start(self.ctx, offline=True)
            next_review = time.monotonic() + 1
            while not self.stop.is_set():
                if time.monotonic() >= next_review and self.requests.empty():
                    if self.brain.review_pending:
                        self.brain.reflect()
                        self.events.put(("review", self.brain.suggestion()))
                    if self.brain.reflection:
                        self.brain.reflection.poll(self.events, self.stop)
                    next_review = time.monotonic() + 10
                if not self.mic:
                    self._release()
                if not self.ctx.timers.announcements.empty():
                    self._say(self.ctx.timers.announcements.get_nowait(), "alarm")
                    continue
                if not self.mic:
                    self.state = "keyboard" if self.brain else "offline"
                try:
                    text = self.requests.get(timeout=0 if self.mic else .12)
                except queue.Empty:
                    if not self.mic:
                        continue
                    try:
                        self._listen()
                    except (ConnectionError, OSError, RuntimeError, ValueError, ImportError) as exc:
                        self._mic_error(exc)
                    except Exception as exc:
                        # sounddevice.PortAudioError is not an OSError on Windows.
                        if type(exc).__name__ != "PortAudioError":
                            raise
                        self._mic_error(exc)
                else:
                    self._ask(text)
                    if self.state == "closing":
                        return
        except Exception as exc:
            self.state, self.mic = "failed", False
            self.events.put(("error", f"설정과 설치 상태를 확인해 주세요. ({type(exc).__name__})"))
        finally:
            if watcher:
                watcher.stop.set()
            self._release()

    def _mic_error(self, exc):
        self.mic = False
        self._cue("error")
        reason = "음성 인식 서버에 연결할 수 없어요." if isinstance(exc, ConnectionError) else "마이크를 시작할 수 없어요."
        self.events.put(("notice", reason + " 키보드로 입력해 주세요."))

    def notes(self):
        if not self.ctx:
            return []
        path = self.config.data_path / "notes.md"
        if not path.is_file():
            return []
        # 메모장에서 다른 글자 방식으로 다시 저장한 파일도 화면은 띄운다.
        return [s.removeprefix("- ") for s in path.read_text("utf-8", errors="replace").splitlines() if s.strip()][::-1]

    def add_note(self, text):
        return run_skill("add_note", {"text": text.strip()}, self.ctx)
