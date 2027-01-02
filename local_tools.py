"""Small, bounded local tools. No generated code or shell commands are evaluated."""
import ast
import math
import operator
import re
from datetime import datetime

OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Mod: operator.mod, ast.Pow: operator.pow,
}
UNITS = {
    "mm": ("length", .001), "cm": ("length", .01), "m": ("length", 1), "km": ("length", 1000),
    "g": ("mass", 1), "kg": ("mass", 1000), "mg": ("mass", .001),
    "초": ("time", 1), "분": ("time", 60), "시간": ("time", 3600), "일": ("time", 86400),
    "ml": ("volume", 1), "l": ("volume", 1000),
}


def calculate(expr):
    expr = expr.strip().replace("×", "*").replace("÷", "/").replace("^", "**")
    if len(expr) > 120 or not re.fullmatch(r"[0-9.()+*/% \-]+", expr):
        raise ValueError("숫자와 사칙연산, 괄호, 거듭제곱만 쓸 수 있어요.")

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return (-1 if isinstance(node.op, ast.USub) else 1) * visit(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            a, b = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Pow) and abs(b) > 100:
                raise ValueError
            result = OPS[type(node.op)](a, b)
            if type(result) is float and math.isfinite(result):
                return result
        raise ValueError

    try:
        return f"{visit(ast.parse(expr, mode='eval').body):.12g}"
    except (SyntaxError, ArithmeticError, ValueError):
        raise ValueError("계산식이나 숫자 범위를 확인해 주세요.") from None


def convert(text):
    match = re.fullmatch(r"(-?\d{1,12}(?:\.\d+)?)\s*([a-z]+|시간|초|분|일)(?:를|을)?\s*(?:→|=|몇|to)?\s*([a-z]+|시간|초|분|일)\s*(?:(?:으)?로|야|이야|인가요)?(?:\s*변환해?\s*줘?)?", text.lower())
    if not match:
        return
    amount, src, dst = match.groups()
    if src in UNITS and dst in UNITS and UNITS[src][0] == UNITS[dst][0]:
        value = float(amount) * UNITS[src][1] / UNITS[dst][1]
        return f"{amount}{src} = {value:.10g}{dst}"


def duration(text):
    parts = re.findall(r"(\d{1,8})\s*(시간|분|초)", text)
    return sum(int(n)*UNITS[unit][1] for n, unit in parts)


