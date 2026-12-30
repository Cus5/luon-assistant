"""만들기 스킬: 말로 들은 것을 3D 모델, 보고서, 그림, 웹페이지, 프로그램으로 만들어 화면에 띄운다."""

import html
import json
import re
import subprocess
import sys
from datetime import datetime

from assistant import cad, works
from assistant.skills import skill

TITLE = {"type": "string", "description": "작업물의 이름. 같은 이름으로 다시 만들면 이전 것을 새 내용으로 바꾼다"}


def _byline(ctx, kind: str) -> str:
    return f"{ctx.config.name} · {works.KINDS[kind]} · {datetime.now():%Y년 %m월 %d일 %H:%M}"


def _page(ctx, title: str, kind: str, body: str) -> str:
    page = works.template("page.html")
    page = page.replace("{{TITLE}}", html.escape(title)).replace("{{BYLINE}}", html.escape(_byline(ctx, kind)))
    return page.replace("{{BODY}}", body)


# ---- 3D 모델 ---------------------------------------------------------------


@skill(
    "design_3d",
    "제품이나 물건을 3D 모델로 만들어 화면에 띄우고, 3D 프린터용 STL 파일과 편집용 OBJ 파일로 저장한다. "
    "도형을 조합한 설계도를 넘기면 된다. 실제 물건의 크기를 떠올려 치수를 정하고, 바닥이 z=0에 놓이게 한다. "
    "부품은 색과 이름이 따로 붙는 덩어리이니 몸통, 뚜껑, 손잡이처럼 의미 있는 단위로 나눈다. "
    "밋밋한 상자 하나로 끝내지 말고 실물처럼 보이게 만든다: 모서리는 radius나 round로 둥글리고, 버튼·다이얼·테두리·"
    "스피커 구멍·통풍 홈·받침 발·이음매 같은 세부를 별도 부품이나 파낸 홈으로 넣는다(보통 부품 6~15개). "
    "부품마다 어울리는 색과 재질(material)을 정하면 화면에서 금속은 반짝이고 고무는 무광으로, 유리는 투명하게 보인다. "
    "결과로 전체 크기와 부품별 크기·위치가 돌아오니 의도와 맞는지 확인하고, 다르면 고쳐서 다시 만든다. "
    "이미 만든 모델을 고칠 때는 get_3d_design으로 설계도를 받아, 바꿀 곳만 고친 전체 설계도를 같은 이름으로 다시 낸다.\n"
    + cad.GRAMMAR,
    {
        "title": TITLE,
        "parts": {
            "type": "array",
            "description": "부품 목록",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "부품 이름 (예: 몸통)"},
                    "color": {"type": "string", "description": "#rrggbb 색. 생략하면 자동으로 정한다"},
                    "material": {
                        "type": "string",
                        "enum": list(cad.MATERIALS),
                        "description": "재질. plastic(유광 플라스틱, 기본), matte(무광), metal(금속), rubber(고무), glass(투명)",
                    },
                    "shape": {"type": "object", "description": "위 문법을 따르는 도형"},
                },
                "required": ["name", "shape"],
            },
        },
    },
    ["title", "parts"],
)
def design_3d(ctx, title, parts):
    if isinstance(parts, str):  # 목록을 글로 감싸 보내는 AI도 있다.
        try:
            parts = json.loads(parts)
        except json.JSONDecodeError:
            return "parts는 부품 목록이어야 합니다."
    try:
        built = cad.build_parts(parts)
    except ImportError:
        return "3D 기능에 필요한 부품(manifold3d)이 설치되어 있지 않습니다. 사용자에게 업데이트.bat을 실행해 달라고 안내하세요."
    except cad.DesignError as exc:
        return f"설계도에 문제가 있어 만들지 못했습니다. 고쳐서 다시 내세요. {exc}"
    summary = cad.summarize(built)
    view = {"title": title, **summary, **cad.viewer_data(built)}
    page = works.template("viewer.html").replace("{{TITLE}}", html.escape(title))
    page = page.replace("{{DATA}}", works.embed_json(view))
    meta = works.save(
        ctx.config.data_path,
        title,
        "3d",
        {
            "index.html": page,
            "model.stl": cad.stl_bytes(built),
            "model.obj": cad.obj_text(built),
            "design.json": json.dumps({"title": title, "parts": parts}, ensure_ascii=False, indent=1),
        },
        "index.html",
        note="가로 {:g} × 세로 {:g} × 높이 {:g} mm".format(*summary["size_mm"]),
    )
    shown = works.present(ctx, meta)
    return json.dumps({"결과": f"3D 모델을 만들어 저장했습니다. {shown}", **summary}, ensure_ascii=False)


