"""스킬 파일은 검사 전체에서 한 번만 불러온다(두 번 불러오면 검사가 붙잡아 둔 모듈과 등록된 스킬이 어긋난다)."""

import pytest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from assistant import skills  # noqa: E402

skills.load_skills(ROOT / "skills")


@pytest.fixture(autouse=True)
def no_real_windows(monkeypatch):
    """검사 중에는 실제 브라우저나 프로그램을 열지 않는다. 여는 것을 보려는 검사는 가짜로 바꿔 끼운다."""
    import os
    import webbrowser

    def refuse(*args, **kwargs):
        raise AssertionError(f"검사에서 실제 창을 열려고 했습니다: {args[:1]}")

    monkeypatch.setattr(webbrowser, "open", refuse)
    if hasattr(os, "startfile"):
        monkeypatch.setattr(os, "startfile", refuse)
