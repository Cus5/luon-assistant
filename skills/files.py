"""파일 스킬: 내 파일을 찾고, 읽고, 열고, 정리한다.

읽기와 찾기는 묻지 않고 하지만, 옮기거나 지우는 일은 먼저 사용자에게 확인한다.
지울 때는 휴지통으로 보내고, 옮긴 것은 undo_file_moves로 되돌릴 수 있게 적어 둔다.
"""

import json
import os
import re
import shutil
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

from assistant import works
from assistant.skills import skill

IS_WINDOWS = sys.platform == "win32"

# 사용자가 말로 부르는 폴더 이름과 실제 폴더.
FOLDER_NAMES = {
    "바탕화면": "Desktop", "데스크톱": "Desktop", "desktop": "Desktop",
    "문서": "Documents", "내문서": "Documents", "documents": "Documents",
    "다운로드": "Downloads", "downloads": "Downloads",
    "사진": "Pictures", "그림": "Pictures", "pictures": "Pictures",
    "동영상": "Videos", "비디오": "Videos", "videos": "Videos",
    "음악": "Music", "music": "Music",
}
# 말로 부르는 폴더의 실제 이름들. OneDrive가 바탕화면·문서를 옮기면 한글 이름이 되기도 한다.
REAL_NAMES = {"Desktop": ("Desktop", "바탕 화면"), "Documents": ("Documents", "문서"), "Pictures": ("Pictures", "사진")}
KINDS = {
    "document": {".txt", ".md", ".doc", ".docx", ".hwp", ".hwpx", ".pdf", ".ppt", ".pptx", ".xls", ".xlsx", ".csv", ".rtf"},
    "image": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".svg"},
    "video": {".mp4", ".mov", ".avi", ".mkv", ".wmv", ".webm"},
    "audio": {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"},
    "archive": {".zip", ".7z", ".rar", ".tar", ".gz"},
}
KIND_FOLDERS = {"document": "문서", "image": "사진", "video": "동영상", "audio": "음악", "archive": "압축 파일"}
TEXT_TYPES = {".txt", ".md", ".csv", ".json", ".log", ".py", ".js", ".ts", ".html", ".css", ".xml", ".yaml", ".yml", ".ini", ".srt", ".bat"}
# 찾을 때 들어가지 않는 폴더. 프로그램이 쓰는 곳이라 사용자의 파일이 아니다.
SKIP_FOLDERS = {"appdata", "node_modules", "__pycache__", "$recycle.bin", "windows", "program files", "program files (x86)", "programdata"}
# 내용을 읽어 AI에게 보내지 않는 파일. 비밀번호나 키가 들어 있을 수 있다.
SECRET_NAME = re.compile(r"(^\.env|password|passwd|비밀번호|secret|credential|token|id_rsa|id_ed25519|\.pem$|\.key$|\.kdbx$|\.pfx$)", re.I)
READ_LIMIT = 8000
SEARCH_SECONDS = 8


def home() -> Path:
    return Path.home()


def known_folders() -> list[Path]:
    """사용자의 파일이 주로 있는 폴더들. OneDrive로 옮겨진 바탕화면·문서도 포함한다."""
    bases = [home()] + [p for p in home().glob("OneDrive*") if p.is_dir()]
    found = []
    for base in bases:
        for name in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music", "바탕 화면", "문서", "사진"):
            path = base / name
            if path.is_dir() and path not in found:
                found.append(path)
    return found


def resolve(text: str) -> Path:
    """'바탕화면/보고서.docx', '다운로드', 'C:/자료/a.txt' 같은 말을 실제 경로로 바꾼다."""
    text = text.strip().strip('"').replace("\\", "/")
    if not text:
        raise ValueError("경로가 비어 있습니다.")
    first, _, rest = text.partition("/")
    folder = FOLDER_NAMES.get(first.replace(" ", "").lower())
    if folder:
        base = next((p for p in known_folders() if p.name in REAL_NAMES.get(folder, (folder,))), home() / folder)
        return (base / rest).resolve() if rest else base.resolve()
    path = Path(text).expanduser()
    return (path if path.is_absolute() else home() / path).resolve()


