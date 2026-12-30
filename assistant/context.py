"""스킬들이 함께 쓰는 것들(설정, 기억, 타이머)을 한데 묶어 넘겨준다."""

from __future__ import annotations

import itertools
import queue
import threading
import time
from dataclasses import dataclass, field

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
