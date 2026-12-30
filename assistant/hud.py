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
    WIDTH = 380
    HEIGHT = 640
    BARS = 56  # 가운데를 둘러싼 소리 막대 수

    def __init__(self, board: Board, name: str, on_top: bool = True):
        import tkinter as tk

        self.board = board
        self.name = name
        self.root = tk.Tk()
        self.root.title(name)
        self.root.configure(bg=BACKGROUND)
        self.root.geometry(f"{self.WIDTH}x{self.HEIGHT}")
        self.root.resizable(False, False)
        if on_top:
            self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self.root.destroy)

        self.canvas = tk.Canvas(
            self.root, width=self.WIDTH, height=self.HEIGHT, bg=BACKGROUND, highlightthickness=0
        )
        self.canvas.pack()
        self.font = "Malgun Gothic"
        self.started = time.time()
        self.smooth_level = 0.0
        self.angle = 0.0
        self.bars = [0.0] * self.BARS
        self.color = STATES["starting"][1]  # 상태가 바뀔 때 색이 서서히 옮겨 간다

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
        label, target = STATES[state]
        self.color = color = blend(self.color, target, 0.18)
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
        w, cx, cy = self.WIDTH, self.WIDTH / 2, 218
        self._backdrop(color, cx, cy)

        # 맨 위: 이름과 시계
        c.create_oval(20, 23, 28, 31, fill=color, outline="")
        c.create_text(36, 27, text=" ".join(self.name.upper()), anchor="w", fill="#ffffff", font=(self.font, 11, "bold"))
        c.create_text(w - 20, 27, text=time.strftime("%H:%M"), anchor="e", fill="#7fa3b8", font=(self.font, 11))
        c.create_line(20, 46, w - 20, 46, fill=blend(BACKGROUND, color, 0.22))

        # 바깥 눈금 고리 (천천히 돈다)
        turn = math.radians(self.angle * 0.3)
        for i in range(72):
            a = turn + math.radians(i * 5)
            long = i % 6 == 0
            r1, r2 = 150, 158 if long else 154
            c.create_line(
                cx + r1 * math.cos(a), cy + r1 * math.sin(a), cx + r2 * math.cos(a), cy + r2 * math.sin(a),
                fill=blend(BACKGROUND, color, 0.7 if long else 0.3), width=2 if long else 1,
            )

        # 기울어져 도는 고리 두 개: 옆에서 본 원은 납작해 보이므로, 납작한 정도를 바꾸면 입체로 도는 것처럼 보인다.
        for phase, radius, strength in ((0.0, 140, 0.42), (1.9, 128, 0.3)):
            squash = math.sin(now * (0.5 + speed * 0.08) + phase)
            half = max(2.0, radius * abs(squash))
            c.create_oval(cx - radius, cy - half, cx + radius, cy + half, outline=blend(BACKGROUND, color, strength), width=2)
            c.create_oval(cx - half, cy - radius, cx + half, cy + radius, outline=blend(BACKGROUND, color, strength * 0.6))

        # 도는 호 세 겹
        for radius, width, extent, direction, offset, strength in (
            (140, 3, 64, 1, 0, 0.95), (140, 3, 64, 1, 180, 0.95), (140, 1, 360, 0, 0, 0.16),
            (124, 2, 100, -1.6, 40, 0.75), (124, 2, 36, -1.6, 220, 0.75), (124, 6, 10, -1.6, 160, 0.9),
            (108, 5, 190, 0.7, 90, 0.5), (108, 1, 360, 0, 0, 0.2),
        ):
            c.create_arc(
                cx - radius, cy - radius, cx + radius, cy + radius,
                start=(self.angle * direction + offset) % 360, extent=extent if extent < 360 else 359.9,
                style="arc", outline=blend(BACKGROUND, color, strength), width=width,
            )

        # 가운데 빛나는 공: 안쪽으로 갈수록 밝고, 왼쪽 위에 밝은 점을 두어 둥글게 보이게 한다.
        core = 50 + 14 * energy
        for step in range(7, 0, -1):
            r = core + step * 5
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline="", fill=blend(BACKGROUND, color, 0.07 + 0.03 * (8 - step)))
        # 소리 막대: 가운데를 빙 둘러 목소리 크기만큼 튀어나온다. 대기 중에도 움직여서 마이크가 살아 있음을 알 수 있다.
        for i in range(self.BARS):
            wave = 0.5 + 0.5 * math.sin(now * 7.0 + i * 1.7) * math.sin(now * 3.1 + i * 0.53)
            goal = energy * (0.25 + 0.75 * wave)
            self.bars[i] += (goal - self.bars[i]) * 0.4
            a = math.radians(i * 360 / self.BARS - 90)
            r1, r2 = core + 7, core + 10 + 30 * self.bars[i]
            c.create_line(
                cx + r1 * math.cos(a), cy + r1 * math.sin(a), cx + r2 * math.cos(a), cy + r2 * math.sin(a),
                fill=blend(color, "#ffffff", 0.5 * self.bars[i]), width=3,
            )

        # 가운데 빛나는 공의 속
        for step in range(10):
            t = step / 9
            r = core * (1 - 0.82 * t)
            ox, oy = -core * 0.22 * t, -core * 0.26 * t
            c.create_oval(
                cx + ox - r, cy + oy - r, cx + ox + r, cy + oy + r, outline="",
                fill=blend(blend(BACKGROUND, color, 0.3 + 0.25 * energy), "#ffffff", 0.07 * step * (0.6 + 0.5 * energy)),
            )
        c.create_oval(cx - core, cy - core, cx + core, cy + core, outline=color, width=2)
        c.create_text(cx, cy, text=" ".join(self.name.upper()), fill="#ffffff", font=(self.font, 14, "bold"))

        # 상태 알림 띠
        text = label
        if state == "standby":
            text = "소리가 들립니다…" if board.hearing else f"대기 중 · “{self.name}” 하고 불러 주세요"
        elif state == "awake":
            text = "듣고 있습니다 · 말씀하세요"
        self._round(40, 396, w - 40, 432, 18, fill=blend(BACKGROUND, color, 0.14), outline=blend(BACKGROUND, color, 0.6))
        c.create_text(cx, 414, text=text, fill=blend(color, "#ffffff", 0.35), font=(self.font, 12, "bold"))

        # 마이크 크기: 칸칸이 차오르는 막대
        c.create_text(22, 456, text="마이크", anchor="w", fill="#5f7f93", font=(self.font, 9))
        left, right, cells = 70, w - 22, 28
        gap = (right - left) / cells
        lit = round(min(1.0, level) * cells)
        for i in range(cells):
            shade = blend(color, "#ffffff", 0.5 * i / cells) if i < lit else blend(BACKGROUND, color, 0.16)
            c.create_rectangle(left + i * gap, 450, left + i * gap + gap - 3, 462, outline="", fill=shade)

        # 마지막 대화
        y = 480
        if board.heard:
            y = self._line(y, "나", board.heard, "#9fd8ea", color)
        if board.reply:
            y = self._line(y, self.name, board.reply, "#ffffff", color)
        if board.ignored and state == "standby":
            self._line(y, "넘김", board.ignored, "#566b78", color)

    def _backdrop(self, color: str, cx: float, cy: float) -> None:
        """바탕: 옅은 모눈, 가운데에서 퍼지는 빛, 네 귀의 꺾쇠."""
        c, w, h = self.canvas, self.WIDTH, self.HEIGHT
        for step in range(6, 0, -1):
            r = 60 + step * 34
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline="", fill=blend(BACKGROUND, color, 0.012 * (7 - step)))
        grid = blend(BACKGROUND, color, 0.07)
        for x in range(0, w, 38):
            c.create_line(x, 0, x, h, fill=grid)
        for y in range(0, h, 38):
            c.create_line(0, y, w, y, fill=grid)
        edge, n = blend(BACKGROUND, color, 0.75), 16
        for x, y, dx, dy in ((8, 8, 1, 1), (w - 8, 8, -1, 1), (8, h - 8, 1, -1), (w - 8, h - 8, -1, -1)):
            c.create_line(x + dx * n, y, x, y, x, y + dy * n, fill=edge, width=2)

    def _round(self, x1: float, y1: float, x2: float, y2: float, r: float, **style) -> None:
        """모서리가 둥근 네모."""
        points = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
            x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        self.canvas.create_polygon(points, smooth=True, **style)

    def _line(self, y: float, who: str, text: str, ink: str, color: str) -> float:
        if len(text) > 64:
            text = text[:63] + "…"
        c, w = self.canvas, self.WIDTH
        words = c.create_text(34, y + 26, text=text, anchor="nw", width=w - 68, fill=ink, font=(self.font, 10))
        bottom = c.bbox(words)[3] + 10
        self._round(20, y, w - 20, bottom, 12, fill=blend(BACKGROUND, color, 0.07), outline=blend(BACKGROUND, color, 0.3))
        c.tag_raise(words)
        c.create_text(34, y + 7, text=who, anchor="nw", fill=blend(BACKGROUND, color, 0.85), font=(self.font, 8, "bold"))
        return bottom + 8
