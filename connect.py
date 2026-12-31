"""연결 도우미: 달력 주소와 메일 앱 비밀번호를 받아 .env에 넣고, 실제로 연결되는지 그 자리에서 확인한다.

붙여 넣는 값은 화면에 보이지 않고, 이 프로그램도 값을 출력하지 않는다. 값은 이 컴퓨터의 .env 파일에만 남는다.
쓰는 법: 연결.bat 을 더블클릭하거나, 루온에게 "달력 연결해 줘"라고 말한다.
"""

from __future__ import annotations

import getpass
import imaplib
import os
import re
import sys
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

CALENDAR_PAGE = "https://calendar.google.com/calendar/u/0/r/settings"
APP_PASSWORD_PAGE = "https://myaccount.google.com/apppasswords"
NAVER_IMAP_PAGE = "https://mail.naver.com/v2/settings/smtp/imap"


def env_path() -> Path:
    """루온이 읽는 .env 파일. LUON_ENV_FILE로 다른 곳을 가리킬 수 있다."""
    return Path(os.environ.get("LUON_ENV_FILE", "").strip() or ROOT / ".env")


def save_settings(path: Path, values: dict[str, str]) -> None:
    """.env의 해당 줄만 바꾸거나 덧붙인다. 다른 줄은 그대로 둔다."""
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    left = dict(values)
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if "=" in line and not line.lstrip().startswith("#") and key in left:
            lines[i] = f"{key}={left.pop(key)}"
    if left:
        if lines and lines[-1].strip():
            lines.append("")
        lines += [f"{key}={value}" for key, value in left.items()]
    temp = path.with_name(path.name + ".tmp")
    temp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temp.replace(path)


def check_calendar(module, address: str) -> tuple[str, str]:
    """달력 주소가 맞으면 (다듬은 주소, 오늘 일정이 몇 개인지 알려 주는 말)을, 틀리면 ValueError를 낸다."""
    address = address.strip().strip('"').strip("'")
    if address.lower().startswith("webcal://"):
        address = "https://" + address[len("webcal://"):]
    if not address.lower().startswith("https://"):
        raise ValueError("https:// 로 시작하는 주소가 아니에요. 'iCal 형식의 비공개 주소'를 복사했는지 확인해 주세요.")
    try:
        text = module.fetch_calendar(address)
    except OSError:
        raise ValueError(
            "그 주소에서 달력을 받아오지 못했어요. '공개 주소'가 아니라 그 아래의 '비공개 주소'를 복사했는지 확인해 주세요."
        ) from None
    if "BEGIN:VCALENDAR" not in text[:2000].upper():
        raise ValueError("달력 파일이 아니에요. 주소 끝이 basic.ics 로 끝나는 '비공개 주소'를 복사해 주세요.")
    today = datetime.combine(datetime.now().date(), datetime.min.time())
    events = module.expand(module.parse_events(text), today, today + timedelta(days=1))
    return address, f"달력이 연결됐어요. 오늘 일정은 {len(events)}개예요."


def check_mail(module, address: str, password: str) -> str:
    """메일함에 들어가지면 안 읽은 메일 수를 알려 주는 말을, 안 되면 ValueError를 낸다."""
    os.environ["LUON_MAIL_ADDRESS"], os.environ["LUON_MAIL_PASSWORD"] = address, password
    if module.mail_account() is None:
        raise ValueError("이 메일 주소는 아직 지원하지 않아요. 지메일, 네이버, 다음, 카카오 메일을 쓸 수 있어요.")
    try:
        box = module.open_mailbox()
    except imaplib.IMAP4.error:
        raise ValueError(
            "로그인이 안 됐어요. 평소 비밀번호가 아니라 '앱 비밀번호'인지, 네이버라면 IMAP 사용이 켜져 있는지 확인해 주세요."
        ) from None
    except OSError:
        raise ValueError("메일 서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.") from None
    try:
        _, data = box.uid("SEARCH", None, "UNSEEN")
        unread = len((data[0] or b"").split())
    finally:
        try:
            box.logout()
        except (imaplib.IMAP4.error, OSError):
            pass
    return f"메일이 연결됐어요. 안 읽은 메일은 {unread}통이에요."


