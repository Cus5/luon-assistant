"""스킬들이 함께 쓰는 것들(설정, 기억, 타이머)을 한데 묶어 넘겨준다."""

from __future__ import annotations

import itertools
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from .config import Config
from .memory import Memory


class Timers:
    """타이머를 맞춰 두면, 시간이 됐을 때 알릴 말을 announcements 큐에 넣는다."""

    def __init__(self):
        self.announcements: queue.Queue = queue.Queue()
        self._timers: dict[int, tuple[threading.Timer, str, float]] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    def add(self, seconds: float, label: str) -> int:
        timer_id = next(self._ids)
        timer = threading.Timer(seconds, self._fire, args=(timer_id,))
        timer.daemon = True
        with self._lock:
            self._timers[timer_id] = (timer, label, time.time() + seconds)
        timer.start()
        return timer_id

    def _fire(self, timer_id: int) -> None:
        with self._lock:
            entry = self._timers.pop(timer_id, None)
        if entry:
            self.announcements.put(f"{entry[1]} 시간이 됐습니다.")

    def list(self) -> list[tuple[int, str, float]]:
        """(번호, 이름, 남은 초) 목록."""
        now = time.time()
        with self._lock:
            return [(i, label, max(0.0, due - now)) for i, (_, label, due) in self._timers.items()]

    def cancel(self, timer_id: int) -> bool:
        with self._lock:
            entry = self._timers.pop(timer_id, None)
        if entry:
            entry[0].cancel()
            return True
        return False


@dataclass
class Context:
    config: Config
    memory: Memory
    timers: Timers = field(default_factory=Timers)
    # 지금 처리 중인 말이 어디서 왔는지: "local"(컴퓨터 앞) 또는 "remote"(휴대폰).
    origin: str = "local"
    # 이번 말을 처리하며 만든 작업물들(폴더 이름). 휴대폰 화면에 열기 버튼을 띄울 때 쓴다.
    produced: list = field(default_factory=list)
    # 스킬이 실행 도중에 사용자에게 예/아니요를 물을 때 쓴다. 물을 길이 없으면 거절로 친다.
    confirm: Callable[[str], bool] = lambda question: False
    # 뒤에서 따로 일할 두뇌를 하나 더 만드는 방법(ctx를 받아 두뇌를 돌려준다). 없으면 맡겨 두기를 못 쓴다.
    make_worker: Callable | None = None