def is_protected(path: Path) -> bool:
    """Windows나 프로그램이 쓰는 폴더인지. 이런 곳의 파일은 옮기거나 지우지 않는다."""
    try:
        parts = path.relative_to(home().resolve()).parts  # 사용자 폴더 안이면 그 안에서의 위치만 본다
    except ValueError:
        parts = path.parts
    return bool({part.lower() for part in parts} & SKIP_FOLDERS) or path.parent == path  # 드라이브 맨 위(C:\)도 건드리지 않는다


def is_whole_library(path: Path) -> bool:
    """사용자 폴더 전체나 바탕화면·문서 같은 큰 폴더 자체인지. 통째로 옮기거나 지우면 안 되는 것들이다."""
    base = home().resolve()
    return path == base or path in base.parents or path in [folder.resolve() for folder in known_folders()]


def is_secret(path: Path) -> bool:
    return bool(SECRET_NAME.search(path.name))


def describe(path: Path) -> str:
    try:
        info = path.stat()
    except OSError:
        return str(path)
    size = info.st_size
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            break
        size /= 1024
    return f"{path} ({size:.0f}{unit}, {datetime.fromtimestamp(info.st_mtime):%Y-%m-%d %H:%M})"


def walk(folder: Path, deadline: float):
    """folder 아래의 파일을 차례로 낸다. 숨김 폴더와 프로그램 폴더는 건너뛴다."""
    for current, folders, names in os.walk(folder):
        folders[:] = [f for f in folders if not f.startswith(".") and f.lower() not in SKIP_FOLDERS]
        for name in names:
            yield Path(current) / name
        if time.time() > deadline:
            return


@skill(
    "find_files",
    "사용자의 컴퓨터에서 파일을 찾는다. 이름의 일부, 종류, 최근 며칠 안에 바뀐 것으로 좁힐 수 있다. "
    "폴더를 말하지 않으면 바탕화면·문서·다운로드·사진·동영상·음악을 모두 찾는다. 최근에 바뀐 것부터 20개까지 돌려준다.",
    {
        "name": {"type": "string", "description": "파일 이름에 들어 있는 말. 비우면 이름을 가리지 않는다"},
        "folder": {"type": "string", "description": "찾을 폴더. 예: '다운로드', '바탕화면/학교', 'D:/자료'"},
        "kind": {"type": "string", "enum": list(KINDS), "description": "파일 종류"},
        "days": {"type": "integer", "description": "최근 며칠 안에 바뀐 파일만"},
    },
)
def find_files(ctx, name="", folder="", kind="", days=0):
    roots = [resolve(folder)] if folder else known_folders()
    wanted = re.sub(r"\s+", "", name).lower()
    types = KINDS.get(kind)
    since = time.time() - int(days) * 86400 if days else 0
    deadline = time.time() + SEARCH_SECONDS
    found = []
    for root in roots:
        if not root.is_dir():
            return f"'{root}' 폴더가 없습니다."
        for path in walk(root, deadline):
            if wanted and wanted not in re.sub(r"\s+", "", path.name).lower():
                continue
            if types and path.suffix.lower() not in types:
                continue
            try:
                changed = path.stat().st_mtime
            except OSError:
                continue
            if changed >= since:
                found.append((changed, path))
    if not found:
        return "조건에 맞는 파일을 찾지 못했습니다."
    found.sort(reverse=True)
    lines = [describe(path) for _, path in found[:20]]
    more = f"\n(모두 {len(found)}개 중 최근 20개)" if len(found) > 20 else ""
    late = "\n(시간이 오래 걸려 일부 폴더는 다 보지 못했습니다. 폴더를 좁혀 다시 찾을 수 있습니다.)" if time.time() > deadline else ""
    return "\n".join(lines) + more + late


