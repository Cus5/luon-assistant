"""스킬(비서가 쓸 수 있는 능력) 등록과 실행.

skills 폴더에 파이썬 파일을 넣고 @skill 로 함수를 감싸면 비서의 새 능력이 된다.
비서가 스스로 만든 스킬은 data/skills 폴더에 따로 쌓인다.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass
class Skill:
    name: str
    description: str
    properties: dict
    required: list[str]
    func: Callable[..., Any]
    # 실행 전에 사용자에게 물어볼 질문을 만드는 함수. None이면 묻지 않고 실행한다.
    confirm: Callable[[dict], str] | None = None


REGISTRY: dict[str, Skill] = {}
# 비서가 스스로 만든 스킬(data/skills)은 원래 있던 스킬과 모듈 이름이 겹치지 않게 따로 불러온다.
LEARNED_PREFIX = "luon_learned_"


def skill(
    name: str,
    description: str,
    properties: dict | None = None,
    required: list[str] | None = None,
    confirm: Callable[[dict], str] | None = None,
):
    """함수를 비서의 스킬로 등록한다. 함수는 (ctx, **인자) 형태여야 한다."""

    def decorator(func):
        REGISTRY[name] = Skill(name, description, properties or {}, required or [], func, confirm)
        return func

    return decorator


def load_file(path: Path, prefix: str = "jarvis_skill_") -> str | None:
    """스킬 파일 하나를 불러온다. 실패하면 오류 내용을 돌려준다."""
    module_name = prefix + path.stem
    try:
        spec = importlib.util.spec_from_file_location(module_name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
    except Exception as exc:
        traceback.print_exc()
        sys.modules.pop(module_name, None)
        return f"{type(exc).__name__}: {exc}"
    return None


def skill_module(name: str):
    """불러 둔 기본 스킬 파일(skills/<name>.py)의 모듈. 없으면 None."""
    return sys.modules.get("jarvis_skill_" + name)


def load_skills(folder: Path, prefix: str = "jarvis_skill_") -> list[str]:
    """folder 안의 모든 .py 파일을 불러온다. 실패한 파일 이름 목록을 돌려준다."""
    return [
        path.name
        for path in sorted(folder.glob("*.py"))
        if not path.name.startswith("_") and load_file(path, prefix) is not None
    ]


def tool_definitions() -> list[dict]:
    """Claude API에 넘길 도구 목록. 이름순으로 고정해 매번 같은 순서가 되게 한다."""
    return [
        {
            "name": s.name,
            "description": s.description,
            "input_schema": {
                "type": "object",
                "properties": s.properties,
                "required": s.required,
            },
        }
        for s in sorted(REGISTRY.values(), key=lambda s: s.name)
    ]


def run_skill(name: str, args: dict, ctx) -> tuple[Any, bool]:
    """스킬을 실행하고 (결과, 오류 여부)를 돌려준다. 결과는 문자열이나 콘텐츠 블록 목록."""
    entry = REGISTRY.get(name)
    if entry is None:
        return f"'{name}'이라는 스킬은 없습니다.", True
    if not isinstance(args, dict):
        return "입력 형식이 잘못되었습니다.", True
    missing = [key for key in entry.required if key not in args]
    if missing:
        return f"필수 입력이 빠졌습니다: {', '.join(missing)}", True
    unknown = [key for key in args if key not in entry.properties]
    if unknown:
        return f"알 수 없는 입력입니다: {', '.join(unknown)}", True
    try:
        result = entry.func(ctx, **args)
    except Exception as exc:  # 스킬 하나의 실패가 비서 전체를 멈추지 않게 한다.
        return f"실행 중 오류: {type(exc).__name__}: {exc}", True
    if result is None:
        result = "완료했습니다."
    blocks = isinstance(result, list) and result and all(isinstance(item, dict) and "type" in item for item in result)
    if not isinstance(result, str) and not blocks:
        # 스스로 배운 스킬이 숫자나 표를 그대로 돌려주는 경우. 글이 아니면 AI에게 보낼 수 없다.
        try:
            result = json.dumps(result, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            result = str(result)
    return result, False