def read_masked(getch, put, paste) -> str:
    """한 줄을 받되 글자 대신 *만 보여 준다. Ctrl+V는 클립보드를 직접 읽어, 어느 창에서든 붙여 넣기가 된다."""
    chars: list[str] = []
    while True:
        ch = getch()
        if ch in ("\r", "\n"):
            put("\n")
            break
        if ch == "\x03":
            raise KeyboardInterrupt
        if ch == "\x16":  # Ctrl+V
            text = (paste() or "").strip().splitlines()
            if text:
                chars += list(text[0])
                put(f"[붙여 넣음: {len(text[0])}자]")
            else:
                put("[복사해 둔 것이 없어요]")
        elif ch in ("\b", "\x7f"):
            if chars:
                chars.pop()
                put("\b \b")
        elif ch in ("\x00", "\xe0"):
            getch()  # 방향키 같은 것은 두 글자로 들어온다. 버린다.
        elif ch == "\x1b" or ch.isprintable():
            chars.append(ch)
            if ch != "\x1b":
                put("*")
    text = re.sub(r"\x1b\[[0-9;]*[~A-Za-z]", "", "".join(chars)).replace("\x1b", "")
    return text.strip()


def ask_hidden(prompt: str) -> str:
    """값을 화면에 보이지 않게 받는다. 받았다는 것은 알 수 있게 *와 글자 수를 보여 준다."""
    if sys.platform != "win32" or not sys.stdin.isatty():
        return getpass.getpass(prompt).strip()
    import msvcrt

    from assistant import skills

    if skills.skill_module("system") is None:
        skills.load_file(ROOT / "skills" / "system.py")

    def paste() -> str:
        try:
            return skills.skill_module("system").clipboard_text()
        except Exception:  # noqa: BLE001 - 클립보드를 못 읽어도 손으로 칠 수는 있어야 한다
            return ""

    def put(text: str) -> None:
        sys.stdout.write(text)
        sys.stdout.flush()

    put(prompt)
    text = read_masked(msvcrt.getwch, put, paste)
    if text:
        put(f"  {len(text)}자를 받았어요. 확인하는 중이에요...\n")
    return text


def connect_calendar(module, path: Path, ask=ask_hidden, show=print, open_page=webbrowser.open) -> bool:
    show("\n[1] 달력 (구글 캘린더)")
    show("  브라우저에 구글 캘린더 설정을 열게요. 이렇게 해 주세요:")
    show("   1. 왼쪽 아래 '내 캘린더의 설정'에서 내 이름(캘린더)을 누릅니다.")
    show("   2. 맨 아래로 내려 '캘린더 통합'에서 'iCal 형식의 비공개 주소' 옆 복사 단추를 누릅니다.")
    show("   3. 여기로 돌아와 붙여 넣고(Ctrl+V 또는 마우스 오른쪽 단추) Enter를 누릅니다.")
    show("  붙여 넣은 주소는 글자 대신 [붙여 넣음: 몇 자]로만 보여요. 그게 보이면 꼭 Enter를 눌러 주세요.")
    show("  건너뛰려면 아무것도 넣지 않고 Enter를 누르세요.")
    open_page(CALENDAR_PAGE)
    for _ in range(3):
        address = ask("  비공개 주소: ")
        if not address:
            show("  달력은 건너뛸게요.")
            return False
        try:
            address, result = check_calendar(module, address)
        except ValueError as exc:
            show(f"  {exc}")
            continue
        save_settings(path, {"LUON_CALENDAR_ICS": address})
        show(f"  {result}")
        return True
    show("  세 번 안 돼서 달력은 넘어갈게요. 나중에 다시 해 보세요.")
    return False


