"""루온의 데스크톱 창. 기본은 이 폴더의 비서이며 기존 설치본도 선택할 수 있다."""
import argparse
import os
import sys
from pathlib import Path


def start():
    parser = argparse.ArgumentParser()
    parser.add_argument("--text", action="store_true")
    parser.add_argument("--mute", action="store_true")
    parser.add_argument("--installed", action="store_true")
    parser.add_argument("--local", action="store_true")
    args = parser.parse_args()
    if args.installed:
        project = Path(r"C:\luon-assistant")
        if not (project / "main.py").is_file():
            raise FileNotFoundError("C:\\luon-assistant 설치본을 찾지 못했어요. 실행.bat을 사용해 주세요.")
        os.chdir(project)
        sys.path.insert(0, str(project))

    from assistant.config import load_config, load_env
    from ui.session import Session
    from ui.window import Window

    if not args.local:
        load_env()
    config = load_config()
    session = Session(config, mic=not args.text, sound=not args.mute, local=args.local)
    window = Window(session)
    session.start()
    window.run()


if __name__ == "__main__":
    try:
        start()
    except Exception as exc:
        if sys.stderr:
            raise
        import ctypes
        message = str(exc) if isinstance(exc, (FileNotFoundError, ValueError)) and str(exc) else (
            f"실행하지 못했어요. 설치와 config.json을 확인해 주세요.\n{type(exc).__name__}"
        )
        ctypes.windll.user32.MessageBoxW(None, message, "Luon", 16)
