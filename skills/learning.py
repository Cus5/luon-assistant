"""스스로 배우기: 없는 능력이 필요해지면 루온이 그 능력(스킬)의 코드를 직접 써서 설치한다.

배운 스킬은 data/skills 폴더에 파이썬 파일로 남아, 다음에 켤 때부터는 처음부터 가진 능력처럼 쓰인다.
코드는 사용자의 컴퓨터에서 그대로 실행되므로, 설치하기 전에 반드시 사용자에게 묻는다.
"""

import ast
import re
import shutil
from datetime import datetime

from assistant import skills as registry
from assistant.skills import skill

GUIDE = """\
코드는 이런 꼴의 파이썬 파일이다:

from assistant.skills import skill

@skill(
    "영어_소문자_이름",
    "언제 이 스킬을 쓰는지와 무엇을 돌려주는지에 대한 설명",
    {"입력이름": {"type": "string", "description": "입력 설명"}},
    ["입력이름"],
)
def 함수이름(ctx, 입력이름):
    ...
    return "결과를 설명하는 글"

파이썬 기본 기능과 이미 설치된 것(numpy, pillow, urllib)만 쓴다. 실패하면 예외를 그대로 던지면 된다. \
파일을 지우거나 덮어쓰는 것처럼 되돌리기 어려운 일을 하는 스킬은 @skill에 \
confirm=lambda args: "물어볼 말" 을 넣어 실행 전에 사용자에게 묻게 한다."""


def learned_dir(ctx):
    folder = ctx.config.data_path / "skills"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def declared_names(code: str) -> list[str]:
    """코드가 @skill로 등록하려는 스킬 이름들."""
    names = []
    for node in ast.walk(ast.parse(code)):
        if not isinstance(node, ast.FunctionDef):
            continue
        for decorator in node.decorator_list:
            if (
                isinstance(decorator, ast.Call)
                and getattr(decorator.func, "id", getattr(decorator.func, "attr", "")) == "skill"
                and decorator.args
                and isinstance(decorator.args[0], ast.Constant)
                and isinstance(decorator.args[0].value, str)
            ):
                names.append(decorator.args[0].value)
    return names


def check(ctx, name: str, code: str) -> str | None:
    """설치해도 되는 코드인지 실행하지 않고 살핀다. 문제가 있으면 그 이유를 돌려준다."""
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,39}", name):
        return "name은 영어 소문자로 시작하는 3~40자의 소문자, 숫자, 밑줄이어야 합니다."
    try:
        names = declared_names(code)
    except SyntaxError as exc:
        return f"코드에 문법 오류가 있습니다. {exc.lineno}번째 줄: {exc.msg}"
    if names != [name]:
        return f"코드는 @skill(\"{name}\", ...)로 스킬을 정확히 하나 등록해야 합니다. 지금 등록하는 이름: {names or '없음'}"
    if name in registry.REGISTRY and not (learned_dir(ctx) / f"{name}.py").exists():
        return f"'{name}'은 원래 있던 스킬의 이름이라 쓸 수 없습니다. 다른 이름을 고르세요."
    return None


