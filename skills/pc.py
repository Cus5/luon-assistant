"""컴퓨터를 다루는 스킬: 프로그램 실행, 웹사이트 열기, 소리 조절, 화면 보기, 잠금, 종료."""

import base64
import io
import os
import subprocess
import sys
import urllib.parse
import webbrowser
from pathlib import Path

from assistant import works
from assistant.skills import skill

IS_WINDOWS = sys.platform == "win32"

# 자주 쓰는 프로그램의 한국어 이름과 실제 실행 이름.
APP_ALIASES = {
    "메모장": "notepad",
    "계산기": "calc",
    "그림판": "mspaint",
    "탐색기": "explorer",
    "파일 탐색기": "explorer",
    "크롬": "chrome",
    "엣지": "msedge",
    "설정": "ms-settings:",
    "작업 관리자": "taskmgr",
    "명령 프롬프트": "cmd",
    "캡처 도구": "snippingtool",
    "엑셀": "excel",
    "워드": "winword",
    "파워포인트": "powerpnt",
}


def _need_windows():
    if not IS_WINDOWS:
        raise OSError("이 스킬은 Windows에서만 동작합니다.")


def start_menu_folders() -> list[Path]:
    folders = []
    for variable in ("APPDATA", "PROGRAMDATA"):
        base = os.environ.get(variable)
        if base:
            folders.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return folders


def find_shortcut(name: str, folders: list[Path]) -> Path | None:
    """시작 메뉴에서 이름이 가장 잘 맞는 바로가기를 찾는다. 설치된 프로그램은 대부분 여기 있다."""
    wanted = name.lower().replace(" ", "")
    if not wanted:
        return None
    best: tuple[int, int, Path] | None = None
    for folder in folders:
        if not folder.exists():
            continue
        for path in folder.rglob("*.lnk"):
            stem = path.stem.lower().replace(" ", "")
            if "uninstall" in stem or "제거" in stem:
                continue
            if stem == wanted:
                rank = 0
            elif stem.startswith(wanted):
                rank = 1
            elif wanted in stem:
                rank = 2
            else:
                continue
            candidate = (rank, len(stem), path)
            if best is None or candidate[:2] < best[:2]:
                best = candidate
    return best[2] if best else None


@skill(
    "open_app",
    "컴퓨터에 설치된 프로그램을 실행한다. 사용자가 부른 이름 그대로(예: '카카오톡', '메모장') "
    "또는 영문 프로그램 이름(예: 'chrome')을 넘긴다.",
    {"name": {"type": "string", "description": "실행할 프로그램 이름"}},
    ["name"],
)
def open_app(ctx, name):
    _need_windows()
    name = name.strip()
    target = APP_ALIASES.get(name)
    if target is None:
        shortcut = find_shortcut(name, start_menu_folders())
        target = str(shortcut) if shortcut else name
        scripts = works.RUNNABLE - {".exe", ".com"}
        if not shortcut and (Path(name).suffix.lower() in scripts or any(mark in name for mark in "/\\")):
            # 프로그램 이름이 아니라 파일 경로다. AI가 쓴 코드일 수 있으니 먼저 묻는다.
            if not ctx.confirm(f"'{Path(name).name}' 파일을 실행할까요?"):
                return "실행하지 않았습니다."
    try:
        os.startfile(target)
    except OSError:
        raise OSError(f"'{name}' 프로그램을 찾지 못했습니다. 다른 이름으로 시도해 보세요.") from None
    return f"'{name}'을(를) 실행했습니다."


def normalize_url(url: str) -> str:
    url = url.strip()
    if not url.lower().startswith(("http://", "https://")):
        if "://" in url:
            raise ValueError("http 또는 https 주소만 열 수 있습니다.")
        url = "https://" + url
    return url


@skill(
    "open_website",
    "사용자의 기본 브라우저에서 웹사이트를 연다.",
    {"url": {"type": "string", "description": "열 주소. 예: 'naver.com'"}},
    ["url"],
)
def open_website(ctx, url):
    webbrowser.open(normalize_url(url))
    return "브라우저에서 열었습니다."


SEARCH_URLS = {
    "youtube": "https://www.youtube.com/results?search_query=",
    "google": "https://www.google.com/search?q=",
    "naver": "https://search.naver.com/search.naver?query=",
}


@skill(
    "search_in_browser",
    "브라우저를 열어 검색 결과 화면을 사용자에게 보여 준다. 사용자가 영상이나 음악을 틀어 달라고 하거나 "
    "검색 결과를 직접 보고 싶어 할 때 쓴다. 당신이 정보를 알아내야 할 때는 이것 대신 web_search를 쓴다.",
    {
        "query": {"type": "string", "description": "검색어"},
        "site": {"type": "string", "enum": ["youtube", "google", "naver"], "description": "검색할 곳"},
    },
    ["query", "site"],
)
def search_in_browser(ctx, query, site):
    webbrowser.open(SEARCH_URLS[site] + urllib.parse.quote(query))
    return f"{site} 검색 결과를 브라우저에 띄웠습니다. 영상은 사용자가 직접 골라 눌러야 합니다."


