"""작업물: 루온이 만들어 낸 것(3D 모델, 보고서, 그림, 웹페이지, 프로그램, 발표 자료)을 저장하고 보여 준다.

작업물 하나는 data/works/<이름>/ 폴더 하나다. 같은 제목으로 다시 만들면 그 폴더를 새 내용으로 바꾼다.
"""

from __future__ import annotations

import json
import os
import re
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

KINDS = {"3d": "3D 모델", "report": "보고서", "diagram": "그림", "webpage": "웹페이지", "program": "프로그램", "slides": "발표 자료"}
RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}
WEB_DIR = Path(__file__).resolve().parent / "web"


def works_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "works"


# 열면 곧바로 실행되는 파일들. AI가 쓴 코드가 확인 없이 돌지 않도록, 이런 파일을 여는 길은 먼저 사용자에게 묻는다.
RUNNABLE = {".py", ".pyw", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta",
            ".reg", ".jar", ".exe", ".com", ".scr", ".msi", ".lnk", ".url"}


def slugify(title: str) -> str:
    """제목을 폴더 이름으로 쓸 수 있게 바꾼다. 한글은 그대로 둔다."""
    slug = re.sub(r"[^\w]+", "-", title.strip(), flags=re.UNICODE).strip("-_")[:40].strip("-_")
    if not slug or slug.lower() in RESERVED:
        slug = f"작업물-{slug}" if slug else "작업물"
    return slug


def save(data_dir: Path, title: str, kind: str, files: dict, main: str, note: str = "") -> dict:
    """작업물을 저장하고 그 정보를 돌려준다. files는 {파일 이름: 글 또는 바이트}."""
    title = title.strip() or "이름 없는 작업물"
    base, number = slugify(title), 2
    slug = base
    while True:  # 같은 이름의 다른 종류(보고서 '의자'와 3D '의자')가 서로를 덮어쓰지 않게 자리를 따로 잡는다
        folder = works_dir(data_dir) / slug
        old = read_meta(folder) or {}
        if not old or old.get("kind") == kind:
            break
        slug, number = f"{base}-{number}", number + 1
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now().isoformat()
    for name, content in files.items():
        if isinstance(content, str):
            (folder / name).write_text(content, encoding="utf-8", newline="\n")
        else:
            (folder / name).write_bytes(content)
    meta = {
        "title": title,
        "slug": slug,
        "kind": kind,
        "main": main,
        "files": sorted(files),
        "note": note,
        "created": old.get("created", now),
        "updated": now,
    }
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def read_meta(folder: Path) -> dict | None:
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return meta if isinstance(meta, dict) and meta.get("slug") == folder.name else None


def all_works(data_dir: Path) -> list[dict]:
    """모든 작업물. 최근에 고친 것이 먼저."""
    folder = works_dir(data_dir)
    if not folder.is_dir():
        return []
    found = [meta for meta in (read_meta(p) for p in folder.iterdir() if p.is_dir()) if meta]
    return sorted(found, key=lambda m: m.get("updated", ""), reverse=True)


def find(data_dir: Path, title: str, kind: str | None = None) -> dict | None:
    """제목으로 작업물을 찾는다. 정확히 같은 것이 없으면 제목에 그 말이 들어간 가장 최근 것."""
    works = [m for m in all_works(data_dir) if kind is None or m["kind"] == kind]
    wanted = slugify(title)
    flat = re.sub(r"\s+", "", title).lower()
    for meta in works:
        if meta["slug"] == wanted or slugify(meta["title"]) == wanted:
            return meta
    for meta in works:
        if flat and flat in re.sub(r"\s+", "", meta["title"]).lower():
            return meta
    return None


def folder_of(data_dir: Path, meta: dict) -> Path:
    return works_dir(data_dir) / meta["slug"]


def open_path(path: Path) -> None:
    """파일이나 폴더를 그 종류에 맞는 프로그램으로 연다(HTML은 브라우저, 폴더는 탐색기)."""
    if sys.platform == "win32":
        os.startfile(str(path))  # noqa: S606
    else:
        webbrowser.open(Path(path).resolve().as_uri())


def present(ctx, meta: dict) -> str:
    """방금 만든 작업물을 사용자에게 보여 준다. 어디에 보여 줬는지 한 문장으로 돌려준다."""
    ctx.produced.append(meta["slug"])
    if ctx.origin != "local":
        return "사용자는 지금 휴대폰으로 접속해 있어서, 휴대폰 화면에 열어 볼 수 있는 버튼을 띄웠습니다."
    folder = folder_of(ctx.config.data_path, meta)
    runs = meta.get("kind") == "program" or Path(meta["main"]).suffix.lower() in RUNNABLE
    try:
        open_path(folder if runs else folder / meta["main"])
    except Exception as exc:
        return f"저장은 했지만 화면에 띄우지 못했습니다({type(exc).__name__})."
    if runs:  # 실행은 사용자에게 묻는 run_program으로만 한다
        return "코드가 든 폴더를 열었습니다. 실행하지는 않았습니다. 실행하려면 run_program을 씁니다."
    return "컴퓨터 화면에 띄웠습니다."


def template(name: str) -> str:
    return (WEB_DIR / name).read_text(encoding="utf-8")


def embed_json(data) -> str:
    """HTML의 <script> 안에 안전하게 넣을 수 있는 JSON 글."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