@skill(
    "list_folder",
    "폴더 안에 무엇이 있는지 본다. 하위 폴더와 파일을 최근에 바뀐 것부터 40개까지 돌려준다.",
    {"folder": {"type": "string", "description": "볼 폴더. 예: '다운로드', '바탕화면'"}},
    ["folder"],
)
def list_folder(ctx, folder):
    path = resolve(folder)
    if not path.is_dir():
        return f"'{path}' 폴더가 없습니다."
    entries = sorted(path.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    folders = [p.name + "/" for p in entries if p.is_dir() and not p.name.startswith(".")]
    files = [p for p in entries if p.is_file()]
    lines = [f"폴더 {len(folders)}개, 파일 {len(files)}개"]
    if folders:
        lines.append("폴더: " + ", ".join(folders[:20]))
    lines += [describe(p) for p in files[:40]]
    return "\n".join(lines)


def _zip_text(path: Path, pattern: str) -> str:
    """docx·pptx 같은 묶음 파일 안의 글만 꺼낸다."""
    pieces = []
    with zipfile.ZipFile(path) as bundle:
        names = sorted(n for n in bundle.namelist() if re.fullmatch(pattern, n))
        for name in names:
            xml = bundle.read(name).decode("utf-8", "replace")
            xml = re.sub(r"</(w:p|a:p)>", "\n", xml)
            pieces.append(re.sub(r"<[^>]+>", "", xml))
    return "\n".join(pieces)


def read_text(path: Path) -> str:
    kind = path.suffix.lower()
    if kind == ".docx":
        return _zip_text(path, r"word/document\.xml")
    if kind == ".pptx":
        return _zip_text(path, r"ppt/slides/slide\d+\.xml")
    if kind in TEXT_TYPES or not kind:
        data = path.read_bytes()[: READ_LIMIT * 4]
        for encoding in ("utf-8-sig", "cp949"):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", "replace")
    raise ValueError(f"{kind} 파일은 내용을 읽지 못합니다. open_file로 열어서 보여 줄 수는 있습니다.")


@skill(
    "read_file",
    "파일의 내용을 읽는다. 글 파일(txt, md, csv 등)과 워드(docx), 파워포인트(pptx)를 읽을 수 있다. "
    "사용자가 파일 내용을 묻거나 요약·정리를 부탁할 때 쓴다. 긴 파일은 앞부분만 읽는다.",
    {"path": {"type": "string", "description": "파일 경로. find_files가 돌려준 경로를 그대로 넘긴다"}},
    ["path"],
)
def read_file(ctx, path):
    target = resolve(path)
    if not target.is_file():
        return f"'{target}' 파일이 없습니다. find_files로 정확한 경로를 찾으세요."
    if is_secret(target) or is_protected(target):
        return "비밀번호나 키가 들어 있을 수 있는 파일이라 읽지 않습니다."
    try:
        text = read_text(target).strip()
    except (ValueError, zipfile.BadZipFile, OSError) as exc:
        return str(exc) if isinstance(exc, ValueError) else f"파일을 읽지 못했습니다({type(exc).__name__})."
    if not text:
        return "파일에 글이 없습니다."
    cut = "\n(뒷부분은 길어서 생략했습니다.)" if len(text) > READ_LIMIT else ""
    return text[:READ_LIMIT] + cut


@skill(
    "open_file",
    "파일이나 폴더를 사용자의 화면에 연다. 파일은 그 종류에 맞는 프로그램으로, 폴더는 탐색기로 열린다.",
    {"path": {"type": "string", "description": "열 파일이나 폴더. 예: '다운로드', find_files가 돌려준 경로"}},
    ["path"],
)
def open_file(ctx, path):
    if ctx.origin != "local":
        return "파일은 컴퓨터 앞에서만 열 수 있습니다."
    target = resolve(path)
    if not target.exists():
        return f"'{target}'을(를) 찾지 못했습니다."
    if target.is_file() and target.suffix.lower() in works.RUNNABLE:
        if not ctx.confirm(f"'{target.name}'은 열면 바로 실행되는 파일입니다. 실행할까요?"):
            return "실행하지 않았습니다."
    works.open_path(target)
    return f"'{target.name}'을(를) 열었습니다."


# ---- 옮기기와 지우기 --------------------------------------------------------


def moves_log(ctx) -> Path:
    return ctx.config.data_path / "file_moves.jsonl"


def free_name(target: Path) -> Path:
    """같은 이름이 이미 있으면 덮어쓰지 않고 '이름 (2)'처럼 번호를 붙인다."""
    candidate, number = target, 2
    while candidate.exists():
        candidate = target.with_name(f"{target.stem} ({number}){target.suffix}")
        number += 1
    return candidate


def why(exc: Exception) -> str:
    """옮기지 못한 까닭을 듣기 쉬운 말로."""
    if isinstance(exc, PermissionError):
        return str(exc) if "옮기면 안 되는" in str(exc) else "다른 프로그램이 쓰는 중이거나 권한이 없음"
    if isinstance(exc, FileNotFoundError):
        return "파일이 없음"
    return "옮기지 못함"


def named(paths: list, what: str) -> str:
    """확인 질문에 넣을 말. 한두 개면 이름을 불러 주어, 잘못 고른 것을 사용자가 알아챌 수 있게 한다."""
    names = [Path(str(p).replace("\\", "/")).name or str(p) for p in paths]
    if len(names) == 1:
        return f"'{names[0]}' {what}"
    if len(names) == 2:
        return f"'{names[0]}'과 '{names[1]}' {what}"
    return f"'{names[0]}' 등 {len(names)}개 {what}" if names else f"{what} 0개"


def move_all(ctx, pairs: list[tuple[Path, Path]]) -> tuple[list, list]:
    """(원래 자리, 새 자리) 목록대로 옮기고, 되돌릴 수 있게 기록한다. (옮긴 것, 못 옮긴 것)을 돌려준다."""
    done, failed = [], []
    for source, target in pairs:
        try:
            if is_protected(source) or is_protected(target) or is_whole_library(source):
                raise PermissionError("옮기면 안 되는 폴더")
            target.parent.mkdir(parents=True, exist_ok=True)
            target = free_name(target)
            shutil.move(str(source), str(target))  # 다른 드라이브로도 옮겨진다(rename은 같은 드라이브 안에서만 된다)
            done.append((str(source), str(target)))
        except OSError as exc:
            failed.append(f"{source.name}({why(exc)})")
    if done:
        with moves_log(ctx).open("a", encoding="utf-8") as log:
            log.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "moves": done}, ensure_ascii=False) + "\n")
    return done, failed