# 키보드의 볼륨·미디어 키를 누른 것처럼 신호를 보낸다.
KEYS = {
    "volume_up": 0xAF,
    "volume_down": 0xAE,
    "mute": 0xAD,
    "play_pause": 0xB3,
    "next": 0xB0,
    "previous": 0xB1,
}


def _press(key_code: int, times: int = 1) -> None:
    import ctypes

    for _ in range(times):
        ctypes.windll.user32.keybd_event(key_code, 0, 0, 0)
        ctypes.windll.user32.keybd_event(key_code, 0, 2, 0)


@skill(
    "media_control",
    "컴퓨터의 소리 크기를 조절하거나, 재생 중인 음악·영상을 멈추고 넘긴다.",
    {
        "action": {
            "type": "string",
            "enum": list(KEYS),
            "description": "volume_up/volume_down은 소리 크기, mute는 음소거 켜고 끄기, "
            "play_pause는 재생/일시정지, next/previous는 다음/이전 곡",
        },
        "steps": {
            "type": "integer",
            "description": "소리 크기를 몇 칸 바꿀지. 한 칸이 2%. 기본 5칸(10%).",
        },
    },
    ["action"],
)
def media_control(ctx, action, steps=5):
    _need_windows()
    times = max(1, min(50, int(steps))) if action in ("volume_up", "volume_down") else 1
    _press(KEYS[action], times)
    return "완료했습니다."


@skill(
    "look_at_screen",
    "지금 사용자의 화면을 캡처해서 직접 본다. 사용자가 화면에 있는 것에 대해 묻거나 "
    "('이거 뭐야?', '화면 좀 봐줘') 화면 내용을 알아야 도울 수 있을 때 쓴다.",
)
def look_at_screen(ctx):
    _need_windows()
    from PIL import ImageGrab

    try:
        image = ImageGrab.grab()
    except OSError:
        return "화면을 캡처하지 못했습니다. 화면이 잠겨 있거나 화면 보호기가 켜져 있으면 볼 수 없습니다."
    scale = min(1.0, SCREEN_IMAGE_MAX / max(image.size))
    width, height = round(image.width * scale), round(image.height * scale)
    note = f"지금 화면입니다. 이 그림은 가로 {width}, 세로 {height} 픽셀이고 왼쪽 위가 (0, 0)입니다. click_screen에는 이 그림의 좌표를 넘깁니다."
    return [encode_image(image), {"type": "text", "text": note}]


SCREEN_IMAGE_MAX = 1568  # AI에게 보내는 그림의 긴 변


def encode_image(image) -> dict:
    """그림을 API에 보낼 수 있는 크기와 형식으로 바꾼다."""
    image = image.convert("RGB")
    image.thumbnail((SCREEN_IMAGE_MAX, SCREEN_IMAGE_MAX))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=80)
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/jpeg",
            "data": base64.standard_b64encode(buffer.getvalue()).decode("ascii"),
        },
    }


@skill("lock_pc", "컴퓨터 화면을 잠근다.")
def lock_pc(ctx):
    _need_windows()
    import ctypes

    ctypes.windll.user32.LockWorkStation()
    return "화면을 잠갔습니다."


@skill(
    "power_off",
    "컴퓨터를 끄거나 다시 시작한다. 30초 뒤에 실행되며, 실행 전에 사용자에게 한 번 더 확인한다.",
    {"mode": {"type": "string", "enum": ["shutdown", "restart"], "description": "끄기 또는 다시 시작"}},
    ["mode"],
    confirm=lambda args: (
        "컴퓨터를 다시 시작할까요?" if args.get("mode") == "restart" else "컴퓨터를 끌까요?"
    ),
)
def power_off(ctx, mode):
    _need_windows()
    flag = "/r" if mode == "restart" else "/s"
    code = subprocess.run(["shutdown", flag, "/t", "30"], capture_output=True).returncode
    if code == 1190:
        return "이미 끄기가 예약돼 있습니다. 취소하려면 cancel_power_off를 씁니다."
    if code:
        raise OSError(f"끄기를 예약하지 못했습니다 (오류 {code})")
    return "30초 뒤에 실행됩니다. 취소하려면 cancel_power_off를 씁니다."


@skill("cancel_power_off", "예약된 컴퓨터 끄기나 다시 시작을 취소한다.")
def cancel_power_off(ctx):
    _need_windows()
    code = subprocess.run(["shutdown", "/a"], capture_output=True).returncode
    if code == 1116:
        return "예약된 끄기가 없습니다."
    if code:
        raise OSError(f"취소하지 못했습니다 (오류 {code})")
    return "취소했습니다."
