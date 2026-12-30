"""조작 스킬: 소리 크기와 화면 밝기를 맞추고, 창을 배치하고, 키보드와 마우스를 대신 움직인다.

키보드·마우스 조작(type_text, press_keys, click_screen, scroll_screen)은 설정의 pc_control로 끌 수 있다.
"""

import subprocess
import sys
import time

from assistant.skills import skill

IS_WINDOWS = sys.platform == "win32"
SCREEN_IMAGE_MAX = 1568  # look_at_screen이 AI에게 보내는 그림의 긴 변. 좌표를 이 그림 기준으로 받는다.


def _need_windows():
    if not IS_WINDOWS:
        raise OSError("이 스킬은 Windows에서만 동작합니다.")


def _user32():
    import ctypes

    return ctypes.windll.user32


def _tap(codes: list[int]) -> None:
    """키들을 차례로 누른 뒤 거꾸로 뗀다. [ctrl, s]면 Ctrl+S가 된다."""
    user32 = _user32()
    for code in codes:
        user32.keybd_event(code, 0, 0, 0)
    for code in reversed(codes):
        user32.keybd_event(code, 0, 2, 0)


# ---- 소리와 밝기 ------------------------------------------------------------


@skill(
    "set_volume",
    "컴퓨터의 소리 크기를 정확한 값으로 맞춘다. '소리 30으로 해 줘'처럼 숫자를 말할 때 쓴다. "
    "조금 키우거나 줄일 때는 media_control이 낫다.",
    {"percent": {"type": "integer", "description": "0~100"}},
    ["percent"],
)
def set_volume(ctx, percent):
    _need_windows()
    percent = max(0, min(100, int(percent)))
    # 볼륨 키 한 번이 2%다. 맨 아래까지 내린 뒤 원하는 만큼 올린다.
    for _ in range(50):
        _tap([0xAE])
    for _ in range(percent // 2):
        _tap([0xAF])
    return f"소리를 {percent // 2 * 2}%로 맞췄습니다."


@skill(
    "set_brightness",
    "화면 밝기를 맞춘다. 노트북 화면에서 동작하고, 따로 연결한 모니터는 대부분 지원하지 않는다.",
    {"percent": {"type": "integer", "description": "0~100"}},
    ["percent"],
)
def set_brightness(ctx, percent):
    _need_windows()
    percent = max(0, min(100, int(percent)))
    script = (
        "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop; "
        f"$m | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={percent}}} | Out-Null"
    )
    done = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, timeout=20)
    if done.returncode:
        return "이 화면은 밝기 조절을 지원하지 않습니다. 모니터의 버튼으로 조절해야 합니다."
    return f"화면 밝기를 {percent}%로 맞췄습니다."


# ---- 창 --------------------------------------------------------------------


def open_windows() -> list[tuple[int, str]]:
    """화면에 떠 있는 창들의 (번호, 제목)."""
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd):
            title = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, title, 256)
            if title.value not in ("Program Manager", "Windows 입력 환경", "Windows Input Experience"):
                found.append((hwnd, title.value))
        return True

    user32.EnumWindows(each, 0)
    return found


def pick_window(title: str, windows: list[tuple[int, str]]):
    """제목에 그 말이 들어간 창을 고른다. 제목이 짧은(더 정확히 맞는) 창이 먼저다."""
    wanted = title.replace(" ", "").lower()
    matches = [w for w in windows if wanted in w[1].replace(" ", "").lower()]
    return min(matches, key=lambda w: len(w[1])) if matches else None


@skill("list_windows", "지금 화면에 떠 있는 창들의 제목을 본다. 어떤 창을 다룰지 고를 때 쓴다.")
def list_windows(ctx):
    _need_windows()
    titles = [title for _, title in open_windows()]
    return "\n".join(f"- {t}" for t in titles) if titles else "떠 있는 창이 없습니다."


WINDOW_ACTIONS = ["focus", "maximize", "minimize", "restore", "left", "right", "close", "show_desktop"]