@skill(
    "get_3d_design",
    "전에 만든 3D 모델의 설계도를 가져온다. 모델을 고쳐 달라는 요청을 받으면 먼저 이것으로 현재 설계를 확인한다.",
    {"title": {"type": "string", "description": "모델 이름 (일부만 말해도 찾는다)"}},
    ["title"],
)
def get_3d_design(ctx, title):
    meta = works.find(ctx.config.data_path, title, "3d")
    if meta is None:
        return f"'{title}'이라는 3D 모델을 찾지 못했습니다. list_works로 이름을 확인하세요."
    return (works.folder_of(ctx.config.data_path, meta) / "design.json").read_text(encoding="utf-8")


# ---- 보고서와 그림 ---------------------------------------------------------


@skill(
    "write_report",
    "조사한 내용이나 정리한 생각을 읽기 좋은 문서로 만들어 화면에 띄운다. 시장 조사, 제품 기획서, 비교표, "
    "공부 정리처럼 말로 듣기에는 긴 내용에 쓴다. 조사가 필요한 주제면 먼저 검색으로 사실을 확인하고, "
    "확인한 출처를 문서 끝에 적는다. 문서를 띄운 뒤 말로는 핵심 두세 문장만 전한다.",
    {
        "title": TITLE,
        "markdown": {"type": "string", "description": "문서 본문. 마크다운(제목 ##, 목록, 표, 굵게)을 쓴다. 맨 위 제목은 따로 붙으니 넣지 않는다"},
    },
    ["title", "markdown"],
)
def write_report(ctx, title, markdown):
    try:
        import markdown as markdown_lib
    except ImportError:
        return "문서 기능에 필요한 부품(markdown)이 설치되어 있지 않습니다. 사용자에게 업데이트.bat을 실행해 달라고 안내하세요."
    converter = markdown_lib.Markdown(extensions=["tables", "fenced_code", "sane_lists"])
    # 본문에 섞인 HTML 태그는 태그로 쓰지 않고 글자 그대로 보여 준다. 검색해 온 글이 문서를 바꿔 놓지 못하게 한다.
    converter.preprocessors.deregister("html_block")
    converter.inlinePatterns.deregister("html")
    body = converter.convert(markdown)
    meta = works.save(
        ctx.config.data_path,
        title,
        "report",
        {"index.html": _page(ctx, title, "report", body), "report.md": f"# {title}\n\n{markdown}\n"},
        "index.html",
    )
    return f"문서를 저장했습니다. {works.present(ctx, meta)}"


@skill(
    "draw_diagram",
    "구조도, 흐름도, 조립 순서, 화면 배치, 간단한 도면 같은 그림을 그려 화면에 띄운다. 그림은 SVG로 직접 그린다. "
    "밝은 바탕 위에 그려지니 선과 글자는 어두운 색을 쓰고, 글자는 한국어로 넣으며 도형과 겹치지 않게 자리를 잡는다.",
    {
        "title": TITLE,
        "svg": {"type": "string", "description": "<svg viewBox=\"...\" xmlns=\"http://www.w3.org/2000/svg\">로 시작하는 완전한 SVG"},
        "caption": {"type": "string", "description": "그림 아래에 붙일 한두 문장의 설명"},
    },
    ["title", "svg"],
)
def draw_diagram(ctx, title, svg, caption=""):
    match = re.search(r"<svg\b.*</svg>", svg, flags=re.DOTALL | re.IGNORECASE)
    if not match:
        return "그림은 <svg ...>로 시작해 </svg>로 끝나야 합니다. 고쳐서 다시 내세요."
    picture = match.group(0)
    body = f"<figure>{picture}<figcaption>{html.escape(caption)}</figcaption></figure>"
    meta = works.save(
        ctx.config.data_path,
        title,
        "diagram",
        {"index.html": _page(ctx, title, "diagram", body), "diagram.svg": picture},
        "index.html",
        note=caption,
    )
    return f"그림을 저장했습니다. {works.present(ctx, meta)}"


# ---- 웹페이지와 프로그램 ---------------------------------------------------


@skill(
    "make_webpage",
    "브라우저에서 바로 쓰는 웹페이지나 간단한 웹 앱(계산기, 타이머, 게임, 소개 페이지 등)을 만들어 띄운다. "
    "HTML 파일 하나에 CSS와 자바스크립트를 모두 넣고, 인터넷에서 다른 파일을 불러오지 않게 만든다.",
    {
        "title": TITLE,
        "html": {"type": "string", "description": "<!DOCTYPE html>로 시작하는 완전한 HTML 문서"},
    },
    ["title", "html"],
)
def make_webpage(ctx, title, html):  # noqa: A002
    if "<html" not in html.lower():
        return "완전한 HTML 문서(<!DOCTYPE html><html>...)를 내야 합니다."
    meta = works.save(ctx.config.data_path, title, "webpage", {"index.html": html}, "index.html")
    return f"웹페이지를 저장했습니다. {works.present(ctx, meta)}"