@skill(
    "learn_skill",
    "지금 가진 스킬로는 할 수 없지만 파이썬 코드로는 할 수 있는 일을 요청받았을 때, 그 일을 하는 새 스킬을 직접 만들어 "
    "설치한다. 한 번 쓰고 말 일이 아니라 앞으로도 쓸 만한 능력일 때 쓴다. 설치 전에 사용자에게 허락을 구하는 질문이 "
    "자동으로 나가고, 허락하면 바로 설치된다. 이번 실행에서는 use_learned_skill로 불러 쓰고, 다음에 켤 때부터는 "
    "다른 스킬처럼 바로 쓸 수 있다. 설치한 뒤에는 한 번 불러 보아 제대로 되는지 확인하고, 안 되면 같은 이름으로 고쳐서 다시 낸다.\n"
    + GUIDE,
    {
        "name": {"type": "string", "description": "스킬 이름. 영어 소문자와 밑줄 (예: convert_currency)"},
        "summary": {"type": "string", "description": "사용자에게 허락을 구할 때 읽어 줄, 이 능력에 대한 쉬운 한 문장 (예: 환율을 계산하는 능력)"},
        "code": {"type": "string", "description": "스킬 파일 전체 코드"},
    },
    ["name", "summary", "code"],
)
def learn_skill(ctx, name, summary, code):
    problem = check(ctx, name, code)
    if problem:
        return f"설치하지 않았습니다. {problem}"
    if not ctx.confirm(f"새 능력을 만들었습니다. {summary}. 설치할까요?"):
        return "사용자가 허락하지 않아 설치하지 않았습니다."
    path = learned_dir(ctx) / f"{name}.py"
    backup = path.read_text(encoding="utf-8") if path.exists() else None
    previous = registry.REGISTRY.get(name)
    path.write_text(code, encoding="utf-8", newline="\n")
    error = registry.load_file(path, registry.LEARNED_PREFIX)
    if error or name not in registry.REGISTRY:
        # 불러오다 실패한 코드는 남겨 두지 않는다. 고치기 전의 것이 있었으면 그것으로 되돌린다.
        if backup is None:
            path.unlink()
            registry.REGISTRY.pop(name, None)
        else:
            path.write_text(backup, encoding="utf-8", newline="\n")
            registry.REGISTRY[name] = previous
        return f"설치하다 오류가 나서 되돌렸습니다. 고쳐서 다시 내세요. {error or '스킬이 등록되지 않았습니다.'}"
    ctx.memory.remember(f"새 능력 '{name}'을 배웠다: {summary}")
    return f"'{name}' 스킬을 설치했습니다. 지금은 use_learned_skill로 부를 수 있습니다."


@skill(
    "use_learned_skill",
    "learn_skill로 배운 스킬을 실행한다. 이번 실행 중에 새로 배운 스킬은 이것으로만 부를 수 있다.",
    {
        "name": {"type": "string", "description": "배운 스킬의 이름"},
        "arguments": {"type": "object", "description": "그 스킬에 넘길 입력"},
    },
    ["name"],
)
def use_learned_skill(ctx, name, arguments=None):
    if not (learned_dir(ctx) / f"{name}.py").exists() or name not in registry.REGISTRY:
        return f"'{name}'은 배운 스킬이 아닙니다. list_learned_skills로 이름을 확인하세요."
    arguments = arguments or {}
    entry = registry.REGISTRY[name]
    if entry.confirm is not None and not ctx.confirm(entry.confirm(arguments)):
        return "사용자가 허락하지 않아 실행하지 않았습니다."
    result, is_error = registry.run_skill(name, arguments, ctx)
    return f"실패: {result}" if is_error else result


@skill("list_learned_skills", "learn_skill로 배운 스킬들의 이름과 설명을 본다.")
def list_learned_skills(ctx):
    names = sorted(p.stem for p in learned_dir(ctx).glob("*.py"))
    if not names:
        return "아직 배운 스킬이 없습니다."
    lines = []
    for name in names:
        entry = registry.REGISTRY.get(name)
        lines.append(f"- {name}: {entry.description if entry else '(불러오지 못함)'}")
    return "\n".join(lines)


@skill(
    "forget_skill",
    "배운 스킬을 없앤다. 사용자가 그 능력을 지워 달라고 할 때만 쓴다. 코드는 data/skills/removed 폴더에 보관된다.",
    {"name": {"type": "string", "description": "없앨 스킬의 이름"}},
    ["name"],
)
def forget_skill(ctx, name):
    path = learned_dir(ctx) / f"{name}.py"
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or not path.exists():
        return f"'{name}'은 배운 스킬이 아닙니다."
    removed = learned_dir(ctx) / "removed"
    removed.mkdir(exist_ok=True)
    shutil.move(str(path), str(removed / f"{name}-{datetime.now():%Y%m%d-%H%M%S}.py"))
    registry.REGISTRY.pop(name, None)
    return f"'{name}' 스킬을 없앴습니다."