@skill(
    "control_window",
    "창을 앞으로 가져오거나, 크게·작게 하거나, 화면 왼쪽·오른쪽 절반에 붙이거나, 닫는다. "
    "title을 비우면 지금 맨 앞에 있는 창을 다룬다. show_desktop은 모든 창을 내리고 바탕화면을 보여 준다.",
    {
        "action": {"type": "string", "enum": WINDOW_ACTIONS, "description": "focus: 앞으로, left/right: 화면 절반에 붙이기"},
        "title": {"type": "string", "description": "창 제목의 일부. 예: '크롬', '메모장'"},
    },
    ["action"],
)
def control_window(ctx, action, title=""):
    _need_windows()
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    if action == "show_desktop":
        _tap([0x5B, 0x44])  # Win+D
        return "바탕화면을 보여 줍니다."
    if title:
        match = pick_window(title, open_windows())
        if match is None:
            return f"'{title}' 창을 찾지 못했습니다. list_windows로 제목을 확인하세요."
        hwnd, name = match
    else:
        hwnd = user32.GetForegroundWindow()
        name = "지금 창"
    if action == "close":
        user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE: 저장할 것이 있으면 그 프로그램이 묻는다
        return f"{name} 창에 닫으라고 했습니다."
    if action == "minimize":
        user32.ShowWindow(hwnd, 6)
        return f"{name} 창을 내렸습니다."
    # 나머지는 창을 앞으로 가져온다. Windows는 다른 프로그램이 창을 앞으로 빼는 것을 막으므로 Alt를 한 번 눌러 푼다.
    _tap([0x12])
    user32.ShowWindow(hwnd, 3 if action == "maximize" else 9)
    user32.SetForegroundWindow(hwnd)
    if action in ("left", "right"):
        area = wintypes.RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0)  # 작업 표시줄을 뺀 화면
        half = (area.right - area.left) // 2
        left = area.left if action == "left" else area.left + half
        user32.MoveWindow(hwnd, left, area.top, half, area.bottom - area.top, True)
    return f"{name} 창을 처리했습니다."


# ---- 키보드와 마우스 --------------------------------------------------------

KEY_CODES = {
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "windows": 0x5B,
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "printscreen": 0x2C,
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
}


def parse_keys(combo: str) -> list[int]:
    """'ctrl+shift+s' 같은 말을 키 번호 목록으로 바꾼다."""
    codes = []
    for name in combo.lower().replace(" ", "").split("+"):
        if name in KEY_CODES:
            codes.append(KEY_CODES[name])
        elif len(name) == 1 and name.isascii() and name.isalnum():
            codes.append(ord(name.upper()))
        else:
            raise ValueError(f"'{name}'은(는) 모르는 키입니다.")
    return codes


def screen_ready() -> bool:
    """조작을 받을 창이 있는지. 화면이 잠겼거나 화면 보호기가 켜져 있으면 맨 앞 창이 없다."""
    return bool(_user32().GetForegroundWindow())


def _allowed(ctx):
    if not getattr(ctx.config, "pc_control", True):
        return "키보드·마우스 조작이 꺼져 있습니다. 설정(config.local.json)의 pc_control을 true로 바꾸면 켜집니다."
    _need_windows()
    if not screen_ready():
        return "화면이 잠겨 있거나 화면 보호기가 켜져 있어 조작할 수 없습니다. 화면을 켠 뒤에 다시 시도해야 합니다."
    return None


@skill(
    "press_keys",
    "키보드의 키나 단축키를 누른다. 지금 맨 앞에 있는 창이 받는다. 예: 'ctrl+s'(저장), 'alt+tab'(창 바꾸기), 'enter'. "
    "여러 번 차례로 누르려면 목록에 순서대로 넣는다.",
    {"keys": {"type": "array", "items": {"type": "string"}, "description": "누를 키들. 예: ['ctrl+a', 'ctrl+c']"}},
    ["keys"],
)
def press_keys(ctx, keys):
    if (refusal := _allowed(ctx)):
        return refusal
    combos = [parse_keys(combo) for combo in ([keys] if isinstance(keys, str) else keys)]
    for codes in combos:
        _tap(codes)
        time.sleep(0.08)
    return "눌렀습니다."