def connect_mail(module, path: Path, ask=ask_hidden, ask_plain=input, show=print, open_page=webbrowser.open) -> bool:
    show("\n[2] 메일")
    address = ask_plain("  메일 주소 (건너뛰려면 그냥 Enter): ").strip()
    if not address:
        show("  메일은 건너뛸게요.")
        return False
    if "@" not in address:
        show("  메일 주소가 아니에요. 메일은 건너뛸게요.")
        return False
    domain = address.rsplit("@", 1)[1].lower()
    if domain in ("gmail.com", "googlemail.com"):
        show("  브라우저에 구글 '앱 비밀번호' 화면을 열게요. 이렇게 해 주세요:")
        show("   1. 앱 이름에 '루온'이라고 적고 '만들기'를 누릅니다.")
        show("   2. 나온 16자리를 복사해 여기에 붙여 넣고 Enter를 누릅니다.")
        show("  '이 설정을 사용할 수 없다'고 나오면, 구글 계정 > 보안에서 2단계 인증을 먼저 켜야 해요.")
        open_page(APP_PASSWORD_PAGE)
    elif domain == "naver.com":
        show("  브라우저에 네이버 메일 설정을 열게요. 'IMAP/SMTP 사용'을 '사용함'으로 바꾸고 저장해 주세요.")
        show("  2단계 인증을 쓰면 네이버 보안 설정에서 '애플리케이션 비밀번호'를 만들어 그것을 넣어야 해요.")
        open_page(NAVER_IMAP_PAGE)
    else:
        show("  메일 서비스의 설정에서 IMAP 사용을 켜고, 앱 비밀번호가 있으면 그것을 준비해 주세요.")
    show("  붙여 넣은 비밀번호는 글자 대신 [붙여 넣음: 몇 자]로만 보여요. 그게 보이면 꼭 Enter를 눌러 주세요.")
    for _ in range(3):
        password = ask("  앱 비밀번호: ").replace(" ", "")
        if not password:
            show("  메일은 건너뛸게요.")
            return False
        try:
            result = check_mail(module, address, password)
        except ValueError as exc:
            show(f"  {exc}")
            continue
        save_settings(path, {"LUON_MAIL_ADDRESS": address, "LUON_MAIL_PASSWORD": password})
        show(f"  {result}")
        return True
    show("  세 번 안 돼서 메일은 넘어갈게요. 나중에 다시 해 보세요.")
    return False


def bring_to_front() -> None:
    """도우미 창을 다른 창들 위로 올린다. 전체 화면인 루온 뒤에 숨어 있으면 있는 줄도 모른다."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    kernel32, user32 = ctypes.WinDLL("kernel32"), ctypes.WinDLL("user32")
    kernel32.GetConsoleWindow.restype = wintypes.HWND
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
    kernel32.SetConsoleTitleW("루온 연결 도우미")
    window = kernel32.GetConsoleWindow()
    if not window:
        return
    user32.ShowWindow(window, 9)  # 작게 접혀 있으면 편다
    user32.SetWindowPos(window, wintypes.HWND(-1), 120, 90, 0, 0, 0x0001 | 0x0040)  # 항상 위, 크기는 그대로
    user32.SetForegroundWindow(window)


def load_module():
    from assistant import skills

    skills.load_file(ROOT / "skills" / "calendar_mail.py")
    return skills.skill_module("calendar_mail")


def main() -> None:
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    path = env_path()
    bring_to_front()
    print("루온 연결 도우미")
    print("달력과 메일을 루온에 연결합니다. 넣은 값은 이 컴퓨터의 설정 파일에만 저장돼요.")
    module = load_module()
    done = []
    if which in ("all", "calendar"):
        done.append(connect_calendar(module, path))
    if which in ("all", "mail"):
        done.append(connect_mail(module, path))
    if any(done):
        print("\n다 됐어요. 루온에게 '오늘 일정 뭐야?', '새 메일 왔어?'라고 물어보세요. 다시 켜지 않아도 돼요.")
    else:
        print("\n바뀐 것이 없어요.")
    try:
        input("\nEnter를 누르면 닫힙니다.")
    except EOFError:
        pass


if __name__ == "__main__":
    main()
