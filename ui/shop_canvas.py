"""물건 찾기 화면: 사진과 비교표, 하나를 골랐을 때의 자세한 화면.

쇼핑몰 페이지에서 온 글은 글자로만 그린다. 결제는 하지 않고, 고른 쇼핑몰을 브라우저로 열어 주기만 한다.
"""
import tkinter as tk
import urllib.parse
import webbrowser
from datetime import datetime
from tkinter import font as tkfont

from PIL import Image, ImageOps, ImageTk

from assistant import shop

INK, HI, MID, LOW = "#0b0e18", "#f4f6ff", "#a0adc5", "#7d89a3"
LINE, LINE2, ACCENT, PICK, TILE = "#1e2536", "#2c3550", "#86bcff", "#101828", "#141a29"
DIN = "Bahnschrift"
WEEKDAYS = "월화수목금토일"
PER_PAGE = 4
BOLD_CELLS = ("무료", "값에 포함", "포함")


class ShopCanvas(tk.Canvas):
    def __init__(self, host, result):
        super().__init__(host.root, bg=INK, highlightthickness=0)
        self.host, self.result = host, result
        self.view, self.index, self.page, self.offset = "table", 0, 0, 0
        self.opened, self.fonts, self.photos, self.zones = "", {}, {}, []
        self.scale, self.ox, self.oy, self.wide = 1.0, 0, 0, True
        self.previous = host.root.focus_get()
        self.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.lift(self)
        self.focus_set()
        self.bind("<Configure>", lambda _: self.paint())
        self.bind("<MouseWheel>", lambda e: self.step(-1 if e.delta > 0 else 1))
        self.bind("<Button-1>", self.click)
        self.bind("<Key>", self.key)
        shop.BOARD.open = True
        self.clock = self.after(20000, self.tick)

    # ------------------------------------------------------------ 바깥에서 부르는 것

    def show(self, result):
        self.result, self.view, self.index, self.page, self.offset, self.photos = result, "table", 0, 0, 0, {}
        self.paint()

    def detail(self, index):
        if 0 <= index < len(self.result.items):
            self.view, self.index, self.opened = "detail", index, ""
            self.paint()

    def back(self):
        self.view = "table"
        self.page = self.index // PER_PAGE * PER_PAGE
        self.offset = max(0, min(self.index, len(self.result.items) - PER_PAGE))
        self.paint()

    def close(self):
        shop.BOARD.open = False
        self.after_cancel(self.clock)
        self.host.shop = None
        self.destroy()
        if self.previous and self.previous.winfo_exists():
            self.previous.focus_set()
        return "break"

    def open_mall(self):
        url = self.result.items[self.index].url
        if urllib.parse.urlsplit(url).scheme in ("http", "https"):
            webbrowser.open(url)
            self.opened = url
            self.paint()

    def hold(self):
        """창이 화면을 다시 그린 뒤에도 맨 위에 있고 키 입력을 받게 한다."""
        tk.Misc.lift(self)
        if self.focus_get() is not self:
            self.focus_set()

    # ------------------------------------------------------------ 입력

    def tick(self):
        self.paint()
        self.clock = self.after(20000, self.tick)

    def click(self, event):
        self.focus_set()
        for x0, y0, x1, y1, action in reversed(self.zones):
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                action()
                return

    def step(self, direction):
        count = len(self.result.items)
        if self.view == "detail":
            self.detail((self.index + direction) % count)
        elif self.wide:
            if 0 <= self.page + direction * PER_PAGE < count:
                self.page += direction * PER_PAGE
                self.paint()
        else:
            self.offset = max(0, min(count - PER_PAGE, self.offset + direction))
            self.paint()

    def key(self, event):
        key = event.keysym
        if key == "Escape":
            return self.close()
        if key == "F11":
            return None
        if event.state & 4:   # Ctrl 단축키는 창이 처리한다. 대화로 갈 때는 이 화면을 걷는다.
            if key.lower() == "l":
                self.close()
            return None
        if key.isdigit() and 1 <= int(key) <= len(self.result.items):
            self.detail(int(key) - 1)
        elif key in ("Left", "Right", "Up", "Down"):
            self.step(1 if key in ("Right", "Down") else -1)
        elif self.view == "detail" and key == "BackSpace":
            self.back()
        elif self.view == "detail" and key in ("Return", "KP_Enter"):
            self.open_mall()
        return "break"

    # ------------------------------------------------------------ 그리는 도구

    def font(self, size, bold=False, din=False):
        key = (max(1, round(size * self.scale)), bold, din)
        if key not in self.fonts:
            self.fonts[key] = tkfont.Font(root=self, family=DIN if din else self.host.ko, size=-key[0],
                                          weight="bold" if bold else "normal")
        return self.fonts[key]

    def fit(self, value, font, width, lines=1):
        """너비에 맞게 줄을 나눈다. 다 못 넣으면 마지막 줄 끝을 …로 줄인다."""
        limit, out, rest = width * self.scale, [], str(value)
        while rest and len(out) < lines:
            if font.measure(rest) <= limit:
                out.append(rest)
                rest = ""
                break
            cut, high = 1, len(rest)
            while cut < high:   # 이 줄에 들어가는 가장 긴 앞부분
                middle = (cut + high + 1) // 2
                if font.measure(rest[:middle]) <= limit:
                    cut = middle
                else:
                    high = middle - 1
            space = rest.rfind(" ", 0, cut + 1)
            if len(out) < lines - 1 and space > cut * 0.5:
                cut = space
            out.append(rest[:cut].rstrip())
            rest = rest[cut:].lstrip()
        if rest and out:
            last = out[-1]
            while last and font.measure(last + "…") > limit:
                last = last[:-1]
            out[-1] = last.rstrip() + "…"
        return out

    def text(self, x, y, value, size, color=HI, bold=False, anchor="w", width=None, lines=1, gap=1.35, din=None):
        """글을 쓴다. y는 첫 줄의 가운데. 쓴 글의 오른쪽 끝(시안 좌표)을 돌려준다."""
        value = str(value)
        font = self.font(size, bold, value.isascii() if din is None else din)
        rows = self.fit(value, font, width, lines) if width else [value]
        right = x
        for i, row in enumerate(rows):
            self.create_text(self.ox + x * self.scale, self.oy + (y + i * size * gap) * self.scale,
                             text=row, anchor=anchor, fill=color, font=font)
            right = max(right, x + font.measure(row) / self.scale)
        return right

    def box(self, x, y, w, h, fill=LINE, outline=""):
        s = self.scale
        self.create_rectangle(self.ox + x * s, self.oy + y * s, self.ox + (x + w) * s, self.oy + (y + h) * s,
                              fill=fill, outline=outline, width=max(1, round(s)) if outline else 0)

    def rule(self, x, y, w, color=LINE):
        self.box(x, y, w, 1 / self.scale if self.scale < 1 else 1, color)

    def zone(self, x, y, w, h, action):
        s = self.scale
        self.zones.append((self.ox + x * s, self.oy + y * s, self.ox + (x + w) * s, self.oy + (y + h) * s, action))

    def photo(self, item, x, y, w, h):
        size = max(1, round(w * self.scale)), max(1, round(h * self.scale))
        if item.photo is None:
            self.box(x, y, w, h, TILE)
            if item.source == "search" and h >= 150:   # 읽기를 막은 쇼핑몰: 어디 것인지와 왜 사진이 없는지
                self.text(x + w / 2, y + h / 2 - 14, item.mall, min(22, w / 10), MID, bold=True, anchor="center", width=w - 16)
                self.text(x + w / 2, y + h / 2 + 16, "사진은 쇼핑몰에서 볼 수 있어요", 13, LOW, anchor="center")
            else:
                self.text(x + w / 2, y + h / 2, item.mall if item.source == "search" else "사진 없음", min(15, h / 5), LOW,
                          anchor="center", width=w - 8)
            return
        key = (id(item), size)
        if key not in self.photos:
            self.photos[key] = ImageTk.PhotoImage(ImageOps.fit(item.photo, size, Image.LANCZOS), master=self)
        self.create_image(self.ox + x * self.scale, self.oy + y * self.scale, image=self.photos[key], anchor="nw")

    def price(self, item, x, y, size, color=HI, value=None):
        """값을 쓴다. 숫자는 숫자용 글꼴, 단위는 작게. 오른쪽 끝을 돌려준다."""
        digits, unit = shop.money(item, value)
        if not digits:
            return self.text(x, y, unit, size * .5, LOW)
        right = self.text(x, y, digits, size, color, bold=True, din=True)
        return self.text(right + size * .08, y + size * .12, unit.strip(), size * .5, color, bold=True, din=False)

    def badge(self, x, y, number, size=24):
        self.box(x, y, size, size, INK, LINE2)
        self.text(x + size / 2, y + size / 2, number, size * .58, ACCENT, bold=True, anchor="center", din=True)

    def tag(self, x, y, label="가장 쌈", size=13):
        width = self.font(size, True).measure(label) / self.scale + size * 1.2
        self.box(x, y - size * .85, width, size * 1.7, ACCENT)
        self.text(x + size * .6, y, label, size, INK, bold=True)

    def keys(self, x, y, pairs, size=15):
        for key, label, action in pairs:
            start = x
            x = self.text(x, y, key, size - 1, HI, bold=True) + size * .55
            x = self.text(x, y, label, size, MID) + size * 1.9
            if action:
                self.zone(start - 6, y - size, x - start - size, size * 2, action)
        return x

    @property
    def stamp(self):
        where = "네이버 쇼핑에서 받은" if self.result.naver == "ok" else "쇼핑몰 페이지에서 읽은"
        note = f"{self.result.at:%H:%M}에 {where} 값이에요. 쇼핑몰에서 달라질 수 있어요."
        if self.result.indirect:
            note += f"   직접 읽지 못한 곳(검색에 나온 값): {', '.join(self.result.indirect)}"
        return note + (f"   읽지 못한 곳: {', '.join(self.result.failed)}" if self.result.failed else "")

    def cheapest(self, item):
        """직접 읽은 값 가운데 가장 싼 물건인가. 검색에 나온 값이나 어긋난 값에는 붙이지 않는다."""
        return item is self.result.best

    # ------------------------------------------------------------ 화면

    def paint(self):
        w, h = self.winfo_width(), self.winfo_height()
        if w < 8 or h < 8:
            return
        self.delete("all")
        self.zones = []
        self.wide = w >= 960 and h >= 540
        width, height = (1920, 1080) if self.wide else (446, 616)
        scale = min(w / width, h / height)
        if scale != self.scale:
            self.fonts, self.photos = {}, {}
        self.scale, self.ox, self.oy = scale, (w - width * scale) / 2, (h - height * scale) / 2
        if self.wide:
            now = datetime.now()
            self.text(72, 55, "L  U  O  N", 17, HI, bold=True, din=True)
            self.text(1848, 52, f"{now:%H:%M}", 21, HI, bold=True, anchor="e", din=True)
            self.text(1772, 53, f"{now.month}월 {now.day}일 {WEEKDAYS[now.weekday()]}요일", 15, MID, anchor="e")
            self.rule(72, 985, 1776)
        getattr(self, f"{self.view}_{'full' if self.wide else 'small'}")()

    def table_full(self):
        result, items = self.result, self.result.items
        shown, rows = items[self.page:self.page + PER_PAGE], self.result.all_rows
        self.text(72, 147, f"물건 찾기  ·  {result.title}", 15, ACCENT, bold=True, width=448)
        self.text(72, 192, result.title, 38, bold=True, width=448)
        self.text(72, 238, f"{len(items)}개를 골랐어요", 38, bold=True)
        self.text(self.text(72, 293, "찾은 조건  ", 16, MID), 293, result.title, 16, HI, width=340)
        self.text(72, 324, f"값이 싼 순서로 {len(items)}개", 16, MID)
        say = result.summary or "사진을 누르면 하나씩 자세히 볼 수 있어요."
        count = len(self.fit(say, self.font(22), 424, 5))
        self.box(72, 380, 3, count * 34 + 2, ACCENT)
        self.text(96, 398, say, 22, width=424, lines=5, gap=34 / 22)
        y = 380 + count * 34 + 68
        for i, (label, how) in enumerate((("자세히 보기", "사진을 누르거나 “1번 자세히 보여 줘”"),
                                          ("조건 바꾸기", "“30만 원 아래만”처럼 말하기"),
                                          ("다른 물건", "“다른 것 더 보여 줘”"))):
            if i:
                self.rule(72, y - 23, 448)
            self.text(72, y, label, 16, HI, bold=True)
            self.text(238, y, how, 16, MID, width=282)
            y += 46
        self.box(576, 136, 1 / self.scale if self.scale < 1 else 1, 812, LINE)

        row_h = min(46, (868 - 496) / max(1, len(rows)))
        bottom = 496 + row_h * len(rows)
        for i, item in enumerate(shown):
            x, number, best = 756 + 273 * i, self.page + i + 1, self.cheapest(item)
            if best:
                self.box(x, 104, 273, bottom - 104, PICK)
                self.box(x, 104, 273, 2, ACCENT)
            self.badge(x + 12, 121, number)
            if best:
                self.tag(x + 48, 133)
            self.photo(item, x + 12, 156, 249, 214)
            self.text(x + 12, 396, item.name, 18, bold=True, width=249, lines=2, gap=24 / 18)
            right = self.price(item, x + 12, 458, 36, ACCENT if best else HI)
            if item.note:
                self.text(right + 10, 463, item.note, 13, LOW)
            self.zone(x, 104, 273, 392, lambda index=number - 1: self.detail(index))
        for r, row in enumerate(rows):
            y = 496 + row_h * r
            self.rule(624, y, 1224)
            self.text(624, y + row_h / 2, row, 15, LOW)
            for i, item in enumerate(shown):
                value = item.cell(row)
                self.text(768 + 273 * i, y + row_h / 2, value, 17, LOW if value == shop.UNKNOWN else HI,
                          bold=value in BOLD_CELLS, width=249)
        self.text(624, bottom + 30, self.stamp, 15, LOW, width=1050)
        last = self.page + len(shown)
        self.text(1848, bottom + 30, f"{self.page + 1}–{last}" + (f" / {len(items)}" if len(items) > PER_PAGE else ""),
                  15, LOW, anchor="e", din=True)
        pairs = [("Esc", "닫기", self.close), (f"1–{len(items)}", "자세히", None)]
        if len(items) > PER_PAGE:
            pairs.append(("← →", "다른 4개", lambda: self.step(1 if last < len(items) else -1)))
        self.keys(72, 1018, pairs + [("Ctrl+L", "대화", None)])
        self.text(1848, 1018, "읽지 못한 항목은 “확인 못 함”으로 보여요", 15, LOW, anchor="e")

    def points(self, item):
        """좋은 점과 살필 점. AI가 적어 준 것에, 읽은 자료로 알 수 있는 것을 보탠다."""
        count = len(self.result.items)
        good, watch = list(item.good[:2]), list(item.watch[:2])
        if self.cheapest(item) and count > 1 and len(good) < 2:
            good.append(self.lead(item) + ".")
        if item.source == "search":
            watch.insert(0, "쇼핑몰이 읽기를 막아, 검색에 나온 이름과 값이에요. 지금과 다를 수 있어요.")
        if item.rating and item.rating >= 4 and len(good) < 2:
            good.append(f"후기 평점이 {item.review}예요.")
        if item.source == "page" and item.unsure and len(watch) < 2:
            watch.append("페이지 안에서 값이 서로 달라요. 쇼핑몰에서 확인해 주세요.")
        if item.source != "search" and item.cell("배송비") == shop.UNKNOWN and len(watch) < 2:
            watch.append("배송비는 확인하지 못했어요.")
        return [("좋은 점", text) for text in good] + [("살필 점", text) for text in watch[:2]]

    def lead(self, item):
        items, best = self.result.items, self.result.best
        if item is best and len(items) > 1:
            return f"고른 {len(items)}개 중 가장 싸요" if item is items[0] else "직접 읽은 값 중에 가장 싸요"
        if best and item.price is not None and item.price > best.price and item.currency.upper() == best.currency.upper() == "KRW":
            return f"가장 싼 것보다 {item.price - best.price:,}원 비싸요"
        return ""

    def detail_full(self):
        items, index = self.result.items, self.index
        item = items[index]
        self.photo(item, 72, 136, 560, 560)
        self.text(352, 727, f"{index + 1} / {len(items)}", 15, MID, anchor="center", din=True)
        if len(items) > 1:
            after, before = items[(index + 1) % len(items)], items[index - 1]
            self.text(632, 727, self.fit(f"{(index + 1) % len(items) + 1}번 {after.name}", self.font(15), 215)[0] + "  →", 15, LOW, anchor="e")
            self.text(72, 727, "←  " + self.fit(f"{(index - 1) % len(items) + 1}번 {before.name}", self.font(15), 215)[0], 15, LOW)
            self.zone(392, 707, 240, 40, lambda: self.step(1))
            self.zone(72, 707, 240, 40, lambda: self.step(-1))
        lead = self.lead(item)
        self.text(704, 139, f"{index + 1}번" + (f"  ·  {lead}" if lead else ""), 15, ACCENT, bold=True, width=1144)
        name = self.fit(item.name, self.font(38, True), 1144, 2)
        self.text(704, 183, item.name, 38, bold=True, width=1144, lines=2, gap=48 / 38)
        y = 183 + 48 * len(name) + 22
        right = self.price(item, 704, y, 60)
        if item.note:
            self.text(right + 18, y + 8, item.note, 16, LOW)
        if item.high:
            right = self.text(right + 18, y, "~", 40, MID, din=True)
            self.price(item, right + 18, y, 60, value=item.high)
        y += 58
        checked = f"{self.result.at:%H:%M}에 확인한 값" if item.source == "page" else "쇼핑몰이 읽기를 막아 직접 확인하지 못했어요"
        self.text(704, y, "  ·  ".join(part for part in (item.brand, item.mall, checked) if part), 16, MID, width=1144)
        top = y + 70

        y = top
        self.text(704, y, "제품 정보", 19, bold=True)
        self.rule(704, y + 25, 520, LINE2)
        y += 49
        rows = [row for row in self.result.all_rows if row != "파는 곳"]
        for i, row in enumerate(rows):
            if i:
                self.rule(704, y - 23, 520)
            value = item.cell(row)
            self.text(704, y, row, 15, LOW)
            self.text(824, y, value, 17, LOW if value == shop.UNKNOWN else HI, width=400)
            y += 47
        notes = self.points(item)
        if notes and y + 70 < 950:
            y += 18
            right = self.text(704, y, "루온이 정리한 점", 19, bold=True)
            self.text(right + 12, y + 2, "읽은 내용으로 정리했어요. 틀릴 수 있어요", 14, MID)
            self.rule(704, y + 25, 520, LINE2)
            y += 49
            for i, (label, note) in enumerate(notes):
                if y > 950:
                    break
                if i:
                    self.rule(704, y - 22, 520)
                self.text(704, y, label, 14, ACCENT if label == "좋은 점" else MID, bold=True)
                self.text(768, y, note, 17, width=456, lines=2, gap=25 / 17)
                y += 44 + 25 * (len(self.fit(note, self.font(17), 456, 2)) - 1)

        y = top
        self.text(1288, y, "파는 곳과 값", 19, bold=True)
        self.rule(1288, y + 25, 560, LINE2)
        self.box(1288, y + 42, 560, 62, PICK, ACCENT)
        self.zone(1288, y + 42, 560, 62, self.open_mall)
        self.text(1306, y + 73, item.mall, 18, bold=True, width=170)
        shipping = item.cell("배송비")
        self.text(1490, y + 73, "배송비 " + shipping, 15, MID, width=130)
        did = self.opened == item.url
        self.text(1830, y + 73, "브라우저에서 열었어요" if did else "Enter 열기", 14, ACCENT, anchor="e")
        digits, unit = shop.money(item)
        if digits and not did:
            unit_w = self.font(15, True).measure(unit.strip()) / self.scale
            self.text(1736, y + 75, unit.strip(), 15, ACCENT, bold=True, anchor="e", din=False)
            self.text(1733 - unit_w, y + 73, digits, 24, ACCENT, bold=True, anchor="e", din=True)
        self.text(1288, y + 129, "누르면 브라우저에서 그 쇼핑몰이 열려요. 결제는 직접 하셔야 해요.", 14, LOW)
        self.text(1288, y + 153, "다른 쇼핑몰의 값은 아직 가져오지 못해요.", 14, LOW)
        self.keys(72, 1018, [("Esc", "닫기", self.close), ("Backspace", "비교로 돌아가기", self.back),
                              ("← →", "앞뒤 물건", None), ("Enter", "쇼핑몰 열기", self.open_mall)])
        self.text(1848, 1018, self.stamp, 15, LOW, anchor="e", width=900)

    def table_small(self):
        items = self.result.items
        self.text(24, 36, "물건 찾기", 22, bold=True)
        self.text(422, 36, "닫기 Esc", 14, LOW, anchor="e")
        self.zone(350, 16, 80, 40, self.close)
        self.text(24, 70, f"{self.result.title} · 값이 싼 순서 · {len(items)}개", 14, MID, width=398)
        for slot, item in enumerate(items[self.offset:self.offset + PER_PAGE]):
            y, number, best = 96 + 117 * slot, self.offset + slot + 1, self.cheapest(item)
            if best:
                self.box(14, y, 418, 117, PICK)
            self.rule(14, y, 418)
            self.photo(item, 24, y + 12, 92, 92)
            self.badge(130, y + 14, number, 22)
            self.text(158, y + 25, item.name, 15, bold=True, width=264)
            right = self.price(item, 130, y + 57, 22, ACCENT if best else HI)
            if best:
                self.tag(right + 10, y + 57, size=11)
            elif item.note:
                self.text(right + 10, y + 58, item.note, 11, LOW)
            extra = next((item.cell(row) for row in self.result.rows if item.cell(row) != shop.UNKNOWN), item.review and "후기 " + item.review)
            self.text(130, y + 88, " · ".join(part for part in (item.mall, item.brand, extra) if part), 13, MID, width=292)
            self.zone(14, y, 418, 117, lambda index=number - 1: self.detail(index))
        self.rule(24, 566, 398)
        self.text(24, 590, "누르거나 “1번 자세히”라고 말하세요", 13, LOW)
        more = f"{self.offset + 1}–{min(len(items), self.offset + PER_PAGE)} / {len(items)}" if len(items) > PER_PAGE else "표로 보기 F11"
        self.text(422, 590, more, 13, LOW, anchor="e")

    def detail_small(self):
        item = self.result.items[self.index]
        self.text(24, 36, "←  목록", 14, MID)
        self.zone(14, 16, 90, 40, self.back)
        self.text(223, 36, f"{self.index + 1} / {len(self.result.items)}", 14, MID, anchor="center", din=True)
        self.text(422, 36, "닫기 Esc", 14, LOW, anchor="e")
        self.zone(350, 16, 80, 40, self.close)
        self.photo(item, 24, 62, 398, 214)
        lead = self.lead(item)
        self.text(24, 296, f"{self.index + 1}번" + (f" · {lead}" if lead else ""), 12, ACCENT, bold=True)
        lines = len(self.fit(item.name, self.font(17, True), 398, 2))
        self.text(24, 321, item.name, 17, bold=True, width=398, lines=2, gap=23 / 17)
        y = 321 + 23 * lines + 14
        right = self.price(item, 24, y, 30)
        if item.note:
            self.text(right + 10, y + 2, item.note, 11, LOW)
        y += 34
        for row in [row for row in self.result.all_rows if item.cell(row) != shop.UNKNOWN][:max(0, int((536 - y) // 26))]:
            self.rule(24, y - 13, 398)
            self.text(24, y, row, 12, LOW)
            self.text(110, y, item.cell(row), 13, width=312)
            y += 26
        did = self.opened == item.url
        self.box(24, 546, 398, 44, PICK, ACCENT)
        self.zone(24, 546, 398, 44, self.open_mall)
        self.text(40, 568, item.mall, 14, bold=True, width=170)
        self.text(406, 568, "브라우저에서 열었어요" if did else "쇼핑몰 열기  Enter", 13, ACCENT, anchor="e")
        self.text(223, 603, "결제는 직접 하셔야 해요", 11, LOW, anchor="center")
