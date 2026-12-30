"""상태 창: 비서가 지금 무엇을 하고 있는지(대기, 듣는 중, 생각 중, 말하는 중)를 눈으로 보여 준다."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

# 상태: (창에 보일 말, 색)
STATES = {
    "starting": ("준비하는 중…", "#5b6b7a"),
    "standby": ("대기 중", "#3f6f8f"),
    "awake": ("듣고 있습니다", "#35e0ff"),
    "recognizing": ("알아듣는 중…", "#7fb8ff"),
    "thinking": ("생각하는 중…", "#ffb347"),
    "speaking": ("말하는 중", "#e8fbff"),
}
BACKGROUND = "#05090f"
DIM = "#16303f"


@dataclass
class Board:
    """비서가 적고 창이 읽는 상태판. 창이 없어도 비서는 여기에 똑같이 적는다."""

    state: str = "starting"
    level: float = 0.0  # 마이크 소리 크기 (0~1)
    hearing: bool = False  # 지금 말소리가 들어오고 있는가
    heard: str = ""  # 마지막으로 알아들은 말
    ignored: str = ""  # 들었지만 이름을 안 불러 넘긴 말
    reply: str = ""  # 비서의 마지막 답
    closed: bool = False

    def set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            print(f"  [{STATES[state][0]}]")


def blend(color: str, other: str, amount: float) -> str:
    """두 색을 섞는다. amount가 0이면 color, 1이면 other."""
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    mixed = [round(x + (y - x) * amount) for x, y in zip(a, b)]
    return "#{:02x}{:02x}{:02x}".format(*mixed)


class Hud:
    SIZE = 340
    HEIGHT = 520

    def __init__(self, board: Board, name: str, on_top: bool = True):
        import tkinter as tk

        self.board = board
        self.name = name
        self.root = tk.Tk()
        self.root.title(name)
        self.root.configure(bg=BACKGROUND)
        self.root.geometry(f"{self.SIZE}x{self.HEIGHT}")
        self.root.resizable(False, False)
        if on_top:
            self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self.root.destroy)

        self.canvas = tk.Canvas(
            self.root, width=self.SIZE, height=self.HEIGHT, bg=BACKGROUND, highlightthickness=0
        )
        self.canvas.pack()
        self.font = "Malgun Gothic"
        self.started = time.time()
        self.smooth_level = 0.0
        self.angle = 0.0

    def run(self) -> None:
        self._tick()
        self.root.mainloop()

    def _tick(self) -> None:
        if self.board.closed:
            self.root.destroy()
            return
        self.draw()
        self.root.after(33, self._tick)

    # ---- 그리기 ---------------------------------------------------------

    def draw(self) -> None:
        board, c = self.board, self.canvas
        state = board.state if board.state in STATES else "standby"
        label, color = STATES[state]
        now = time.time() - self.started
        self.smooth_level += (board.level - self.smooth_level) * 0.35
        level = self.smooth_level

        # 상태마다 다른 움직임: 대기는 느린 숨, 듣는 중은 목소리 크기, 생각은 빠른 회전, 말하기는 물결.
        speed = {"standby": 0.5, "awake": 1.5, "recognizing": 4, "thinking": 7, "speaking": 2}.get(state, 1)
        self.angle = (self.angle + speed) % 360
        if state == "speaking":
            energy = 0.45 + 0.35 * abs(math.sin(now * 9)) * abs(math.sin(now * 2.3))
        elif state in ("awake", "standby"):
            energy = min(1.0, level * 1.4) if board.hearing or state == "awake" else 0.0
            energy = max(energy, 0.12 + 0.08 * math.sin(now * (3 if state == "awake" else 1.2)))
        else:
            energy = 0.3 + 0.1 * math.sin(now * 6)

        c.delete("all")
        cx, cy = self.SIZE / 2, 170

        # 바깥 눈금 고리
        for i in range(60):
            a = math.radians(i * 6)
            r1, r2 = 138, 144 if i % 5 else 150
            c.create_line(
                cx + r1 * math.cos(a), cy + r1 * math.sin(a),
                cx + r2 * math.cos(a), cy + r2 * math.sin(a),
                fill=blend(DIM, color, 0.35),
            )
        # 도는 호 세 겹
        for radius, width, extent, direction, offset in (
            (126, 3, 70, 1, 0), (126, 3, 70, 1, 180), (112, 2, 110, -1.6, 40), (112, 2, 40, -1.6, 220),
            (98, 5, 200, 0.7, 90),
        ):
            c.create_arc(
                cx - radius, cy - radius, cx + radius, cy + radius,
                start=(self.angle * direction + offset) % 360, extent=extent,
                style="arc", outline=blend(DIM, color, 0.85), width=width,
            )
        # 목소리 크기에 따라 커지는 가운데 원
        core = 54 + 26 * energy
        for step in range(6, 0, -1):
            r = core + step * 5
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=blend(BACKGROUND, color, 0.10 * (7 - step)), width=2)
        c.create_oval(cx - core, cy - core, cx + core, cy + core, fill=blend(BACKGROUND, color, 0.22 + 0.5 * energy), outline=color, width=2)
        c.create_text(cx, cy, text=" ".join(self.name.upper()), fill="#ffffff", font=(self.font, 15, "bold"))

        # 상태 글씨
        text = label
        if state == "standby":
            text = "소리가 들립니다…" if board.hearing else f"대기 중 · “{self.name}” 하고 불러 주세요"
        elif state == "awake":
            text = "듣고 있습니다 · 말씀하세요"
        c.create_text(cx, 338, text=text, fill=color, font=(self.font, 13, "bold"))

        # 마이크 크기 막대: 대기 중에도 움직이므로 마이크가 살아 있는지 알 수 있다.
        c.create_text(22, 366, text="마이크", anchor="w", fill="#5f7f93", font=(self.font, 9))
        left, right = 70, self.SIZE - 22
        c.create_rectangle(left, 361, right, 371, outline=DIM, fill=BACKGROUND)
        c.create_rectangle(left, 361, left + (right - left) * min(1.0, level), 371, outline="", fill=color)

        # 마지막 대화
        y = 392
        if board.heard:
            y = self._line(y, "나", board.heard, "#9fd8ea")
        if board.reply:
            y = self._line(y, self.name, board.reply, "#ffffff")
        if board.ignored and state == "standby":
            self._line(y, "넘김", board.ignored, "#566b78")

    def _line(self, y: float, who: str, text: str, color: str) -> float:
        if len(text) > 74:
            text = text[:73] + "…"
        item = self.canvas.create_text(
            20, y, text=f"{who}: {text}", anchor="nw", width=self.SIZE - 40, fill=color, font=(self.font, 10)
        )
        return self.canvas.bbox(item)[3] + 6