def send_text(text: str) -> None:
    """글자를 키보드로 친 것처럼 보낸다. 한글도 그대로 들어간다."""
    import ctypes
    from ctypes import wintypes

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_void_p)]

    class MOUSEINPUT(ctypes.Structure):  # INPUT의 크기를 맞추는 데만 쓴다
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_void_p)]

    class UNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("union", UNION)]

    user32 = _user32()
    for char in text:
        if char == "\n":
            _tap([0x0D])
            continue
        units = char.encode("utf-16-le")
        for index in range(0, len(units), 2):
            unit = int.from_bytes(units[index:index + 2], "little")
            for flags in (0x0004, 0x0004 | 0x0002):  # 유니코드 글자를 누르고 뗀다
                event = INPUT(1, UNION(ki=KEYBDINPUT(0, unit, flags, 0, None)))
                user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT))
        time.sleep(0.005)


@skill(
    "type_text",
    "지금 맨 앞에 있는 창의 글 쓰는 자리에 글자를 친다. 메모장에 받아 적거나, 검색창·입력 칸을 채울 때 쓴다. "
    "글을 치기 전에 그 프로그램이 열려 있고 입력 칸이 선택돼 있어야 한다.",
    {"text": {"type": "string", "description": "칠 글. 줄바꿈은 Enter로 들어간다"}},
    ["text"],
)
def type_text(ctx, text):
    if (refusal := _allowed(ctx)):
        return refusal
    send_text(text)
    return f"{len(text)}자를 쳤습니다."


def image_to_screen(x: float, y: float, image_size: tuple[int, int], screen_size: tuple[int, int]) -> tuple[int, int]:
    """look_at_screen 그림의 좌표를 실제 화면 좌표로 바꾼다."""
    px = round(x / image_size[0] * screen_size[0])
    py = round(y / image_size[1] * screen_size[1])
    return max(0, min(screen_size[0] - 1, px)), max(0, min(screen_size[1] - 1, py))


def screen_image_size(real: tuple[int, int]) -> tuple[int, int]:
    """look_at_screen이 보내는 그림의 크기. 긴 변이 SCREEN_IMAGE_MAX를 넘으면 그만큼 줄어든다."""
    scale = min(1.0, SCREEN_IMAGE_MAX / max(real))
    return max(1, round(real[0] * scale)), max(1, round(real[1] * scale))


@skill(
    "click_screen",
    "화면의 한 곳을 마우스로 누른다. 먼저 look_at_screen으로 화면을 보고, 그 그림에서 누를 곳의 좌표(왼쪽 위가 0,0)를 넘긴다. "
    "누른 뒤에는 다시 look_at_screen으로 뜻대로 됐는지 확인한다.",
    {
        "x": {"type": "number", "description": "그림에서의 가로 위치(픽셀)"},
        "y": {"type": "number", "description": "그림에서의 세로 위치(픽셀)"},
        "button": {"type": "string", "enum": ["left", "right", "double"], "description": "left(기본), right(오른쪽 버튼), double(두 번 누르기)"},
    },
    ["x", "y"],
)
def click_screen(ctx, x, y, button="left"):
    if (refusal := _allowed(ctx)):
        return refusal
    from PIL import ImageGrab

    user32 = _user32()
    screen = (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
    px, py = image_to_screen(float(x), float(y), screen_image_size(ImageGrab.grab().size), screen)
    user32.SetCursorPos(px, py)
    time.sleep(0.05)
    down, up = (0x0008, 0x0010) if button == "right" else (0x0002, 0x0004)
    for _ in range(2 if button == "double" else 1):
        user32.mouse_event(down, 0, 0, 0, 0)
        user32.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.05)
    return "눌렀습니다. look_at_screen으로 결과를 확인하세요."


@skill(
    "scroll_screen",
    "마우스가 있는 곳의 화면을 위아래로 굴린다.",
    {
        "direction": {"type": "string", "enum": ["down", "up"], "description": "굴릴 방향"},
        "steps": {"type": "integer", "description": "몇 칸 굴릴지. 기본 5"},
    },
    ["direction"],
)
def scroll_screen(ctx, direction, steps=5):
    if (refusal := _allowed(ctx)):
        return refusal
    amount = 120 * max(1, min(50, int(steps))) * (-1 if direction == "down" else 1)
    _user32().mouse_event(0x0800, 0, 0, amount, 0)
    return "굴렸습니다."
