"""스킬 파일은 검사 전체에서 한 번만 불러온다(두 번 불러오면 검사가 붙잡아 둔 모듈과 등록된 스킬이 어긋난다)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from assistant import skills  # noqa: E402

skills.load_skills(ROOT / "skills")