def report(done: list, failed: list) -> str:
    text = f"{len(done)}개를 옮겼습니다."
    if failed:
        text += f" {len(failed)}개는 옮기지 못했습니다: " + ", ".join(failed[:5])
    return text + " 되돌리려면 undo_file_moves를 씁니다." if done else text


@skill(
    "move_files",
    "파일이나 폴더를 다른 폴더로 옮기거나 이름을 바꾼다. 실행 전에 사용자에게 확인한다. "
    "같은 이름이 이미 있으면 덮어쓰지 않고 번호를 붙인다.",
    {
        "moves": {
            "type": "array",
            "description": "옮길 목록",
            "items": {
                "type": "object",
                "properties": {
                    "source": {"type": "string", "description": "지금 경로"},
                    "target": {"type": "string", "description": "새 경로(파일 이름까지). 이름만 바꾸려면 같은 폴더에 새 이름을 적는다"},
                },
                "required": ["source", "target"],
            },
        }
    },
    ["moves"],
    confirm=lambda args: named([m.get("source", "") for m in args.get("moves") or [] if isinstance(m, dict)], "파일을 옮길까요?"),
)
def move_files(ctx, moves):
    pairs = []
    for item in moves:
        source = resolve(item["source"])
        if not source.exists():
            return f"'{source}'이(가) 없습니다. 아무것도 옮기지 않았습니다."
        pairs.append((source, resolve(item["target"])))
    return report(*move_all(ctx, pairs))


@skill(
    "tidy_folder",
    "어질러진 폴더를 정리한다. 폴더 바로 아래의 파일들을 종류별(문서, 사진, 동영상, 음악, 압축 파일) 또는 "
    "바뀐 달별(2026-12) 하위 폴더로 나눠 옮긴다. 하위 폴더 안은 건드리지 않는다. 실행 전에 사용자에게 확인한다.",
    {
        "folder": {"type": "string", "description": "정리할 폴더. 예: '다운로드', '바탕화면'"},
        "by": {"type": "string", "enum": ["kind", "month"], "description": "kind: 종류별(기본), month: 달별"},
    },
    ["folder"],
    confirm=lambda args: f"{args.get('folder', '이')} 폴더의 파일을 하위 폴더로 나눠 정리할까요?",
)
def tidy_folder(ctx, folder, by="kind"):
    root = resolve(folder)
    if not root.is_dir():
        return f"'{root}' 폴더가 없습니다."
    pairs = []
    for path in root.iterdir():
        if not path.is_file() or path.name.startswith(".") or path.suffix.lower() in (".lnk", ".ini", ".url"):
            continue  # 바로가기와 설정 파일은 제자리에 둔다
        if by == "month":
            group = f"{datetime.fromtimestamp(path.stat().st_mtime):%Y-%m}"
        else:
            group = next((KIND_FOLDERS[k] for k, types in KINDS.items() if path.suffix.lower() in types), "")
        if group:
            pairs.append((path, root / group / path.name))
    if not pairs:
        return "정리할 파일이 없습니다."
    return report(*move_all(ctx, pairs))


