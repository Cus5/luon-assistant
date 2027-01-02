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
    """타이머를 맞춰 두면, 시간이 됐을 때 알릴 말을 announcements 큐에 넣는다.

    남은 시간을 세지 않고 '울릴 시각'을 벽시계와 견준다. 그래서 컴퓨터가 잠들었다 깨어나도
    제시각에(이미 지났으면 깨어난 직후에) 울린다."""

    TICK = 1.0  # 시계를 다시 보는 간격(초). 타이머가 하나도 없으면 지켜보는 일 자체를 쉰다.

    def __init__(self, clock: Callable[[], float] = time.time):
        self.announcements: queue.Queue = queue.Queue()
        self._timers: dict[int, tuple[str, float]] = {}
        self._ids = itertools.count(1)
        self._changed = threading.Condition()
        self._watcher: threading.Thread | None = None
        self._clock = clock

    def add(self, seconds: float, label: str) -> int:
        timer_id = next(self._ids)
        with self._changed:
            self._timers[timer_id] = (label, self._clock() + max(0.0, float(seconds)))
            if self._watcher is None:
                self._watcher = threading.Thread(target=self._watch, name="luon-timers", daemon=True)
                self._watcher.start()
            self._changed.notify()
        return timer_id

    def _watch(self) -> None:
        while True:
            with self._changed:
                if not self._timers:
                    self._watcher = None
                    return
                now = self._clock()
                due = sorted((at, i) for i, (_, at) in self._timers.items() if at <= now)
                labels = [self._timers.pop(i)[0] for _, i in due]
                if not labels:
                    soonest = min(at for _, at in self._timers.values())
                    self._changed.wait(min(self.TICK, max(0.01, soonest - now)))
            for label in labels:
                self.announcements.put(f"{label} 시간이 됐습니다.")

    def list(self) -> list[tuple[int, str, float]]:
        """(번호, 이름, 남은 초) 목록."""
        now = self._clock()
        with self._changed:
            return [(i, label, max(0.0, due - now)) for i, (label, due) in self._timers.items()]

    def cancel(self, timer_id: int) -> bool:
        with self._changed:
            return self._timers.pop(timer_id, None) is not None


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
