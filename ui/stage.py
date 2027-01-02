"""Full-screen layout ("stage"): a large orb on the left, what Luon just said on the right.

The window mixes this in. Everything is laid out on a 1920x1080 reference and scaled to the screen.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache
import tkinter as tk
from datetime import datetime

import numpy as np
from PIL import Image

from .orb import INK, Orb, backdrop

HI, MID, LOW, LINE, ACCENT, ALERT = "#f4f6ff", "#a0adc5", "#7d89a3", "#1e2536", "#86bcff", "#ffab9e"
DIN = "Bahnschrift"
WEEKDAYS = "월화수목금토일"
ORB_RENDER = 280  # the orb is drawn this large and stretched; drawing it at screen size is too slow
SENTENCE = re.compile(r"^(.{6,70}?[.!?][\"”’)]?)\s+(\S.*)$", re.S)
TITLES = {"chat": "대화", "history": "대화 기록", "tasks": "목표와 학습", "notes": "메모",
          "timer": "타이머", "guide": "사용 방법", "learn": "배운 내용"}
HINTS = {"home": "{name}에게 물어보세요", "chat": "메시지 입력", "notes": "새 메모 작성",
         "timer": "시간 입력   예) 3분 20초", "tasks": "새 목표 입력"}


@lru_cache(maxsize=2)
def stage_glow(width, height, radius, clear_from):
    """The orb's light, fading to plain ink before the text column so the input widgets sit on a flat colour."""
    # Only the diffuse background is sampled at lower resolution. Never allocate
    # full-screen float grids on high-DPI displays.
    scale = min(1., 600 / max(width, height))
    if scale < 1:
        w, h = max(1, round(width*scale)), max(1, round(height*scale))
        small = _gradient(w, h, radius*scale, clear_from*scale-1)
        return small.resize((width,height), Image.Resampling.BILINEAR)
    return _gradient(width, height, radius, clear_from)


def _gradient(width, height, radius, clear_from):
    light = np.asarray(backdrop(width, height, radius), dtype="f")
    ink = np.array([int(INK[i:i + 2], 16) for i in (1, 3, 5)], dtype="f")
    keep = np.clip((clear_from - np.arange(width, dtype="f")) / max(1, radius * .9), 0, 1)[None, :, None]
    return Image.fromarray(np.uint8(ink + (light - ink) * keep))


def split_answer(text: str) -> tuple[str, str]:
    """(large first sentence, the rest). A long answer with no early sentence end has no headline."""
    text = text.strip()
    if len(text) <= 46 and "\n" not in text:
        return text, ""
    match = SENTENCE.match(text)
    if match and "\n" not in match[1]:
        return match[1], match[2].strip()
    return "", text


def headline_size(text: str) -> int:
    return 52 if len(text) <= 30 else 44 if len(text) <= 48 else 36