@skill(
    "make_program",
    "파이썬 프로그램을 만들어 저장한다. 저장만 하고 실행하지는 않으니, 이어서 run_program으로 실행해 결과를 확인한다. "
    "파이썬 기본 기능과 numpy만 쓰고, 키보드 입력(input)을 기다리지 않게 만든다. 창이 필요하면 tkinter를 쓴다. "
    "브라우저에서 돌아가도 되는 것은 이것 대신 make_webpage가 낫다.",
    {
        "title": TITLE,
        "code": {"type": "string", "description": "프로그램 전체 코드 (파이썬)"},
        "summary": {"type": "string", "description": "이 프로그램이 하는 일을 한 문장으로"},
    },
    ["title", "code", "summary"],
)
def make_program(ctx, title, code, summary):
    try:
        compile(code, "main.py", "exec")
    except SyntaxError as exc:
        return f"코드에 문법 오류가 있어 저장하지 않았습니다. {exc.lineno}번째 줄: {exc.msg}"
    meta = works.save(ctx.config.data_path, title, "program", {"main.py": code}, "main.py", note=summary)
    ctx.produced.append(meta["slug"])
    return "프로그램을 저장했습니다. 아직 실행하지는 않았습니다."


RUN_SECONDS = 20


@skill(
    "run_program",
    "make_program으로 만든 프로그램을 사용자의 컴퓨터에서 실행하고 출력된 글을 가져온다. "
    f"{RUN_SECONDS}초 안에 끝나지 않으면(창을 띄우는 프로그램 등) 켜 둔 채로 돌아온다.",
    {"title": {"type": "string", "description": "프로그램 이름"}},
    ["title"],
    confirm=lambda args: f"{args.get('title', '이')} 프로그램을 이 컴퓨터에서 실행할까요?",
)
def run_program(ctx, title):
    meta = works.find(ctx.config.data_path, title, "program")
    if meta is None:
        return f"'{title}'이라는 프로그램을 찾지 못했습니다."
    folder = works.folder_of(ctx.config.data_path, meta)
    log = folder / "output.txt"
    with log.open("wb") as out:
        process = subprocess.Popen(  # noqa: S603
            [sys.executable, "-X", "utf8", "main.py"],
            cwd=folder,
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
        try:
            code = process.wait(timeout=RUN_SECONDS)
        except subprocess.TimeoutExpired:
            code = None
    output = log.read_text(encoding="utf-8", errors="replace").strip()[-3000:] or "(출력 없음)"
    if code is None:
        return f"{RUN_SECONDS}초가 지나도 끝나지 않아 켜 둔 채로 두었습니다. 지금까지의 출력:\n{output}"
    state = "정상 종료" if code == 0 else f"오류로 종료 (코드 {code})"
    return f"{state}. 출력:\n{output}"


# ---- 작업물 다시 보기 ------------------------------------------------------


@skill(
    "list_works",
    "지금까지 만든 작업물(3D 모델, 보고서, 그림, 웹페이지, 프로그램, 발표 자료)의 목록을 최근 것부터 본다.",
)
def list_works(ctx):
    found = works.all_works(ctx.config.data_path)
    if not found:
        return "아직 만든 작업물이 없습니다."
    return "\n".join(
        f"- {m['title']} ({works.KINDS.get(m['kind'], m['kind'])}, {m['updated'][:10]}) {m.get('note', '')}".rstrip()
        for m in found[:30]
    )


@skill(
    "open_work",
    "전에 만든 작업물을 다시 화면에 띄우거나, 그 파일이 든 폴더를 연다. "
    "3D 프린터에 넣을 STL 파일을 찾을 때는 폴더를 열어 주면 된다.",
    {
        "title": {"type": "string", "description": "작업물 이름 (일부만 말해도 찾는다)"},
        "target": {"type": "string", "enum": ["view", "folder"], "description": "view: 화면에 띄우기(기본), folder: 파일이 든 폴더 열기"},
    },
    ["title"],
)
def open_work(ctx, title, target="view"):
    meta = works.find(ctx.config.data_path, title)
    if meta is None:
        return f"'{title}'이라는 작업물을 찾지 못했습니다. list_works로 이름을 확인하세요."
    if target == "folder":
        if ctx.origin != "local":
            return "폴더는 컴퓨터 앞에서만 열 수 있습니다. 휴대폰에서는 작업물 목록에서 파일을 내려받을 수 있습니다."
        works.open_path(works.folder_of(ctx.config.data_path, meta))
        return f"'{meta['title']}'의 폴더를 열었습니다."
    return f"'{meta['title']}'을(를) 찾았습니다. {works.present(ctx, meta)}"
