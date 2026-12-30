"""기억, 메모, 타이머 스킬."""

from datetime import datetime

from assistant.skills import skill


@skill(
    "remember",
    "사용자에 대한 사실이나 취향을 장기 기억에 저장한다. 프로그램을 껐다 켜도 남는다. "
    "앞으로도 쓸모 있을 내용을 한 문장으로 적는다.",
    {"fact": {"type": "string", "description": "기억할 내용. 예: '사용자는 아침에 재즈를 즐겨 듣는다'"}},
    ["fact"],
)
def remember(ctx, fact):
    if ctx.memory.remember(fact):
        return "기억했습니다."
    return "이미 알고 있는 내용입니다."


@skill(
    "forget",
    "장기 기억에서 특정 낱말이 들어간 내용을 지운다. 사용자가 잊어 달라고 할 때 쓴다.",
    {"keyword": {"type": "string", "description": "지울 기억에 들어 있는 낱말"}},
    ["keyword"],
)
def forget(ctx, keyword):
    removed = ctx.memory.forget(keyword)
    if not removed:
        return "그 낱말이 들어간 기억이 없습니다."
    return "지운 기억: " + " / ".join(removed)


@skill(
    "add_note",
    "사용자의 메모장 파일에 메모 한 줄을 적는다. 할 일, 장볼 것, 떠오른 생각 등을 받아 적을 때 쓴다.",
    {"text": {"type": "string", "description": "적을 내용"}},
    ["text"],
)
def add_note(ctx, text):
    path = ctx.config.data_path / "notes.md"
    with path.open("a", encoding="utf-8") as f:
        f.write(f"- [{datetime.now():%Y-%m-%d %H:%M}] {text.strip()}\n")
    return "메모했습니다."


@skill(
    "read_notes",
    "사용자의 메모장 파일에서 최근 메모를 읽어 온다.",
    {"count": {"type": "integer", "description": "가져올 메모 개수. 기본 10."}},
)
def read_notes(ctx, count=10):
    path = ctx.config.data_path / "notes.md"
    if not path.exists():
        return "적어 둔 메모가 없습니다."
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        return "적어 둔 메모가 없습니다."
    return "\n".join(lines[-max(1, int(count)):])


@skill(
    "set_timer",
    "타이머를 맞춘다. 시간이 되면 비서가 소리 내어 알려 준다. 프로그램을 끄면 타이머도 사라진다.",
    {
        "seconds": {"type": "number", "description": "지금부터 몇 초 뒤인지. 10분이면 600."},
        "label": {"type": "string", "description": "무엇을 위한 타이머인지. 예: '라면'"},
    },
    ["seconds"],
)
def set_timer(ctx, seconds, label="타이머"):
    seconds = float(seconds)
    if seconds <= 0:
        raise ValueError("시간은 0보다 커야 합니다.")
    timer_id = ctx.timers.add(seconds, label)
    return f"{timer_id}번 타이머를 {int(seconds)}초 뒤로 맞췄습니다."


@skill("list_timers", "지금 돌고 있는 타이머와 남은 시간을 알려 준다.")
def list_timers(ctx):
    timers = ctx.timers.list()
    if not timers:
        return "돌고 있는 타이머가 없습니다."
    return "\n".join(f"{i}번 '{label}': {int(left)}초 남음" for i, label, left in timers)


@skill(
    "cancel_timer",
    "타이머를 취소한다. 번호는 list_timers로 확인한다.",
    {"timer_id": {"type": "integer", "description": "취소할 타이머 번호"}},
    ["timer_id"],
)
def cancel_timer(ctx, timer_id):
    if ctx.timers.cancel(int(timer_id)):
        return "취소했습니다."
    return "그 번호의 타이머가 없습니다."
