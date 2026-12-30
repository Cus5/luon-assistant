"""시스템 스킬: 컴퓨터 상태, 클립보드, 화면 저장, 알람, 그리고 한마디로 여러 일을 하는 루틴."""

import json
import shutil
import string
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from assistant.skills import skill

IS_WINDOWS = sys.platform == "win32"
CLIP_LIMIT = 8000
CF_UNICODETEXT = 13


def _need_windows():
    if not IS_WINDOWS:
        raise OSError("이 스킬은 Windows에서만 동작합니다.")


# ---- 컴퓨터 상태 ------------------------------------------------------------


def cpu_percent(interval: float = 0.25) -> float:
    """잠깐 사이를 두고 두 번 재서, 그 사이에 프로세서가 일한 비율을 구한다."""
    import ctypes
    from ctypes import wintypes

    def sample():
        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        ticks = [(t.dwHighDateTime << 32) | t.dwLowDateTime for t in (idle, kernel, user)]
        return ticks[0], ticks[1] + ticks[2]  # kernel 시간에는 idle 시간이 들어 있다

    idle1, total1 = sample()
    time.sleep(interval)
    idle2, total2 = sample()
    total = total2 - total1
    return round(max(0.0, min(100.0, 100.0 * (1 - (idle2 - idle1) / total))), 1) if total > 0 else 0.0


def memory_status() -> tuple[float, float]:
    """(쓰는 중인 GB, 전체 GB)"""
    import ctypes
    from ctypes import wintypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD)] + [
            (name, ctypes.c_ulonglong)
            for name in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                         "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")
        ]

    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    gb = 1024 ** 3
    return round((status.ullTotalPhys - status.ullAvailPhys) / gb, 1), round(status.ullTotalPhys / gb, 1)


def battery_status():
    """(퍼센트, 충전 중인지). 배터리가 없는 컴퓨터면 None."""
    import ctypes
    from ctypes import wintypes

    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]

    status = SYSTEM_POWER_STATUS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return None
    if status.BatteryFlag & 128 or status.BatteryLifePercent > 100:
        return None
    return int(status.BatteryLifePercent), status.ACLineStatus == 1


def disk_status() -> list[tuple[str, float, float]]:
    """고정 디스크마다 (이름, 남은 GB, 전체 GB)."""
    import ctypes

    disks = []
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        if ctypes.windll.kernel32.GetDriveTypeW(root) != 3:
            continue
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        disks.append((f"{letter}:", round(usage.free / 1024 ** 3), round(usage.total / 1024 ** 3)))
    return disks


def measure() -> dict:
    """화면에 띄우거나 말로 전할 컴퓨터 상태."""
    used, total = memory_status()
    return {"cpu": cpu_percent(), "memory": (used, total), "battery": battery_status(), "disks": disk_status()}


def describe_status(status: dict) -> str:
    used, total = status["memory"]
    lines = [f"프로세서 사용률 {status['cpu']}퍼센트", f"메모리 {total}GB 중 {used}GB 사용"]
    if status["battery"]:
        percent, charging = status["battery"]
        lines.append(f"배터리 {percent}퍼센트, {'충전 중' if charging else '충전기 연결 안 됨'}")
    else:
        lines.append("배터리 없음(전원에 연결된 컴퓨터)")
    for name, free, whole in status["disks"]:
        note = " (거의 가득 참)" if whole and free / whole < 0.1 else ""
        lines.append(f"{name} 드라이브 {whole}GB 중 {free}GB 남음{note}")
    return "\n".join(lines)


@skill(
    "pc_status",
    "컴퓨터의 지금 상태를 본다: 프로세서 사용률, 메모리, 배터리, 디스크에 남은 공간. "
    "'컴퓨터 왜 이렇게 느려?', '배터리 얼마 남았어?', '용량 얼마나 남았어?'에 쓴다.",
)
def pc_status(ctx):
    _need_windows()
    return describe_status(measure())


# ---- 클립보드 ---------------------------------------------------------------


def _clipboard_api():
    import ctypes
    from ctypes import wintypes

    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")  # 이 모듈만 쓰는 사본에 자료형을 적는다
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.GetClipboardData.argtypes, user32.GetClipboardData.restype = [wintypes.UINT], ctypes.c_void_p
    user32.SetClipboardData.argtypes, user32.SetClipboardData.restype = [wintypes.UINT, ctypes.c_void_p], ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes, kernel32.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], ctypes.c_void_p
    kernel32.GlobalLock.argtypes, kernel32.GlobalLock.restype = [ctypes.c_void_p], ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    return user32, kernel32


def _open_clipboard(user32) -> None:
    for _ in range(10):  # 다른 프로그램이 잠깐 쥐고 있을 수 있다
        if user32.OpenClipboard(None):
            return
        time.sleep(0.05)
    raise OSError("다른 프로그램이 클립보드를 쓰고 있어 열지 못했습니다.")