def timer_label(seconds):
    return " ".join(f"{a}{b}" for a, b in (
        (seconds//3600, "시간"), (seconds//60 % 60, "분"), (seconds % 60, "초")
    ) if a)


def date_time():
    now = datetime.now()
    return f"{now:%Y년 %m월 %d일} {'월화수목금토일'[now.weekday()]}요일 {now:%H시 %M분}"


APPS = {"계산기", "메모장", "그림판", "작업 관리자", "탐색기", "설정", "크롬", "엣지"}
MEDIA = {"다음 곡": "next", "이전 곡": "previous", "재생": "play_pause", "일시 정지": "play_pause",
         "음소거": "mute", "볼륨 올려": "volume_up", "볼륨 내려": "volume_down"}


# 알려 달라는 말 앞이 비었거나 "~라고"처럼 전할 말일 때만 타이머다. 그 밖에는 묻는 것이므로 AI에 넘긴다.
REMIND = r"(?:(?:나한테|나를|나|다시|꼭|좀|한\s*번)\s*)*|.*(?:라고|다고|자고|하게|도록)(?:\s*(?:다시|꼭|좀))?"


def text_tool(text):
    """Return a tool and its typed arguments, or None for an open-ended question."""
    # Questions must not mutate notes, memory, tasks, or desktop state.
    question = "?" in text or "？" in text
    t = text.strip().rstrip("?!.,~？")
    flat = re.sub(r"\s+", "", t)
    if flat in ("시간", "지금몇시", "몇시야", "지금몇시야", "오늘날짜", "오늘며칠이야", "날짜", "오늘무슨요일이야"):
        return "clock", {}
    if flat in ("메모", "메모목록", "메모읽어줘", "메모보여줘", "메모읽기", "메모확인"):
        return "read_notes", {}
    if flat in ("기억", "기억목록", "뭐기억해", "나에대해뭘알아", "기억보여줘"):
        return "recall", {}
    if flat in ("타이머", "타이머목록", "남은시간", "타이머확인", "타이머보여줘"):
        return "list_timers", {}
    if re.fullmatch(r"(?:내)?(?:(?:목표|할일)?진행률|목표진행상황|어디까지했(?:지|어|더라)|이어서(?:하자|하기)|다음할일|다음엔?뭐하지)(?:을?알려줘|보여줘)?", flat):
        return "progress", {}
    if (m := re.fullmatch(r"(\d{1,9})번(?:목표)?(?:진행률|진행상황|어디까지했(?:지|어)|다음할일)(?:알려줘|보여줘)?", flat)):
        return "progress", {"id": int(m[1])}
    if re.fullmatch(
        r"(?:(?:내)?(?:PC|컴퓨터|노트북)상태(?:가?(?:어때|왜이래))?|"
        r"(?:노트북)?배터리(?:잔량|상태|얼마남았어|몇(?:퍼센트|프로|%)(?:야|지|남았어)?)|"
        r"디스크(?:상태|남은용량)|메모리사용량)(?:알려줘|보여줘|확인해줘)?",
        flat, re.I,
    ):
        return "pc_status", {}
    if flat in ("할일", "할일목록", "목표목록", "할일보여줘", "오늘할일", "내목표", "진행상황"):
        return "tasks", {}
    if flat in ("오늘브리핑", "브리핑", "오늘뭐하지", "뭐부터할까"):
        return "brief", {}
    if question or re.search(r"(기억해|기억나|기억하니|기억하세요|남겼어|인가요|맞아|할까|있어|어때|뭐야|알려줄래)$", flat):
        return None
    if flat in ("집중모드", "집중시작", "공부시작", "뽀모도로"):
        return "set_timer", {"seconds": 1500, "label": "집중"}
    if (m := re.fullmatch(r"(?:타이머)?(\d+)번?(?:타이머)?취소(?:해줘)?", flat)):
        return "cancel_timer", {"timer_id": int(m[1])}
    if (m := re.fullmatch(r"(?:할일|목표)?(\d+)번?(?:할일|목표)?완료(?:했어|처리해줘)?", flat)):
        return "complete", {"id": int(m[1])}
    if (m := re.match(r"^(메모(?:\s*추가)?|기억(?:해줘)?|목표(?:\s*추가)?|할\s*일(?:\s*추가)?|메모\s*검색|잊어줘)(?:\s*[:：]\s*|\s+)(.+)$", t)):
        key = m[1].replace(" ", "")
        body = m[2].strip()
        # "할 일 알려줘", "메모 지워줘", "할 일 뭐 남았지"는 적어 둘 내용이 아니라 부탁이나 물음이다. 적지 않고 AI에게 넘긴다.
        rest = re.sub(r"\s*(알려|보여|읽어|지워|삭제해|삭제|정리해|추가해|바꿔|말해|찾아)\s*(줘|주세요|줄래)$", "", body)
        if (rest != body and len(rest.split()) <= 1 and not key.endswith("검색")) or re.search(r"(뭐|몇|어떻게|남았|있나|있지)", body):
            return None
        if key.startswith("메모") and body.startswith("검색 "):
            return "read_notes", {"term": body[3:]}
        if key == "메모검색":
            return "read_notes", {"term": body}
        if key.startswith("메모"):
            return "add_note", {"text": body}
        if key.startswith("기억"):
            return "remember", {"fact": body}
        if key == "잊어줘":
            return "forget", {"keyword": body}
        return "goal" if key.startswith("목표") else "todo", {"text": body}
    if (m := re.fullmatch(r"(.+?)\s*(?:이라고|라고|이라고\s*좀)?\s*(기억|메모|잊어)(?:해)?\s*(?:줘|주세요|둬)", t)):
        if re.match(r"(방금|아까|이거|그거|저거|이것|그것|지금\s*(한|말한))", m[1].strip()) or re.search(r"(말한|얘기한|이야기한)\s*(거|것|내용)", m[1]):
            return None  # "방금 말한 거 메모해줘"는 무엇을 가리키는지 알아야 한다. 글자 그대로 적지 않는다.
        key, arg = {"기억": ("remember", "fact"), "메모": ("add_note", "text"), "잊어": ("forget", "keyword")}[m[2]]
        return key, {arg: m[1].strip()}
    interval = r"((?:\d{1,8}\s*(?:시간|분|초)\s*){1,3})"
    if (m := re.fullmatch(interval + r"(?:뒤|후)에?\s*(.{0,60}?)(?:알려|깨워)\s*(?:줘|주세요)", t)):
        label = m[2].strip()
        if flat.endswith(("깨워줘", "깨워주세요")) or re.fullmatch(REMIND, label):
            return "set_timer", {"seconds": duration(m[1]), "label": label or "타이머"}
    if (m := re.fullmatch(r"(.{0,28}?)" + interval + r"(?:짜리\s*)?(?:타이머|알림)(?:\s*(?:줘|설정|맞춰|시작|해|주세요)){0,3}", t)):
        if re.search(r"\d+\s*시(?!간)|오전|오후|내일|모레|아침|저녁|새벽|밤", m[1]):
            return None  # "7시 30분 알림"은 30분 타이머가 아니라 시각이다
        return "set_timer", {"seconds": duration(m[2]), "label": m[1].strip() or "타이머"}
    if (m := re.fullmatch(r"타이머\s+((?:\d+\s*(?:시간|분|초)\s*)+)", t)):
        return "set_timer", {"seconds": duration(m[1]), "label": "타이머"}
    for app in APPS:
        if flat in {app.replace(" ", "") + suffix for suffix in ("열어", "켜줘", "열어줘", "실행", "실행해줘")}:
            return "open_app", {"name": app}
    for cmd, action in MEDIA.items():
        if flat in (cmd.replace(" ", ""), cmd.replace(" ", "") + "줘"):
            return "media_control", {"action": action}
    if (m := re.fullmatch(r"(?:계산\s*[:：]?\s*)?([\d().+\-*/%^×÷ ]+?)(?:\s*(?:=|계산해\s*줘))?", t)):
        if not (t.startswith("계산") or t.endswith(("=", "줘"))):
            if not re.search(r"\d\s*[-+*/%^×÷]", t) or re.fullmatch(r"\d{1,4}-\d{1,2}(?:-\d{1,2})?", t):
                return None
        return "calculate", {"expression": m[1]}
    if convert(t):
        return "convert", {"text": t}
