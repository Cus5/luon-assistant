"""루온이 먼저 말을 거는 일: 컴퓨터 상태와 다가오는 일정을 지켜보다가 알릴 일이 생기면 말한다.

알릴 말은 타이머와 같은 큐(ctx.timers.announcements)에 넣는다. 듣는 쪽은 그 큐만 보면 된다.
같은 말을 되풀이하지 않도록, 한 번 알린 일은 상황이 풀릴 때까지 다시 알리지 않는다.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta

BATTERY_STEPS = (20, 10)  # 이 퍼센트 아래로 내려갈 때마다 한 번씩 알린다
BATTERY_RESET = 30  # 이만큼 다시 차거나 충전기를 꽂으면 처음부터 다시 센다
DISK_LOW_GB = 10
DISK_LOW_RATIO = 0.05
DISK_RESET_GB = 15
MEMORY_HIGH = 0.96
MEMORY_CHECKS = 3  # 연달아 이만큼 높아야 알린다(잠깐 치솟는 건 넘긴다)
MEMORY_QUIET = 60 * 60  # 한 번 알린 뒤 이 시간(초) 동안은 다시 알리지 않는다


class Rules:
    """잰 값을 받아 지금 알릴 말을 고른다. 시계와 측정을 밖에서 받아 시험하기 쉽게 했다."""

    def __init__(self):
        self.battery_told: set[int] = set()
        self.disks_told: set[str] = set()
        self.memory_streak = 0
        self.memory_told_at = float("-inf")
        self.events_told: set[tuple] = set()

    def battery(self, status) -> list[str]:
        if status is None:
            return []
        percent, charging = status
        if charging or percent >= BATTERY_RESET:
            self.battery_told.clear()
            return []
        crossed = [step for step in BATTERY_STEPS if percent <= step and step not in self.battery_told]
        if not crossed:
            return []
        self.battery_told.update(step for step in BATTERY_STEPS if percent <= step)
        if percent <= min(BATTERY_STEPS):
            return [f"배터리가 {percent}퍼센트밖에 안 남았어요. 지금 충전기를 꽂아 주세요."]
        return [f"배터리가 {percent}퍼센트 남았어요. 충전기를 꽂아 두시는 게 좋겠어요."]

    def disks(self, disks) -> list[str]:
        said = []
        for name, free, total in disks:
            low = free < DISK_LOW_GB or (total and free / total < DISK_LOW_RATIO)
            if low and name not in self.disks_told:
                self.disks_told.add(name)
                said.append(f"{name[0]} 드라이브에 남은 공간이 {free:g}기가뿐이에요. 정리할 파일을 찾아 드릴까요?")
            elif not low and free >= DISK_RESET_GB:
                self.disks_told.discard(name)
        return said

    def memory(self, used: float, total: float, now: float) -> list[str]:
        if not total or used / total < MEMORY_HIGH:
            self.memory_streak = 0
            return []
        self.memory_streak += 1
        if self.memory_streak < MEMORY_CHECKS or now - self.memory_told_at < MEMORY_QUIET:
            return []
        self.memory_told_at = now
        return ["메모리가 거의 다 찼어요. 안 쓰는 프로그램을 닫으면 빨라질 거예요."]

    def events(self, events, now: datetime, minutes: int) -> list[str]:
        """곧 시작하는 일정. events는 (시작 시각, 제목, 장소) 목록."""
        said = []
        for start, title, place in events:
            wait = (start - now).total_seconds() / 60
            key = (start, title)
            if not 0 < wait <= minutes or key in self.events_told:
                continue
            self.events_told.add(key)
            where = f" 장소는 {place}예요." if place else ""
            said.append(f"{max(1, round(wait))}분 뒤에 {title} 일정이 있어요.{where}")
        return said


class Watcher:
    """정해진 간격으로 상태를 재서, 알릴 말이 있으면 큐에 넣는 일꾼."""

    def __init__(self, ctx, measure=None, upcoming=None, interval: float | None = None):
        self.ctx = ctx
        self.rules = Rules()
        self.measure = measure or _measure
        self.upcoming = upcoming or _upcoming
        self.interval = interval or max(15.0, float(getattr(ctx.config, "watch_seconds", 60)))
        self.calendar_at = float("-inf")
        self.calendar: list = []
        self.stop = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self.run, name="luon-watch", daemon=True).start()

    def run(self) -> None:
        self.stop.wait(20)  # 켜지자마자 인사와 겹치지 않게 한 박자 쉰다
        while not self.stop.is_set():
            try:
                for line in self.check():
                    self.ctx.timers.announcements.put(line)
            except Exception:  # noqa: BLE001 - 지켜보는 일이 죽어도 비서는 계속 돌아야 한다
                pass
            self.stop.wait(self.interval)

    def check(self, now: datetime | None = None) -> list[str]:
        now = now or datetime.now()
        status = self.measure()
        said = self.rules.battery(status.get("battery"))
        said += self.rules.disks(status.get("disks", []))
        used, total = status.get("memory", (0, 0))
        said += self.rules.memory(used, total, time.monotonic())
        minutes = int(getattr(self.ctx.config, "calendar_reminder_minutes", 10))
        if minutes > 0:
            if time.monotonic() - self.calendar_at > 600:  # 일정은 10분에 한 번만 새로 받는다
                self.calendar_at = time.monotonic()
                try:
                    self.calendar = self.upcoming(now) or []
                except Exception:  # noqa: BLE001 - 인터넷이 끊겨도 나머지는 계속 본다
                    self.calendar = []
            said += self.rules.events(self.calendar, now, minutes)
        return said


def _measure() -> dict:
    from assistant.skills import skill_module

    system = skill_module("system")
    used, total = system.memory_status()
    return {"battery": system.battery_status(), "disks": system.disk_status(), "memory": (used, total)}


def _upcoming(now: datetime) -> list:
    from assistant.skills import skill_module

    module = skill_module("calendar_mail")
    if module is None or not module.calendar_address():
        return []
    events = module.events_between(now, now + timedelta(hours=2))
    return [(e["start"], e["title"], e.get("place", "")) for e in events if not e.get("all_day")]


def start(ctx, *, offline: bool = False) -> Watcher | None:
    """설정에서 끄지 않았다면 지켜보기를 시작한다."""
    import sys

    if not getattr(ctx.config, "proactive", True) or sys.platform != "win32":
        return None
    # Never consult the calendar in local mode, even with credentials in the environment.
    watcher = Watcher(ctx, upcoming=lambda now: []) if offline else Watcher(ctx)
    watcher.start()
    return watcher
