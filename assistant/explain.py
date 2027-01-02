"""설명 화면에 올릴 내용: AI가 정리한 설명을 다듬어 담고, 창(그리는 쪽)에 넘긴다.

물건 찾기와 같은 방식이다. 스킬이 `BOARD`에 올려 두면 창이 틈틈이 가져가 그린다.
내용은 AI가 쓴 글이므로 화면에는 글자로만 그린다.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from datetime import datetime

MAX_POINTS = {"explain": 5, "howto": 7}
MAX_NUMBERS, MAX_COLUMNS, MAX_ROWS, MAX_NOTES, MAX_KEYS = 3, 3, 5, 4, 4
GOOD_LABELS = ("사실", "해결", "팁", "방법")   # 이 이름표는 강조색으로 보인다
COUNT_WORDS = ("", "한", "두", "세", "네", "다섯", "여섯", "일곱")


@dataclass
class Point:
    title: str
    text: str = ""
    strong: str = ""                 # text 안에서 밝게 보일 한 구절
    keys: list[str] = field(default_factory=list)   # 하는 법에서 누를 키


@dataclass
class Number:
    value: str
    unit: str = ""
    text: str = ""


@dataclass
class Note:
    label: str
    text: str


@dataclass
class Explanation:
    kind: str                        # "explain"(무엇인지·왜) 또는 "howto"(하는 법)
    headline: str
    summary: str
    points: list[Point]
    topic: str = ""
    question: str = ""
    points_title: str = ""
    numbers: list[Number] = field(default_factory=list)
    table_title: str = ""
    columns: list[str] = field(default_factory=list)
    rows: list[tuple[str, list[str]]] = field(default_factory=list)
    notes_title: str = ""
    notes: list[Note] = field(default_factory=list)
    at: datetime = field(default_factory=datetime.now)

    @property
    def steps(self) -> bool:
        return self.kind == "howto"


def clean(value, limit: int) -> str:
    """AI가 쓴 글에서 소리 없는 꾸밈 기호와 줄바꿈을 걷어 한 줄로 만든다."""
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return ""
    text = re.sub(r"\*\*|__|`|^\s*#+\s*|^\s*[-•·]\s+", "", str(value))   # 별표 하나는 이름의 일부일 수 있다(궁수자리 A*)
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _dicts(value, limit: int) -> list[dict]:
    return [item for item in value if isinstance(item, dict)][:limit] if isinstance(value, list) else []


def build(kind="explain", headline="", summary="", points=None, topic="", question="", points_title="",
          numbers=None, table=None, notes_title="", notes=None) -> Explanation | None:
    """AI가 넘긴 값으로 설명을 만든다. 한 줄 답이나 핵심이 없으면 None."""
    kind = "howto" if kind == "howto" else "explain"
    made_points = []
    for raw in _dicts(points, MAX_POINTS[kind]):
        title, text = clean(raw.get("title"), 40), clean(raw.get("text"), 160)
        if not title:
            title, text = text, ""
        if not title:
            continue
        strong = clean(raw.get("strong"), 60)
        keys = [clean(key, 12) for key in raw.get("keys", []) if clean(key, 12)][:MAX_KEYS] if isinstance(raw.get("keys"), list) else []
        made_points.append(Point(title, text, strong if strong and strong in text else "", keys))
    headline = clean(headline, 60)
    if not headline or not made_points:
        return None
    made_numbers = []
    for raw in _dicts(numbers, MAX_NUMBERS):
        value = clean(raw.get("value"), 12)
        if value:
            made_numbers.append(Number(value, clean(raw.get("unit"), 8), clean(raw.get("text"), 70)))
    columns, rows, table_title = [], [], ""
    if isinstance(table, dict) and isinstance(table.get("columns"), list):
        columns = [clean(name, 18) for name in table["columns"]][:MAX_COLUMNS]
        columns = [name for name in columns if name]
        for raw in _dicts(table.get("rows"), MAX_ROWS):
            cells = raw.get("cells") if isinstance(raw.get("cells"), list) else []
            cells = [clean(cell, 40) for cell in cells][: len(columns)]
            label = clean(raw.get("label"), 12)
            if label and any(cells):
                rows.append((label, cells + [""] * (len(columns) - len(cells))))
        if columns and rows:
            table_title = clean(table.get("title"), 24)
        else:
            columns, rows = [], []
    made_notes = []
    for raw in _dicts(notes, MAX_NOTES):
        label, text = clean(raw.get("label"), 40 if kind == "howto" else 8), clean(raw.get("text"), 170)
        if text:
            made_notes.append(Note(label, text))
    return Explanation(kind, headline, clean(summary, 200), made_points, clean(topic, 16), clean(question, 60),
                       clean(points_title, 24), made_numbers, table_title, columns, rows, clean(notes_title, 24), made_notes)


def points_title(item: Explanation) -> str:
    if item.points_title:
        return item.points_title
    if item.steps:
        return "순서대로"
    count = len(item.points)
    return f"핵심 {COUNT_WORDS[count]} 가지" if 1 < count < len(COUNT_WORDS) else "핵심"


def notes_title(item: Explanation) -> str:
    return item.notes_title or ("막힐 때" if item.steps else "알아 둘 점")


def step_line(item: Explanation, index: int) -> str:
    """하는 법의 한 단계를 소리 내어 읽을 말."""
    point = item.points[index]
    keys = f" {', '.join(point.keys)} 키를 함께 누릅니다." if point.keys else ""
    return f"{index + 1}번. {point.title}.{keys} {point.text}".strip()


def markdown(item: Explanation) -> str:
    """보고서로 남길 때의 본문."""
    out = [f"> {item.summary}", ""] if item.summary else []
    out += [f"## {points_title(item)}", ""]
    for number, point in enumerate(item.points, 1):
        keys = f" ({' + '.join(point.keys)})" if point.keys else ""
        out.append(f"{number}. **{point.title}**{keys}" + (f" — {point.text}" if point.text else ""))
    if item.numbers:
        out += ["", "## 숫자로 보면", ""]
        out += [f"- **{n.value}{' ' + n.unit if n.unit else ''}** — {n.text}" for n in item.numbers]
    if item.rows:
        out += ["", f"## {item.table_title or '비교'}", "", "| | " + " | ".join(item.columns) + " |",
                "|---|" + "---|" * len(item.columns)]
        out += [f"| {label} | " + " | ".join(cell.replace("|", "/") for cell in cells) + " |" for label, cells in item.rows]
    if item.notes:
        out += ["", f"## {notes_title(item)}", ""]
        out += [f"- **{note.label}** {note.text}" if note.label else f"- {note.text}" for note in item.notes]
    out += ["", f"_{item.at:%Y-%m-%d %H:%M}에 루온이 정리한 설명입니다. 중요한 내용은 한 번 더 확인하세요._"]
    return "\n".join(out)


NEXT = re.compile(r"(다음|그다음|다음단계|다음으로|다음거|넘어가)(줘|요|가줘|가|알려줘|말해줘|은|은요|은뭐야)?")
BACK = re.compile(r"이전(단계|거|것)?(으로|로)?(돌아가|가)?(줘|요)?|(앞|전)(단계|거|것)(으로|로)?(돌아가|가)?(줘|요)?|"
                  r"뒤로(가|가줘|가기)?|이전(단계|거|것)?(다시)?(알려|말해|읽어)줘")
AGAIN = re.compile(r"(다시|한번더|다시한번|뭐라고)(말해|읽어|알려)?(줘|요|봐)?")
NUMBER = re.compile(r"(\d)(번|단계)(째)?(다시|부터)?(말해|읽어|알려|보여)?(줘|요|봐)?")


class Board:
    """스킬이 만든 설명을 창에 넘기는 곳. 창은 틈틈이 take()로 가져간다."""

    def __init__(self):
        self._lock = threading.Lock()
        self._orders: list = []
        self.attached = False   # 그려 줄 창이 있다
        self.open = False       # 설명 화면이 떠 있다
        self.result: Explanation | None = None
        self.current = 0        # 하는 법에서 지금 보는 단계

    def post(self, kind: str, value=None) -> None:
        with self._lock:
            if kind == "show":
                self.result, self.current = value, 0
            self._orders.append((kind, value))

    def take(self):
        with self._lock:
            return self._orders.pop(0) if self._orders else None

    def heard(self, text: str) -> str | None:
        """하는 법이 떠 있는 동안 "다음", "2번 다시" 같은 말을 AI를 거치지 않고 처리한다. 읽어 줄 말을 돌려준다."""
        item = self.result
        if not (self.open and item and item.steps):
            return None
        said = re.sub(r"[\s.!?~,]+", "", text)
        last = len(item.points) - 1
        if NEXT.fullmatch(said):
            if self.current >= last:
                return "마지막 단계까지 왔어요."
            target = self.current + 1
        elif BACK.fullmatch(said):
            if self.current <= 0:
                return "지금이 첫 단계예요."
            target = self.current - 1
        elif AGAIN.fullmatch(said):
            target = self.current
        else:
            m = NUMBER.fullmatch(said)
            if not m:
                return None
            target = int(m.group(1)) - 1
            if not 0 <= target <= last:
                return f"{target + 1}번은 없어요. 1번부터 {last + 1}번까지 있어요."
        self.current = target
        self.post("step", target)
        return step_line(item, target)


BOARD = Board()


def report(item: Explanation | None, shown: bool) -> str:
    """스킬이 AI에게 돌려주는 말."""
    if item is None:
        return "headline(한 줄 답)과 points(핵심이나 순서)를 채워 다시 부르세요."
    if not shown:
        return "이 자리에서는 설명 화면을 띄울 수 없습니다. 같은 내용을 서너 문장으로 간추려 말로 설명하세요."
    follow = "사용자가 \"다음\"이라고 하면 프로그램이 다음 단계를 읽어 줍니다." if item.steps else \
        "사용자가 몇 번을 자세히 알려 달라고 하면 그 부분으로 이 스킬을 다시 부릅니다."
    return ("설명을 화면에 띄웠습니다. 화면에 있는 내용을 읽어 주지 말고, summary에 적은 한두 문장만 말하세요. " + follow)