@skill(
    "undo_file_moves",
    "move_files나 tidy_folder로 마지막에 옮긴 파일들을 원래 자리로 되돌린다.",
    confirm=lambda args: "마지막에 옮긴 파일들을 원래 자리로 되돌릴까요?",
)
def undo_file_moves(ctx):
    log = moves_log(ctx)
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    if not lines:
        return "되돌릴 기록이 없습니다."
    last = json.loads(lines[-1])
    back, failed = 0, 0
    for source, target in reversed(last["moves"]):
        try:
            if Path(source).exists():
                raise FileExistsError
            Path(source).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(target), str(source))
            back += 1
        except OSError:
            failed += 1
    log.write_text("".join(line + "\n" for line in lines[:-1]), encoding="utf-8")
    return f"{back}개를 원래 자리로 되돌렸습니다." + (f" {failed}개는 되돌리지 못했습니다." if failed else "")


def send_to_recycle_bin(paths: list[Path]) -> None:
    """Windows 휴지통으로 보낸다. 휴지통에서 다시 꺼낼 수 있다."""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    # FO_DELETE = 3, 휴지통으로(0x40) + 묻지 않음(0x10) + 창 없음(0x4) + 오류 창 없음(0x400)
    # + 휴지통에 못 들어가 완전히 지워질 때는 Windows가 직접 묻게 함(0x4000)
    operation = SHFILEOPSTRUCTW(None, 3, "\0".join(str(p) for p in paths) + "\0\0", None,
                                0x40 | 0x10 | 0x4 | 0x400 | 0x4000, False, None, None)
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation))
    if code:
        raise OSError(f"휴지통으로 보내지 못했습니다 (오류 {code})")


def has_recycle_bin(path: Path) -> bool:
    """이 경로가 휴지통이 있는 곳(컴퓨터에 붙은 디스크)인지. USB 메모리나 네트워크 드라이브는 지우면 바로 없어진다."""
    import ctypes

    return ctypes.windll.kernel32.GetDriveTypeW(str(Path(path).anchor)) == 3  # DRIVE_FIXED


@skill(
    "trash_files",
    "파일이나 폴더를 휴지통으로 보낸다. 완전히 지우지 않으므로 휴지통에서 다시 꺼낼 수 있다. 실행 전에 사용자에게 확인한다.",
    {"paths": {"type": "array", "items": {"type": "string"}, "description": "휴지통으로 보낼 경로들"}},
    ["paths"],
    confirm=lambda args: named(args.get("paths") or [], "휴지통으로 보낼까요?"),
)
def trash_files(ctx, paths):
    if not IS_WINDOWS:
        raise OSError("이 스킬은 Windows에서만 동작합니다.")
    targets = [resolve(p) for p in paths]
    missing = [p.name for p in targets if not p.exists()]
    if missing:
        return f"찾지 못한 것이 있어 아무것도 지우지 않았습니다: {', '.join(missing[:5])}"
    if any(is_protected(p) or is_whole_library(p) for p in targets):
        return "Windows나 프로그램이 쓰는 폴더, 그리고 바탕화면·문서 같은 폴더 자체는 지우지 않습니다."
    loose = [p.name for p in targets if not has_recycle_bin(p)]
    if loose:
        return ("USB 메모리나 네트워크 드라이브에는 휴지통이 없어서, 보내면 되살릴 수 없게 지워집니다. "
                f"그래서 지우지 않았습니다: {', '.join(loose[:5])}. 꼭 지워야 하면 사용자가 직접 지워야 합니다.")
    send_to_recycle_bin(targets)
    return f"{len(targets)}개를 휴지통으로 보냈습니다."