class Stage:
    """Drawing code for the full-screen layout. Expects the attributes Window sets up."""

    def S(self, value) -> int:
        return round(value * self.k)

    def stage_metrics(self):
        w, h = self.w, self.h
        self.k = min(h / 1080, w / 1500)
        self.m = self.S(72)
        self.col = max(round(w * .5), w - self.S(900))  # left edge of the text column
        self.colw = w - self.m - self.col
        self.orb_x = self.col // 2
        self.orb_size = int(min(self.S(680), self.col - 2*self.m))

    def st(self, x, y, text, size, color, anchor="nw", bold=False, family=None, width=None, tags="status"):
        options = {"width": width} if width else {}
        return self.c.create_text(x, y, anchor=anchor, text=text, fill=color, tags=tags,
                                  font=(family or self.ko, -self.S(size), "bold" if bold else "normal"), **options)

    def link(self, x, y, text, fn, size=13, color=LOW, anchor="w", title="", tags="", family=None, bold=False):
        item = self.st(x, y, text, size, color, anchor, bold, family, tags=tags)
        left, top, right, bottom = self.c.bbox(item)
        pad = self.S(8)
        self.buttons.append((left - pad, top - pad, right + pad, bottom + pad, fn, title))
        return right

    def box_button(self, x, y, width, height, text, fn, active=False, title=""):
        self.c.create_rectangle(x, y, x + width, y + height, fill=ACCENT if active else INK,
                                outline=ACCENT if active else "#2c354a")
        self.st(x + width // 2, y + height // 2, text, 18, INK if active else HI, "center", active, tags="")
        self.buttons.append((x, y, x + width, y + height, fn, title))

    # ---- orb ----------------------------------------------------------------

    def stage_orb(self):
        size, cy = self.orb_size, self.h // 2
        width = self.S(1500)
        glow = stage_glow(width, self.h, size * .4, self.col - self.S(24) - (self.orb_x - width // 2))
        self.picture(self.orb_x, cy, glow)
        left, top = (glow.width - size) // 2, (glow.height - size) // 2
        patch = glow.crop((left, top, left + size, top + size))
        render = min(size, ORB_RENDER)
        self.orb = Orb(render)
        self.orb_bg = patch.resize((render, render), Image.Resampling.BILINEAR) if render != size else patch
        self.orb_zoom = size if render != size else 0
        self.orb_item = self.c.create_image(self.orb_x, cy)
        self.last_frame = 0

    # ---- whole screen -------------------------------------------------------

    def stage_draw(self):
        self.stage_metrics()
        S, c = self.S, self.c
        self.meter_at = None
        self.stage_orb()
        self.st(self.m, S(56), "L U O N", 26, HI, "w", True, DIN, tags="")
        c.create_line(self.m, S(101), self.w-self.m, S(101), fill="#2c3550")
        c.create_line(self.m+S(140), S(42), self.m+S(140), S(70), fill="#35435e")
        self.st(self.m+S(166), S(56), "개인용 데스크톱 비서", 17, MID, "w", tags="")
        if self.question:
            self.stage_clock()
            y = self.stage_stack([("실행할까요?", 52, HI, 0, True), (self.question, 24, MID, 28, False)], S(130), S(840), tag="")
            half = (self.colw - S(24)) // 2
            self.box_button(self.col, S(960), half, S(64), "취소", lambda: self.decide(False))
            self.box_button(self.col + half + S(24), S(960), half, S(64), "실행", lambda: self.decide(True), active=True)
            return
        self.entry_hint = HINTS.get(self.page, "").format(name=self.name)
        if self.page != "home":
            self.stage_page()
        else:
            gap = S(16)
            width = (self.colw-2*gap)//3
            for i,(title,target) in enumerate((("메모","notes"),("목표와 학습","tasks"),("타이머","timer"))):
                self.box_button(self.col+i*(width+gap), S(858), width, S(62), title,
                                lambda page=target:self.go(page))
        if self.entry_hint:
            self.stage_composer()
        self.stage_keys()

    def stage_composer(self):
        S, c, col = self.S, self.c, self.col
        right = self.w - self.m
        c.create_line(col, S(960), right, S(960), fill=LINE)
        c.create_rectangle(col, S(986), col + max(2, S(2)), S(1014), fill=ACCENT, outline="", tags="caret")
        enter = self.st(right, S(1000), "ENTER", 13, LOW, "e", family=DIN, tags="")
        self.hint_at = (col + S(16), S(978), S(44))
        self.entry.place(x=col, y=S(978), width=c.bbox(enter)[0] - col - S(24), height=S(44))
        self.hint = tk.Label(self.root, text=self.entry_hint, fg=LOW, bg=INK, font=(self.ko, -S(22)), bd=0, cursor="xterm")
        self.hint.bind("<Button-1>", lambda _: self.entry.focus_set())
        self.placeholder()

    def stage_keys(self):
        x, y = self.m, self.S(1012)
        keys = [("Ctrl H", "대화 기록", lambda: self.go("history")), ("Ctrl N", "메모", lambda: self.go("notes")),
                ("Ctrl T", "타이머", lambda: self.go("timer")),
                ("Ctrl M", "마이크 끄기" if self.s.mic else "마이크 켜기", self.mic),
                ("Esc", "말 멈추기", lambda: self.s.hush() or self.go("home")), ("F11", "작은 창으로", self.fullscreen)]
        for key, label, fn in keys:
            start = x
            x = self.c.bbox(self.st(x, y, key, 13, MID, "w", True, DIN, tags=""))[2] + self.S(7)
            x = self.c.bbox(self.st(x, y, label, 13, LOW, "w", tags=""))[2]
            self.buttons.append((start - 4, y - self.S(14), x + 4, y + self.S(14), fn, ""))
            x += self.S(28)

    def stage_stack(self, lines, top, bottom, tag="talk", center=True):
        """Stack text blocks in the text column, shortening the last block until they fit. Returns the bottom edge."""
        c, S = self.c, self.S
        tags = ("status", "stack") if tag else ("stack",)
        blocks = [list(line) for line in lines]
        for _ in range(14):
            c.delete("stack")
            y = 0
            for index, (text, size, color, gap, bold) in enumerate(blocks):
                y += S(gap) if index else 0
                item = self.st(self.col, y, text, size, color, "nw", bold, width=self.colw, tags=tags)
                y = c.bbox(item)[3]
            if y <= bottom - top or len(blocks[-1][0]) < 60:
                break
            cut = blocks[-1][0][:int(len(blocks[-1][0]) * .8)].rstrip()
            blocks[-1][0] = cut.rstrip("…").rstrip() + " …"
            self.clipped = True
        shift = top + (max(0, bottom - top - y) // 2 if center else 0)
        c.move("stack", 0, shift)
        c.dtag("stack", "stack")
        return y + shift

    # ---- what Luon just said ------------------------------------------------

    def stage_talk(self, state, main, sub, notice):
        S, c = self.S, self.c
        asked = answer = None
        if self.messages:
            label, body = self.messages[-1]
            if label.startswith("나  "):
                asked = (label, body)
            else:
                answer = (label, body)
                if len(self.messages) > 1 and self.messages[-2][0].startswith("나  "):
                    asked = self.messages[-2]
        lines = []
        if asked:
            who, _, when = asked[0].partition("  ")
            lines += [(f"{who}   {when.strip()}", 13, LOW, 0, False), (asked[1].replace("\n", " ")[:120], 20, LOW, 8, False)]
        if answer:
            head, more = split_answer(answer[1])
            color = ALERT if answer[0] == "알림" else HI
            if head:
                lines.append((head, headline_size(head), color, 48, True))
            if more:
                lines.append((more, 24, MID if head else color, 22 if head else 48, False))
        else:
            quiet = state in ("standby", "keyboard", "speaking")  # the opening briefing stays up while it is read out
            lines.append((main, 52, HI, 48, True))
            lines.append((self.greeting if self.greeting and quiet else sub, 24, MID, 22, False))
        self.clipped = False
        line_h = S(60)
        y = self.stage_stack(lines, S(142), S(840) - line_h - S(40)) + S(54)
        x = self.col
        self.meter_at = (x, y) if self.s.mic else None
        x += S(46) if self.s.mic else 0
        if answer:
            x = c.bbox(self.st(x, y, main, 18, ACCENT, "w", True))[2] + S(16)
        quiet_greeting = not answer and self.greeting and state in ("standby", "keyboard", "speaking")
        note = notice or ("전체 내용은 Ctrl+L" if self.clipped else sub if answer or quiet_greeting
                          else "" if self.s.mic else "마이크가 꺼져 있어요")
        if note:
            self.st(x, y, note.replace("\n", " ")[:60], 16, ACCENT if notice else MID, "w")

    def stage_clock(self):
        clock, right = datetime.now(), self.w - self.m
        mode = "마이크 켜짐" if self.s.mic else "키보드 입력"
        self.st(right, self.S(56), mode, 17, ACCENT, "e")
        left = self.c.bbox(self.st(right-self.S(136), self.S(56), clock.strftime("%H:%M"), 25, HI, "e", family=DIN))[0]
        self.st(left - self.S(28), self.S(57), f"{clock.month}월 {clock.day}일 {WEEKDAYS[clock.weekday()]}요일", 17, MID, "e")

    def stage_status(self, now, state, main, sub, notice):
        S, c = self.S, self.c
        if state == "speaking" and getattr(self.s.config, "barge_in", "") in ("wake", "voice"):
            main, sub = "말하고 있어요", f"‘{self.name}’ 하고 부르면 멈춰요"
        clock = datetime.now()
        key = (main, sub, notice, self.s.mic, self.review is not None, self.greeting, self.page,
               len(self.messages), self.messages[-1] if self.messages else None, clock.minute)
        if key != self.status_key:
            self.status_key = key
            c.delete("status")
            self.stage_clock()
            if self.page == "home":
                self.stage_talk(state, main, sub, notice)
            else:
                self.meter_at = None
                busy = "" if state in ("standby", "keyboard") else main
                self.st(self.w - self.m, S(152), notice or busy, 16, ACCENT if notice else MID, "e")
        c.delete("level")
        if self.meter_at:
            x, y = self.meter_at
            for i in range(7):
                h = S(3) + (S(3) + self.smooth * S(12)) * abs(math.sin(i * .78 + now * (6 if self.smooth > .12 else 1.3)))
                c.create_line(x + i * S(5), y - h, x + i * S(5), y + h, width=max(2, S(2)), fill=ACCENT, tags="level")

    # ---- the other pages ----------------------------------------------------

    def stage_page(self):
        S, page, col = self.S, self.page, self.col
        self.st(col, S(150), TITLES[page], 44, HI, "w", True, tags="")
        top, bottom = S(210), S(920)
        brain = self.s.brain
        if page == "chat":
            self._document(self.chat_rows(), top, bottom, not self.morning_row)
        elif page == "guide":
            from local_brain import HELP
            self._document([("루온 사용법", HELP), ("단축키", "Ctrl+M  마이크 전환    ·    Ctrl+J  미니 창    ·    F11  전체 화면\n"
                                                              "Ctrl+H  대화 기록    ·    Ctrl+L  대화 전체    ·    Esc  처음으로")], top, S(1000))
        elif page == "history":
            rows = []
            for turn in reversed(self.s.ctx.memory.recent_exchanges(100) if self.s.ctx else []):
                rows += [("나  " + turn.get("t", "").replace("T", " ")[:16], turn["user"]), (self.name, turn["assistant"])]
            self._document(rows or [("", "아직 저장된 대화가 없어요.")], top, S(1000))
        elif page == "notes":
            rows = []
            for item in self.s.notes():
                when, sep, body = item.partition("] ")
                rows.append((when.lstrip("[") if sep else "메모", body if sep else item))
            self._document(rows or [("첫 메모를 남겨 보세요", "아래에 적고 Enter를 누르면 이 PC에 저장돼요.")], top, bottom)
        elif page == "timer":
            for index, minutes in enumerate((5, 10, 25)):
                self.box_button(col + index * S(170), S(220), S(150), S(56), f"{minutes}분",
                                lambda n=minutes: self.add_timer(f"{n}분"))
            self.st(col, S(336), "실행 중인 타이머", 16, LOW, "w", tags="")
            self.stage_timers()
        elif page == "tasks":
            self.link(self.w - self.m, S(112), "배운 내용 보기", lambda: self.go("learn"), 15, ACCENT, "e")
            self.review = brain.suggestion() if brain else None
            rows = [("루온의 제안   ·   " + self.review[0], self.review[1])] if self.review else []
            rows += [(f"{i}번   ·   " + ("목표" if goal else "할 일"), name) for i, name, goal in (brain.tasks() if brain else [])]
            self._document(rows or [("새 목표를 적어 보세요", "예를 들어 ‘물리 시험 준비’를 입력하면 루온이 단계를 제안해요.")],
                           top, S(820) if self.review else bottom)
            if self.review:
                self.box_button(col, S(850), S(180), S(56), "제안 거절", lambda: self.review_choice(False))
                self.box_button(col + S(200), S(850), S(180), S(56), "제안 수락", lambda: self.review_choice(True), active=True)
        elif page == "learn":
            rows = [(q, a) for q, a, _ in brain.lessons()] if brain else []
            if brain and brain.reflection:
                rows.insert(0, (f"오늘의 자동 검토   {brain.reflection.count()} / 3",
                                "새 대화나 목표가 생기면 연결된 AI가 검토해요. 수락한 제안만 할 일에 추가돼요."))
            self._document([("직접 가르치기", "대화에서 ‘학습 질문 = 답변’ 또는 ‘정정 새 답변’으로 알려 주세요. "
                                              "‘학습 삭제 질문’으로 지울 수 있어요.")] + rows, top, S(1000))

    def stage_timers(self):
        S, c = self.S, self.c
        c.delete("timer")
        self.buttons = [b for b in self.buttons if b[5] != "타이머 취소"]
        timers = self.s.ctx.timers.list() if self.s.ctx else []
        if not timers:
            self.st(self.col, S(396), "현재 실행 중인 타이머가 없어요.", 20, MID, "w", tags="timer")
        right = self.w - self.m
        for index, (timer_id, label, left) in enumerate(timers[:8]):
            y = S(396) + index * S(62)
            seconds = math.ceil(left)
            self.st(self.col, y, f"{timer_id}   {label[:18]}", 22, HI, "w", tags="timer")
            self.st(right - S(96), y, f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}", 28, ACCENT, "e",
                    family=DIN, tags="timer")
            self.link(right, y, "취소", lambda n=timer_id: self.s.ctx.timers.cancel(n), 16, LOW, "e", "타이머 취소", "timer")
