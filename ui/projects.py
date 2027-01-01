"""Read source text without importing code. Backup and restore only explicit files."""
import ast
import hashlib
import os
from pathlib import Path
import shutil

ALLOWED = {".py", ".js", ".ts", ".css", ".html", ".md", ".kt"}
SKIP = {"build","dist","data","node_modules","__pycache__","venv","target","secrets"}


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda:False)()


def location(root, relative):
    base=Path(root)
    name=Path(relative)
    if (not root or not base.is_absolute() or str(base).startswith(("//","\\\\"))
            or not base.is_dir() or linked(base) or name.anchor or ":" in relative
            or name.suffix.lower() not in ALLOWED):
        raise ValueError("프로젝트 경로를 확인하세요.")
    path=base
    for part in name.parts:
        path=path/part
        if part.startswith(".") or part.lower() in SKIP or linked(path):
            raise ValueError("제외된 경로입니다.")
    if not path.resolve().is_relative_to(base.resolve()) or not path.is_file() or path.stat().st_size>500000:
        raise ValueError("대상 파일을 확인하세요.")
    return path


def inspect_project(root):
    base=Path(root)
    if not root or not base.is_absolute() or str(base).startswith(("//","\\\\")) or linked(base) or not base.is_dir():
        return "로컬 설정에 project_folder를 지정해 주세요."
    seen=0
    issues=[]
    newest=[]
    for directory,dirs,files in os.walk(base):
        dirs[:]=[d for d in dirs if not d.startswith(".") and d.lower() not in SKIP and not linked(Path(directory)/d)]
        for file in files:
            if file.startswith(".") or Path(file).suffix.lower() not in ALLOWED:
                continue
            relative=str((Path(directory)/file).relative_to(base))
            try:
                path=location(root,relative)
                newest.append((path.stat().st_mtime,relative))
                seen+=1
                if path.suffix.lower()==".py":
                    ast.parse(path.read_text(encoding="utf-8-sig"))
            except SyntaxError as exc:
                issues.append(f"{relative} · {exc.lineno}행 · 문법 오류")
            except (OSError,ValueError,RecursionError):
                issues.append(relative+" · 검사 제외")
            if seen>=200:
                break
        if seen>=200:
            break
    return "\n".join([f"소스 {seen}개 · Python 구문 검사 · 실행 안 함", "최근 수정",
                      *(name for _,name in sorted(newest,reverse=True)[:5]),*issues[:15]])


def backup(root, relative, folder, restore, confirm):
    path=location(root,relative)
    key=hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:24]
    store=folder/"backups"/key
    if linked(store) or linked(store.parent):
        raise ValueError("백업 폴더 오류")
    snapshot=store/"saved"
    if restore and (not snapshot.is_file() or linked(snapshot)):
        return "백업이 없어요."
    if not confirm(f"{relative} 파일을 백업에서 복원할까요? 현재 파일도 따로 보관합니다." if restore
                   else f"{relative} 파일을 로컬에 백업할까요? 이전 백업은 유지합니다."):
        return "취소했어요."
    if location(root,relative)!=path:
        raise ValueError("대상 변경")
    store.mkdir(parents=True,exist_ok=True)
    target=path if restore else snapshot
    source=snapshot if restore else path
    if linked(target) or source.stat().st_size>500000:
        raise ValueError("파일 오류")
    if target.exists():
        old=store/hashlib.sha256(target.read_bytes()).hexdigest()[:24]
        if not old.exists():
            with old.open("xb") as f:
                f.write(target.read_bytes())
    import tempfile
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as f:
        temp=Path(f.name)
        f.write(source.read_bytes())
    try:
        shutil.copymode(source,temp)
        os.replace(temp,target)
    finally:
        temp.unlink(missing_ok=True)
    return "복원 완료" if restore else "백업 완료"