def clipboard_text() -> str:
    """복사해 둔 글. 글이 아닌 것(그림, 파일)이 들어 있으면 빈 문자열."""
    import ctypes

    user32, kernel32 = _clipboard_api()
    _open_clipboard(user32)
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        try:
            return ctypes.wstring_at(pointer) if pointer else ""
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text: str) -> None:
    import ctypes

    user32, kernel32 = _clipboard_api()
    data = (text + "\0").encode("utf-16-le")
    handle = kernel32.GlobalAlloc(0x0002, len(data))
    if not handle:
        raise OSError("메모리가 모자라 복사하지 못했습니다.")
    pointer = kernel32.GlobalLock(handle)
    ctypes.memmove(pointer, data, len(data))
    kernel32.GlobalUnlock(handle)
    try:
        _open_clipboard(user32)
    except OSError:
        kernel32.GlobalFree(handle)
        raise
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)
            raise OSError("클립보드에 넣지 못했습니다.")
    finally:
        user32.CloseClipboard()


@skill(
    "read_clipboard",
    "사용자가 방금 복사해 둔 글(클립보드)을 읽는다. '방금 복사한 거 번역해 줘', '복사한 글 요약해 줘'처럼 "
    "사용자가 복사한 것을 가리켜 말할 때만 쓴다. 시키지 않았는데 들여다보지 않는다.",
)
def read_clipboard(ctx):
    _need_windows()
    text = clipboard_text()
    if not text.strip():
        return "클립보드에 글이 없습니다. 그림이나 파일이 복사돼 있거나 비어 있습니다."
    if len(text) > CLIP_LIMIT:
        return text[:CLIP_LIMIT] + f"\n(뒤쪽 {len(text) - CLIP_LIMIT}자는 생략했습니다.)"
    return text


@skill(
    "copy_to_clipboard",
    "글을 클립보드에 넣어, 사용자가 원하는 곳에 Ctrl+V로 붙여 넣을 수 있게 한다. "
    "번역문, 고쳐 쓴 글, 답장 초안처럼 사용자가 다른 곳에 가져다 쓸 글을 만들었을 때 쓴다.",
    {"text": {"type": "string", "description": "클립보드에 넣을 글"}},
    ["text"],
)
def copy_to_clipboard(ctx, text):
    _need_windows()
    set_clipboard_text(str(text))
    return f"{len(str(text))}자를 클립보드에 넣었습니다. Ctrl+V로 붙여 넣을 수 있습니다."


# ---- 화면 저장 --------------------------------------------------------------


def pictures_folder() -> Path:
    return Path.home() / "Pictures"


@skill(
    "save_screenshot",
    "지금 화면을 그림 파일로 저장한다. '화면 캡처해 줘', '이 화면 저장해 줘'에 쓴다. "
    "화면에 뭐가 있는지 보고 답할 때는 look_at_screen을 쓴다.",
    {"name": {"type": "string", "description": "파일 이름(확장자 없이). 비우면 날짜와 시간으로 짓는다"}},
)
def save_screenshot(ctx, name=""):
    from PIL import ImageGrab

    try:
        image = ImageGrab.grab()
    except OSError:
        return "화면을 캡처하지 못했습니다. 화면이 잠겨 있거나 화면 보호기가 켜져 있으면 저장할 수 없습니다."
    folder = pictures_folder() / "루온 화면"
    folder.mkdir(parents=True, exist_ok=True)
    safe = "".join(ch for ch in str(name) if ch not in '\\/:*?"<>|').strip() or datetime.now().strftime("%Y-%m-%d %H%M%S")
    path = folder / f"{safe}.png"
    count = 2
    while path.exists():
        path = folder / f"{safe} ({count}).png"
        count += 1
    image.save(path)
    return f"화면을 저장했습니다: {path}"


# ---- 알람 -------------------------------------------------------------------


