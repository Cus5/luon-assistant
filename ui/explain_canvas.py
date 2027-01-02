"""설명 화면: 한 줄 답과 핵심, 숫자, 비교표를 보고서처럼 보여 준다. 하는 법은 순서대로 보여 준다.

물건 찾기 화면(ShopCanvas)의 그리는 도구(글, 선, 상자, 누를 자리)를 그대로 쓴다.
내용은 AI가 쓴 글이므로 글자로만 그린다.
"""
import re
import tkinter as tk

from assistant import explain

from .shop_canvas import ACCENT, HI, INK, LINE, LINE2, LOW, MID, PICK, ShopCanvas

BOTTOM = 962   # 이 아래로는 그리지 않는다(아래 줄의 단축키 안내와 겹친다)


class ExplainCanvas(ShopCanvas):
    def __init__(self, host, item):
        tk.Canvas.__init__(self, host.root, bg=INK, highlightthickness=0)
        self.host, self.result = host, item
        self.view, self.current, self.saved = item.kind, explain.BOARD.current, ""
        self.fonts, self.photos, self.zones = {}, {}, []
        self.scale, self.ox, self.oy, self.wide = 1.0, 0, 0, True
        self.previous = host.root.focus_get()
        self.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.lift(self)
        self.focus_set()
        self.bind("<Configure>", lambda _: self.paint())
        self.bind("<MouseWheel>", lambda e: self.step(-1 if e.delta > 0 else 1))
        self.bind("<Button-1>", self.click)
        self.bind("<Key>", self.key)
        explain.BOARD.open = True
        self.clock = self.after(20000, self.tick)

    # ------------------------------------------------------------ 바깥에서 부르는 것

    def show(self, item):
        self.result, self.view, self.current, self.saved = item, item.kind, 0, ""
        self.paint()

    def select(self, index):
        """하는 법에서 지금 보는 단계를 옮긴다."""
        if self.result.steps and 0 <= index < len(self.result.points):
            self.current = explain.BOARD.current = index
            self.paint()

    def step(self, direction):
        self.select(self.current + direction)

    def close(self):
        explain.BOARD.open = False
        self.after_cancel(self.clock)
        self.host.explain = None
        self.destroy()
        if self.previous and self.previous.winfo_exists():
            self.previous.focus_set()
        return "break"

    def deeper(self, index):
        """핵심 하나를 골랐다. 그 부분을 더 자세히 설명해 달라고 루온에게 청한다."""
        if 0 <= index < len(self.result.points):
            self.host.s.submit(f"{index + 1}번 “{self.result.points[index].title}” 부분을 더 자세히 설명해 줘")

    def save(self):
        """지금 설명을 보고서로 남긴다. AI를 다시 부르지 않고 화면에 있는 내용 그대로 적는다."""
        from assistant.skills import REGISTRY

        writer, ctx = REGISTRY.get("write_report"), getattr(self.host.s, "ctx", None)
        try:
            if writer is None or ctx is None:
                raise LookupError
            answer = writer.func(ctx, self.result.headline, explain.markdown(self.result))
            self.saved = "보고서로 저장했어요" if answer.startswith("문서를 저장했습니다") else "저장하지 못했어요"
        except Exception:  # noqa: BLE001 - 저장이 안 돼도 화면은 그대로 둔다
            self.saved = "저장하지 못했어요"
        self.paint()
        return "break"

    # ------------------------------------------------------------ 입력

    def key(self, event):
        key = event.keysym
        if key == "Escape":
            return self.close()
        if key == "F11":
            return None
        if event.state & 4:   # Ctrl 단축키는 창이 처리한다. 대화로 갈 때는 이 화면을 걷는다.
            if key.lower() == "s":
                return self.save()
            if key.lower() == "l":
                self.close()
            return None
        if key.isdigit() and 1 <= int(key) <= len(self.result.points):
            self.select(int(key) - 1) if self.result.steps else self.deeper(int(key) - 1)
        elif key in ("Left", "Right", "Up", "Down", "Return", "KP_Enter"):
            self.step(-1 if key in ("Left", "Up") else 1)
        return "break"

    # ------------------------------------------------------------ 그리는 도구

    def hair(self):
        return 1 / self.scale if self.scale < 1 else 1

    def lines(self, value, size, width, most, bold=False):
        return len(self.fit(value, self.font(size, bold), width, most)) if value else 0

    def balanced(self, value, size, width, most):
        """여러 줄이 되는 제목을 줄 길이가 비슷하게 나눌 너비. 마지막 줄에 한 낱말만 남지 않게 한다."""
        font = self.font(size, True)
        whole = self.fit(value, font, width, most)
        if len(whole) < 2 or whole[-1].endswith("…"):
            return width
        low, high, same = width / 2, width, "".join(whole).replace(" ", "")
        for _ in range(7):
            middle = (low + high) / 2
            trial = self.fit(value, font, middle, most)
            if len(trial) == len(whole) and "".join(trial).replace(" ", "") == same:
                high = middle
            else:
                low = middle
        return high

    def head(self, x, y, title, width, sub=""):
        """작은 제목과 그 아래 줄. 줄의 높이를 돌려준다."""
        right = self.text(x, y, title, 19, bold=True, width=width - 120)
        if sub:
            self.text(right + 12, y + 2, sub, 14, LOW)
        self.rule(x, y + 26, width, LINE2)
        return y + 26

    def mixed(self, x, y, value, size, color=HI):
        """숫자와 영문은 숫자용 글꼴로, 한글은 한글 글꼴로 이어 쓴다. 오른쪽 끝을 돌려준다."""
        for run in re.findall(r"[ -~]+|[^ -~]+", value):
            x = self.text(x, y, run, size, color, bold=True, din=run.isascii())
        return x

    def rich(self, x, y, value, strong, size, width, most, gap, color=MID):
        """글을 쓰되 strong 구절만 밝게 쓴다."""
        font = self.font(size)
        start = value.find(strong) if strong else -1
        end, at = start + len(strong), 0
        for i, row in enumerate(self.fit(value, font, width, most)):
            core = row[:-1] if row.endswith("…") and value.find(row, at) < 0 else row
            begin = value.find(core, at)
            if begin < 0:
                begin = at
            at = begin + len(core)
            a, b = max(start, begin) - begin, min(end, at) - begin
            pieces = [(row[:a], color), (row[a:b], HI), (row[b:], color)] if start >= 0 and a < b else [(row, color)]
            left = x
            for piece, fill in pieces:
                if piece:
                    self.text(left, y + i * size * gap, piece, size, fill, din=False)
                    left += font.measure(piece) / self.scale

    def number_box(self, x, y, number, size, now=False):
        if now:
            self.box(x, y, size, size, ACCENT)
            self.text(x + size / 2, y + size / 2, number, size * .58, INK, bold=True, anchor="center", din=True)
        else:
            self.badge(x, y, number, size)

    def keycaps(self, x, y, keys, fill):
        for i, key in enumerate(keys):
            din = key.isascii()
            width = self.font(15, True, din).measure(key) / self.scale + 20
            self.box(x, y - 14, width, 28, fill, LINE2)
            self.text(x + width / 2, y, key, 15, HI, bold=True, anchor="center", din=din)
            x += width
            if i < len(keys) - 1:
                self.text(x + 9, y, "+", 14, LOW, anchor="center", din=True)
                x += 18

    # ------------------------------------------------------------ 왼쪽: 한 줄 답과 말로 하는 부분

    def rail(self):
        item = self.result
        label = "하는 법" if item.steps else "설명"
        self.text(72, 147, f"{label}  ·  {item.topic}" if item.topic else label, 15, ACCENT, bold=True, width=448)
        count = self.lines(item.headline, 40, 448, 4, True)
        self.text(72, 194, item.headline, 40, bold=True, width=self.balanced(item.headline, 40, 448, 4), lines=4, gap=52 / 40)
        y = 194 + 52 * (count - 1) + 62
        if item.question:
            right = self.text(72, y, "물은 것  ", 16, MID)
            self.text(right, y, f"“{item.question}”", 16, HI, bold=True, width=520 - right)
        y += 64
        say = item.summary or "자세한 내용은 오른쪽에 정리해 뒀어요."
        self.text(72, y, "루온이 말로 하는 부분", 13, LOW)
        top = y + 20
        count = self.lines(say, 22, 424, 5)
        self.box(72, top, 3, count * 34 + 2, ACCENT)
        self.text(96, top + 18, say, 22, width=424, lines=5, gap=34 / 22)
        y = top + count * 34 + 68
        hows = ((("따라 하기", "“다음”, “2번 다시 말해 줘”"), ("더 묻기", "궁금한 것을 이어서 물어보기"),
                 ("남기기", "“보고서로 저장해 줘”")) if item.steps else
                (("더 쉽게", "“더 쉽게 다시 설명해 줘”"), ("더 깊게", "“2번만 자세히”"), ("남기기", "“보고서로 저장해 줘”")))
        for i, (name, how) in enumerate(hows):
            if y > 940:
                break
            if i:
                self.rule(72, y - 23, 448)
            self.text(72, y, name, 16, HI, bold=True)
            self.text(238, y, how, 16, MID, width=282)
            y += 46
        self.box(576, 136, self.hair(), 812, LINE)

    def foot(self, pairs):
        self.keys(72, 1018, pairs + [("Ctrl+S", "보고서로 저장", self.save), ("Ctrl+L", "대화", None)])
        note = self.saved or "AI가 정리한 설명이에요. 중요한 내용은 한 번 더 확인하세요"
        self.text(1848, 1018, note, 15, ACCENT if self.saved else LOW, anchor="e")

    # ------------------------------------------------------------ 큰 화면: 무엇인지 설명할 때

    def explain_full(self):
        item = self.result
        self.rail()
        x, width = 624, 1224
        y = self.head(x, 141, explain.points_title(item), width)
        font = self.font(21, True)                # 제목이 길면 제목 칸을 넓힌다("흔들린 분자가 빛을 다시 냅니다")
        name = min(400, max([220] + [font.measure(point.title) / self.scale + 16 for point in item.points]))
        room = width - 64 - name
        for i, point in enumerate(item.points):
            height = 67 + 28 * max(0, self.lines(point.text, 19, room, 2) - 1)
            if y + height > BOTTOM:
                break
            if i:
                self.rule(x, y, width)
            self.badge(x, y + 21, i + 1, 26)
            self.text(x + 48, y + 34, point.title, 21, bold=True, width=name)
            if point.text:
                self.rich(x + 64 + name, y + 34, point.text, point.strong, 19, room, 2, 28 / 19)
            self.zone(x, y, width, height, lambda index=i: self.deeper(index))
            y += height
        if item.numbers and y + 190 < BOTTOM:
            line = self.head(x, y + 57, "숫자로 보면", width)
            column = width / 3
            for i, number in enumerate(item.numbers):
                left = x + column * i + (33 if i else 0)
                if i:
                    self.box(x + column * i, line, self.hair(), 131, LINE)
                right = self.mixed(left, line + 43, number.value, 42)
                if number.unit:
                    self.text(right + 6, line + 49, number.unit, 21, HI, bold=True, din=number.unit.isascii())
                self.text(left, line + 91, number.text, 16, MID, width=column - 66, lines=2, gap=25 / 16)
            y = line + 131
        if (item.rows or item.notes) and y + 130 < BOTTOM:
            both = bool(item.rows and item.notes)
            if item.rows:
                self.table(x, y + 62, 600 if both else width)
            if item.notes:
                self.notes(1288 if both else x, y + 62, 560 if both else width)
        self.foot([("Esc", "닫기", self.close), (f"1–{len(item.points)}", "그 부분 자세히", None)])

    def table(self, x, top, width):
        item = self.result
        line = self.head(x, top, item.table_title or "비교", width)
        font = self.font(15, False, False)       # 줄 이름이 길면 그 칸을 넓힌다("주행 중 배기가스")
        side = min(170, max([72] + [font.measure(label) / self.scale for label, _ in item.rows])) + 32
        column = (width - side) / len(item.columns)
        size = 17 if column >= 220 else 15
        for i, name in enumerate(item.columns):
            self.text(x + side + column * i, line + 24, name, 15, ACCENT, bold=True, width=column - 14, din=False)
        y = line + 45
        for label, cells in item.rows:
            if y + 47 > BOTTOM:
                break
            self.rule(x, y, width)
            self.text(x, y + 24, label, 15, LOW, width=side - 16, din=False)
            for i, cell in enumerate(cells):
                self.text(x + side + column * i, y + 24, cell or "–", size, HI if cell else LOW, width=column - 14, din=False)
            y += 47

    def notes(self, x, top, width):
        item = self.result
        y = self.head(x, top, explain.notes_title(item), width)
        before = None
        font = self.font(14, True, False)         # "오해", "사실"보다 긴 이름이 있으면 이름을 글 위에 쓴다("구름은 왜 흴까")
        stacked = any(font.measure(note.label) / self.scale > 58 for note in item.notes)
        for i, note in enumerate(item.notes):
            above = stacked and bool(note.label)
            inner = width - 64 if note.label and not above else width
            height = 26 + 25 * self.lines(note.text, 17, inner, 3) + (27 if above else 0)
            paired = not stacked and before == "오해" and note.label in explain.GOOD_LABELS   # 오해와 사실은 한 묶음으로 붙인다
            if paired:
                y -= 12
            if y + height > BOTTOM:
                break
            if i and not paired:
                self.rule(x, y, width)
            if note.label:
                self.text(x, y + 27, note.label, 15 if above else 14, ACCENT if note.label in explain.GOOD_LABELS else MID,
                          bold=True, width=width if above else 58, din=False)
            self.text(x + width - inner, y + (54 if above else 27), note.text, 17, MID if note.label == "오해" else HI,
                      width=inner, lines=3, gap=25 / 17, din=False)
            y += height
            before = note.label

    # ------------------------------------------------------------ 큰 화면: 하는 법을 알려 줄 때

    def step_height(self, point, width):
        title, text = self.lines(point.title, 22, width, 2, True), self.lines(point.text, 17, width, 2)
        return 39 + 31 * (title - 1) + (41 if point.keys else 0) + (33 + 26 * (text - 1) if text else 0) + 36

    def first_shown(self, heights, top, bottom):
        """지금 보는 단계가 화면 안에 들어오도록, 몇 번째 단계부터 그릴지 고른다."""
        first = 0
        while first < self.current and top + sum(heights[first:self.current + 1]) > bottom:
            first += 1
        return first

    def howto_full(self):
        item = self.result
        self.rail()
        x, width = 624, 660 if item.notes else 1224
        inner = width - 70
        y = self.head(x, 141, explain.points_title(item), width, f"{len(item.points)}단계")
        heights = [self.step_height(point, inner) for point in item.points]
        first = self.first_shown(heights, y, BOTTOM - 6)
        for i in range(first, len(item.points)):
            point, height, now = item.points[i], heights[i], i == self.current
            if y + height > BOTTOM:
                break
            if now:
                self.box(x - 18, y, width + 36, height, PICK)
                self.box(x - 18, y, 3, height, ACCENT)
            elif i > first and i - 1 != self.current:
                self.rule(x, y, width)
            middle = y + 39
            self.number_box(x, middle - 13, i + 1, 26, now)
            title = self.lines(point.title, 22, inner, 2, True)
            right = self.text(x + 48, middle, point.title, 22, bold=True, width=inner, lines=2, gap=31 / 22)
            if now and title == 1 and right + 90 < x + width:
                self.text(right + 12, middle + 2, "지금 단계", 13, ACCENT, bold=True)
            middle += 31 * (title - 1)
            if point.keys:
                middle += 41
                self.keycaps(x + 48, middle, point.keys, PICK if now else INK)
            if point.text:
                self.text(x + 48, middle + 33, point.text, 17, MID, width=inner, lines=2, gap=26 / 17, din=False)
            self.zone(x - 18, y, width + 36, height, lambda index=i: self.select(index))
            y += height
        if item.notes:
            x, width = 1348, 500
            y = self.head(x, 141, explain.notes_title(item), width)
            for i, note in enumerate(item.notes):
                label, text = self.lines(note.label, 17, width, 2, True), self.lines(note.text, 17, width, 3)
                height = 26 + 25 * label + 29 * text + (3 if label else 0)
                if y + height > BOTTOM:
                    break
                if i:
                    self.rule(x, y, width)
                middle = y + 28
                if label:
                    self.text(x, middle, note.label, 17, HI, bold=True, width=width, lines=2, gap=25 / 17, din=False)
                    middle += 25 * (label - 1) + 29
                self.text(x, middle, note.text, 17, MID, width=width, lines=3, gap=29 / 17, din=False)
                y += height
        self.foot([("Esc", "닫기", self.close), ("↑ ↓", "앞뒤 단계", lambda: self.step(1))])

    # ------------------------------------------------------------ 작은 창

    def explain_small(self):
        item = self.result
        label = "하는 법" if item.steps else "설명"
        self.text(24, 33, f"{label}  ·  {item.topic}" if item.topic else label, 15, ACCENT, bold=True, width=300)
        self.text(422, 33, "닫기 Esc", 14, LOW, anchor="e")
        self.zone(350, 14, 80, 40, self.close)
        count = self.lines(item.headline, 23, 398, 2, True)
        self.text(24, 66, item.headline, 23, bold=True, width=self.balanced(item.headline, 23, 398, 2), lines=2, gap=31 / 23)
        y = 66 + 31 * count + 4
        if item.summary:
            count = self.lines(item.summary, 15, 380, 4)
            self.box(24, y, 3, count * 23, ACCENT)
            self.text(38, y + 12, item.summary, 15, width=380, lines=4, gap=23 / 15)
            y += count * 23 + 46
        else:
            y += 20
        texts = [(" + ".join(point.keys) + "  ·  " if point.keys else "") + point.text for point in item.points]
        heights = [52 + 21 * self.lines(text, 14, 362, 2) for text in texts]
        first = self.first_shown(heights, y, 560) if item.steps else 0
        for i in range(first, len(item.points)):
            point, height, now = item.points[i], heights[i], item.steps and i == self.current
            if y + height > 560:
                break
            if now:
                self.box(14, y, 418, height, PICK)
            self.rule(24, y, 398)
            self.number_box(24, y + 15, i + 1, 22, now)
            self.text(60, y + 26, point.title, 16, bold=True, width=362, din=False)
            if texts[i]:
                self.text(60, y + 50, texts[i], 14, MID, width=362, lines=2, gap=21 / 14, din=False)
            action = (lambda index=i: self.select(index)) if item.steps else (lambda index=i: self.deeper(index))
            self.zone(14, y, 418, height, action)
            y += height
        self.rule(24, 566, 398)
        self.text(24, 590, self.saved or ("“다음”이라고 하면 읽어 줘요" if item.steps else "숫자와 표는 큰 화면에서 보여요"), 13, LOW)
        self.text(422, 590, "크게 보기 F11", 13, LOW, anchor="e")

    howto_small = explain_small