def seconds_until(clock: str, now: datetime | None = None) -> tuple[float, datetime]:
    """'07:30' 같은 시각까지 남은 초와 그 시각. 오늘 그 시각이 지났으면 내일이다."""
    now = now or datetime.now()
    hour, _, minute = str(clock).strip().partition(":")
    target = now.replace(hour=int(hour), minute=int(minute or 0), second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds(), target


@skill(
    "set_alarm",
    "정해진 시각에 알려 준다. '7시 반에 깨워 줘', '오후 3시에 회의라고 알려 줘'처럼 시각을 말할 때 쓴다. "
    "'10분 뒤'처럼 길이를 말할 때는 set_timer를 쓴다. 그 시각이 오늘 이미 지났으면 내일로 맞춘다. "
    "루온을 끄면 알람도 사라진다고 사용자에게 알려 준다.",
    {
        "time": {"type": "string", "description": "24시간제 시각. 예: '07:30', '15:00'"},
        "label": {"type": "string", "description": "무슨 알람인지. 예: '기상', '회의'"},
    },
    ["time"],
)
def set_alarm(ctx, time, label="알람"):
    try:
        seconds, target = seconds_until(time)
    except ValueError:
        return "시각은 '07:30'처럼 24시간제로 넘겨야 합니다."
    ctx.timers.add(seconds, label)
    day = "오늘" if target.date() == datetime.now().date() else "내일"
    return f"{day} {target.hour}시 {target.minute}분에 '{label}' 알람을 맞췄습니다. 루온을 끄면 알람도 사라집니다."


# ---- 루틴 -------------------------------------------------------------------


def _routines_path(ctx) -> Path:
    return ctx.config.data_path / "routines.json"


def load_routines(ctx) -> dict[str, list[str]]:
    try:
        data = json.loads(_routines_path(ctx).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_routines(ctx, routines: dict) -> None:
    path = _routines_path(ctx)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(routines, ensure_ascii=False, indent=2), encoding="utf-8")


def _key(name: str) -> str:
    return "".join(str(name).split()).lower()


def find_routine(name: str, routines: dict):
    wanted = _key(name)
    return next((saved for saved in routines if _key(saved) == wanted), None)


@skill(
    "save_routine",
    "한마디로 여러 일을 한꺼번에 하는 루틴을 만들거나 고친다. 예: '공부 모드'라고 하면 유튜브 창을 닫고, "
    "소리를 20으로 줄이고, 25분 타이머를 맞춘다. 사용자가 '앞으로 ~라고 하면 ~해 줘'라고 할 때 쓴다. "
    "각 단계는 나중에 그대로 읽고 실행할 수 있게 한 문장씩 분명하게 적는다.",
    {
        "name": {"type": "string", "description": "루틴 이름. 예: '공부 모드', '퇴근'"},
        "steps": {"type": "array", "items": {"type": "string"}, "description": "차례로 할 일들. 한 문장에 한 가지"},
    },
    ["name", "steps"],
)
def save_routine(ctx, name, steps):
    steps = [str(step).strip() for step in ([steps] if isinstance(steps, str) else steps) if str(step).strip()]
    if not str(name).strip() or not steps:
        return "루틴 이름과 할 일을 하나 이상 넣어야 합니다."
    routines = load_routines(ctx)
    old = find_routine(name, routines)
    if old:
        del routines[old]
    routines[str(name).strip()] = steps[:12]
    _save_routines(ctx, routines)
    return f"'{name}' 루틴을 {'고쳤습니다' if old else '저장했습니다'}. 이제 '{name}'라고 말하면 {len(steps[:12])}가지 일을 차례로 합니다."


@skill(
    "run_routine",
    "저장해 둔 루틴을 실행한다. 사용자가 '공부 모드', '퇴근 모드 켜 줘'처럼 루틴 이름으로 보이는 말을 하면 먼저 이것을 불러 본다. "
    "돌려받은 단계들을 그 자리에서 차례로 실행하고, 다 한 뒤에 한 문장으로 알린다. "
    "그런 루틴이 없다고 나오면, 집 안 기기 모드일 수 있으니 run_home_scene을 써 보거나 사용자에게 묻는다.",
    {"name": {"type": "string", "description": "루틴 이름"}},
    ["name"],
)
def run_routine(ctx, name):
    routines = load_routines(ctx)
    found = find_routine(name, routines)
    if not found:
        names = ", ".join(routines) or "없음"
        return f"'{name}'라는 루틴은 없습니다. 저장된 루틴: {names}"
    steps = "\n".join(f"{i}. {step}" for i, step in enumerate(routines[found], start=1))
    return f"'{found}' 루틴입니다. 다음 일을 지금 차례로 실행하세요. 한 단계가 안 되면 건너뛰고 끝에 알려 주세요.\n{steps}"


@skill("list_routines", "저장해 둔 루틴들과 각 루틴이 하는 일을 본다.")
def list_routines(ctx):
    routines = load_routines(ctx)
    if not routines:
        return "저장된 루틴이 없습니다. '앞으로 공부 모드라고 하면 ~해 줘'처럼 말하면 만들 수 있습니다."
    return "\n".join(f"- {name}: " + " → ".join(steps) for name, steps in routines.items())


@skill(
    "delete_routine",
    "저장해 둔 루틴을 지운다.",
    {"name": {"type": "string", "description": "지울 루틴 이름"}},
    ["name"],
)
def delete_routine(ctx, name):
    routines = load_routines(ctx)
    found = find_routine(name, routines)
    if not found:
        return f"'{name}'라는 루틴은 없습니다."
    del routines[found]
    _save_routines(ctx, routines)
    return f"'{found}' 루틴을 지웠습니다."
