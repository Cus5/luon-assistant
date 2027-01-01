"""만들기, 스스로 배우기, 휴대폰 창구에 대한 검사. 인터넷과 실제 AI 없이 돈다."""

import http.client
import json
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from assistant import cad, remote as remote_module, works  # noqa: E402
from assistant import skills as registry  # noqa: E402
from assistant.config import Config  # noqa: E402
from assistant.context import Context  # noqa: E402
from assistant.memory import Memory  # noqa: E402
from assistant.switchboard import REMOTE_NOTE, Switchboard  # noqa: E402

learning = sys.modules["jarvis_skill_learning"]

CUP = [
    {
        "name": "몸통",
        "shape": {
            "type": "difference",
            "children": [
                {"type": "cylinder", "radius": 40, "height": 90, "move": [0, 0, 45]},
                {"type": "cylinder", "radius": 36, "height": 90, "move": [0, 0, 49]},
            ],
        },
    },
    {"name": "받침", "color": "#ffb347", "shape": {"type": "box", "size": [100, 100, 4], "radius": 10, "move": [0, 0, -2]}},
]


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    config = Config(data_dir=str(tmp_path))
    context = Context(config, Memory(tmp_path))
    context.opened = []
    monkeypatch.setattr(works, "open_path", lambda path: context.opened.append(Path(path)))
    return context


def call(ctx, skill_name, /, **args):
    result, is_error = registry.run_skill(skill_name, args, ctx)
    assert not is_error, result
    return result


# ---- 3D 설계 ---------------------------------------------------------------


def test_box_has_exact_size_volume_and_twelve_edges():
    (part,) = cad.build_parts([{"name": "상자", "shape": {"type": "box", "size": [10, 20, 30], "move": [5, 0, 15]}}])
    summary = cad.summarize([part])
    assert summary["size_mm"] == [10.0, 20.0, 30.0] and summary["lowest_z_mm"] == 0.0
    assert summary["parts"][0]["volume_cm3"] == 6.0 and summary["parts"][0]["center_mm"] == [5.0, 0.0, 15.0]
    vertices, triangles = cad.mesh_arrays(part.solid)
    assert len(cad.sharp_edges(vertices, triangles)) == 12  # 대각선은 빼고 진짜 모서리만


def test_every_shape_builds_and_exports():
    shapes = [
        {"type": "box", "size": [40, 30, 20], "radius": 5},
        {"type": "box", "size": [40, 30, 20], "radius": 50, "round_all": True},  # 너무 큰 둥글기는 알아서 줄인다
        {"type": "cylinder", "radius": 10, "height": 20, "radius_top": 0},
        {"type": "tube", "radius": 10, "inner_radius": 8, "height": 50},
        {"type": "sphere", "radius": 10, "scale": [1, 1, 0.5]},
        {"type": "torus", "major_radius": 20, "minor_radius": 4, "rotate": [90, 0, 0]},
        {"type": "prism", "points": [[0, 0], [30, 0], [0, 30]], "height": 10},
        {"type": "revolve", "points": [[0, 0], [20, 0], [22, 40], [8, 60], [0, 60]]},
        {"type": "hull", "children": [{"type": "sphere", "radius": 10}, {"type": "sphere", "radius": 5, "move": [40, 0, 0]}]},
        {"type": "intersection", "children": [{"type": "sphere", "radius": 10}, {"type": "box", "size": [30, 30, 8]}]},
        {"type": "union", "children": [{"type": "sphere", "radius": 10}, {"type": "box", "size": [30, 4, 4]}]},
    ]
    parts = cad.build_parts([{"name": f"도형{i}", "shape": s} for i, s in enumerate(shapes)])
    assert all(p.solid.volume() > 0 for p in parts)
    stl = cad.stl_bytes(parts)
    count = int.from_bytes(stl[80:84], "little")
    assert count > 100 and len(stl) == 84 + 50 * count
    obj = cad.obj_text(parts)
    assert obj.count("\no part") == len(shapes) and "\nf " in obj
    view = cad.viewer_data(parts)
    assert all(len(p["indices"]) % 3 == 0 and len(p["edges"]) % 2 == 0 and p["color"].startswith("#") for p in view["parts"])
    assert view["parts"][0]["edges"] and not view["parts"][4]["edges"]  # 상자에는 모서리가 있고 공에는 없다


@pytest.mark.parametrize(
    "parts, expected",
    [
        ([], "하나 이상"),
        ([{"name": "x"}], "'name'과 'shape'"),
        ([{"name": "x", "shape": {"type": "cone"}}], "알 수 없는 도형 'cone'"),
        ([{"name": "x", "shape": {"type": "box", "size": [1, 2]}}], "숫자 3개"),
        ([{"name": "x", "shape": {"type": "cylinder", "radius": -3, "height": 5}}], "'radius'"),
        ([{"name": "x", "shape": {"type": "sphere", "radius": True}}], "숫자여야"),
        ([{"name": "x", "shape": {"type": "sphere", "radius": 1e9}}], "이하여야"),
        ([{"name": "x", "shape": {"type": "tube", "radius": 5, "inner_radius": 6, "height": 5}}], "inner_radius"),
        ([{"name": "x", "shape": {"type": "prism", "points": [[0, 0], [1, 1], [2, 2]], "height": 5}}], "다각형"),
        ([{"name": "x", "shape": {"type": "revolve", "points": [[-1, 0], [5, 0], [5, 5]]}}], "0 이상"),
        ([{"name": "x", "shape": {"type": "union", "children": []}}], "children"),
        ([{"name": "x", "shape": {"type": "box", "size": [5, 5, 5], "scale": [1, 0, 1]}}], "scale"),
        (
            [{"name": "x", "shape": {"type": "difference", "children": [{"type": "sphere", "radius": 5}, {"type": "sphere", "radius": 9}]}}],
            "빈 도형",
        ),
    ],
)
def test_bad_designs_say_what_is_wrong(parts, expected):
    with pytest.raises(cad.DesignError, match=expected):
        cad.build_parts(parts)


def test_round_shapes_are_smooth_enough_to_look_curved():
    small, big = cad.build_parts([{"name": "작은 것", "shape": {"type": "cylinder", "radius": 3, "height": 5}}])[0], None
    big = cad.build_parts([{"name": "큰 것", "shape": {"type": "cylinder", "radius": 40, "height": 5}}])[0]
    # 큰 원일수록 더 잘게 나눈다. 반지름 40짜리 원기둥의 옆면은 90조각 이상이다.
    assert big.solid.num_tri() > small.solid.num_tri()
    assert big.solid.num_tri() >= 4 * 90


def test_cylinder_edges_can_be_rounded():
    sharp = cad.build_parts([{"name": "a", "shape": {"type": "cylinder", "radius": 10, "height": 8}}])[0]
    soft = cad.build_parts([{"name": "a", "shape": {"type": "cylinder", "radius": 10, "height": 8, "round": 2}}])[0]
    assert cad.summarize([soft])["size_mm"] == cad.summarize([sharp])["size_mm"] == [20.0, 20.0, 8.0]
    assert soft.solid.volume() < sharp.solid.volume()


def test_pipe_follows_its_points():
    points = [[0, 0, 0], [0, 0, 30], [20, 0, 50], [40, 0, 30], [40, 0, 0]]
    curved = cad.build_parts([{"name": "손잡이", "shape": {"type": "pipe", "points": points, "radius": 3}}])[0]
    straight = cad.build_parts(
        [{"name": "손잡이", "shape": {"type": "pipe", "points": points, "radius": 3, "smooth": False}}]
    )[0]
    assert cad.summarize([straight])["size_mm"] == [46.0, 6.0, 56.0]
    # 곡선은 점들을 모두 지나므로 크기가 거의 같고, 한 덩어리로 이어진다.
    size = cad.summarize([curved])["size_mm"]
    assert abs(size[0] - 46) < 4 and size[1] == 6.0 and abs(size[2] - 56) < 4
    assert curved.solid.volume() > 0 and len(curved.solid.decompose()) == 1
    with pytest.raises(cad.DesignError, match="점 2개 이상"):
        cad.build_parts([{"name": "x", "shape": {"type": "pipe", "points": [[0, 0, 0]], "radius": 3}}])


def test_repeat_lines_up_and_circles_around():
    ball = {"type": "sphere", "radius": 2}
    row = cad.build_parts([{"name": "줄", "shape": {"type": "repeat", "child": ball, "count": 4, "step": [10, 0, 0]}}])
    assert cad.summarize(row)["size_mm"] == [34.0, 4.0, 4.0]
    ring = cad.build_parts(
        [{"name": "원", "shape": {"type": "repeat", "child": {**ball, "move": [20, 0, 0]}, "count": 6, "around_z": 360}}]
    )
    assert len(ring[0].solid.decompose()) == 6  # 한 바퀴를 돌 때 처음과 끝이 겹치지 않는다
    assert cad.summarize(ring)["size_mm"][0] == 44.0
    for wrong in ({"count": 3}, {"count": 3, "step": [1, 0, 0], "around_z": 90}, {"count": 0, "step": [1, 0, 0]}):
        with pytest.raises(cad.DesignError):
            cad.build_parts([{"name": "x", "shape": {"type": "repeat", "child": ball, **wrong}}])


def test_repeat_counts_toward_the_size_limit():
    # 되풀이 안의 되풀이는 곱해서 센다: 30 × 30 = 900개는 한도(600개)를 넘는다.
    ball = {"type": "sphere", "radius": 1}
    inner = {"type": "repeat", "child": ball, "count": 30, "step": [3, 0, 0]}
    with pytest.raises(cad.DesignError, match="너무 많습니다"):
        cad.build_parts([{"name": "x", "shape": {"type": "repeat", "child": inner, "count": 30, "step": [0, 3, 0]}}])
    cad.build_parts([{"name": "x", "shape": {"type": "repeat", "child": ball, "count": 200, "step": [3, 0, 0]}}])


def test_parts_carry_material_to_the_viewer():
    built = cad.build_parts(
        [
            {"name": "테두리", "material": "metal", "shape": {"type": "tube", "radius": 10, "inner_radius": 8, "height": 3}},
            {"name": "몸통", "material": "이상한 재질", "shape": {"type": "box", "size": [10, 10, 10]}},
        ]
    )
    view = cad.viewer_data(built)["parts"]
    assert [p["material"] for p in view] == ["metal", "plastic"]
    assert view[0]["size_mm"] == [20.0, 20.0, 3.0]
    assert cad.summarize(built)["volume_cm3"] > 0


def test_design_depth_and_count_are_limited():
    deep = {"type": "sphere", "radius": 1}
    for _ in range(cad.MAX_DEPTH + 2):
        deep = {"type": "union", "children": [deep]}
    with pytest.raises(cad.DesignError, match="깊게"):
        cad.build_parts([{"name": "x", "shape": deep}])
    many = {"type": "union", "children": [{"type": "sphere", "radius": 1}] * (cad.MAX_NODES + 1)}
    with pytest.raises(cad.DesignError, match="너무 많습니다"):
        cad.build_parts([{"name": "x", "shape": many}])


# ---- 작업물 보관 -----------------------------------------------------------


def test_slug_is_a_safe_folder_name():
    assert works.slugify("블루투스 스피커 v2") == "블루투스-스피커-v2"
    assert works.slugify("../../etc/passwd") == "etc-passwd"
    assert works.slugify("  ///  ") == "작업물"
    assert works.slugify("CON") == "작업물-CON"
    assert len(works.slugify("가" * 100)) == 40


def test_saving_twice_replaces_and_keeps_first_date(tmp_path):
    first = works.save(tmp_path, "머그컵", "3d", {"index.html": "하나"}, "index.html")
    time.sleep(0.01)
    second = works.save(tmp_path, "머그컵", "3d", {"index.html": "둘"}, "index.html", note="고침")
    assert first["slug"] == second["slug"] and second["created"] == first["created"]
    assert (works.works_dir(tmp_path) / "머그컵" / "index.html").read_text(encoding="utf-8") == "둘"
    works.save(tmp_path, "시장 조사", "report", {"index.html": "x"}, "index.html")
    assert [m["title"] for m in works.all_works(tmp_path)][0] == "시장 조사"
    assert works.find(tmp_path, "머그")["title"] == "머그컵"
    assert works.find(tmp_path, "머그", "report") is None and works.find(tmp_path, "없는 것") is None


# ---- 만들기 스킬 -----------------------------------------------------------


def test_design_3d_saves_viewer_and_print_files(ctx):
    result = json.loads(call(ctx, "design_3d", title="머그컵", parts=CUP))
    assert result["size_mm"] == [100.0, 100.0, 94.0] and "컴퓨터 화면" in result["결과"]
    folder = works.works_dir(ctx.config.data_path) / "머그컵"
    assert ctx.opened == [folder / "index.html"] and ctx.produced == ["머그컵"]
    page = (folder / "index.html").read_text(encoding="utf-8")
    assert "{{" not in page and '"title":"머그컵"' in page
    assert (folder / "model.stl").stat().st_size > 1000 and (folder / "model.obj").read_text().startswith("# Luon")
    design = json.loads(call(ctx, "get_3d_design", title="머그"))
    assert design["parts"] == CUP
    assert "가로 100 × 세로 100 × 높이 94 mm" in call(ctx, "list_works")


def test_design_3d_reports_mistakes_without_saving(ctx):
    result = call(ctx, "design_3d", title="이상한 것", parts=[{"name": "x", "shape": {"type": "blob"}}])
    assert "알 수 없는 도형" in result and not works.all_works(ctx.config.data_path) and not ctx.opened
    assert "찾지 못했습니다" in call(ctx, "get_3d_design", title="이상한 것")


def test_title_cannot_break_out_of_the_page(ctx):
    call(ctx, "design_3d", title="</script><script>alert(1)</script>", parts=CUP)
    page = (works.works_dir(ctx.config.data_path) / "script-script-alert-1-script" / "index.html").read_text(encoding="utf-8")
    assert "<script>alert(1)" not in page


def test_from_the_phone_nothing_opens_on_the_pc(ctx):
    ctx.origin = "remote"
    assert "휴대폰" in call(ctx, "design_3d", title="머그컵", parts=json.dumps(CUP))
    assert ctx.opened == [] and ctx.produced == ["머그컵"]
    assert "컴퓨터 앞에서만" in call(ctx, "open_work", title="머그컵", target="folder")


def test_report_and_diagram_pages_block_scripts(ctx):
    text = "## 요약\n\n| 회사 | 점유율 |\n|---|---|\n| 가 | 30% |\n\n<script>alert(1)</script>\n\n글 <img src=x onerror=alert(1)> 끝\n"
    call(ctx, "write_report", title="시장 조사", markdown=text)
    report = (works.works_dir(ctx.config.data_path) / "시장-조사" / "index.html").read_text(encoding="utf-8")
    assert "default-src 'none'" in report and "<table>" in report and "<h2>요약</h2>" in report
    assert "<script>alert" not in report and "<img" not in report and "&lt;script&gt;" in report
    assert "<svg" in call(ctx, "draw_diagram", title="구조도", svg="그림 없음")
    svg = '설명 <svg viewBox="0 0 10 10" xmlns="http://www.w3.org/2000/svg"><rect width="5" height="5"/></svg> 끝'
    call(ctx, "draw_diagram", title="구조도", svg=svg, caption="<b>설명</b>")
    diagram = (works.works_dir(ctx.config.data_path) / "구조도" / "index.html").read_text(encoding="utf-8")
    assert "default-src 'none'" in diagram and "<rect" in diagram and "&lt;b&gt;설명" in diagram
    assert len(ctx.opened) == 2


def test_program_is_checked_saved_and_run_only_after_asking(ctx):
    assert "문법 오류" in call(ctx, "make_program", title="구구단", code="def f(:\n", summary="x")
    assert "실행하지는 않았습니다" in call(ctx, "make_program", title="구구단", code="print('7 x 3 =', 7 * 3)\n", summary="7단")
    assert registry.REGISTRY["run_program"].confirm({"title": "구구단"}) == "구구단 프로그램을 이 컴퓨터에서 실행할까요?"
    assert "정상 종료" in call(ctx, "run_program", title="구구단") and "7 x 3 = 21" in call(ctx, "run_program", title="구구단")
    call(ctx, "make_program", title="구구단", code="raise SystemExit(3)\n", summary="실패")
    assert "코드 3" in call(ctx, "run_program", title="구구단")
    assert "완전한 HTML" in call(ctx, "make_webpage", title="계산기", html="<p>조각</p>")
    call(ctx, "make_webpage", title="계산기", html="<!DOCTYPE html><html><body>계산기</body></html>")
    assert works.find(ctx.config.data_path, "계산기")["kind"] == "webpage"


# ---- 스스로 배우기 ---------------------------------------------------------

DOUBLE = '''from assistant.skills import skill

@skill("double_number", "수를 두 배로 만든다.", {"n": {"type": "number"}}, ["n"])
def double_number(ctx, n):
    return f"{n * 2}"
'''


@pytest.fixture
def learner(ctx):
    ctx.questions, ctx.answer = [], True
    ctx.confirm = lambda question: ctx.questions.append(question) or ctx.answer
    yield ctx
    for name in ("double_number", "careful_delete"):
        registry.REGISTRY.pop(name, None)


def test_bad_skill_code_is_refused_before_asking(learner):
    cases = [
        ("Bad Name", DOUBLE, "소문자"),
        ("double_number", "def broken(:\n", "문법 오류"),
        ("triple_number", DOUBLE, "정확히 하나"),
        ("double_number", "print('hi')\n", "정확히 하나"),
        ("get_weather", DOUBLE.replace("double_number", "get_weather"), "원래 있던 스킬"),
    ]
    for name, code, expected in cases:
        assert expected in call(learner, "learn_skill", name=name, summary="x", code=code)
    assert learner.questions == [] and not list(learning.learned_dir(learner).glob("*.py"))


def test_skill_is_installed_only_when_the_user_agrees(learner):
    learner.answer = False
    assert "허락하지 않아" in call(learner, "learn_skill", name="double_number", summary="수를 두 배로 만드는 능력", code=DOUBLE)
    assert learner.questions == ["새 능력을 만들었습니다. 수를 두 배로 만드는 능력. 설치할까요?"]
    assert "double_number" not in registry.REGISTRY
    assert "배운 스킬이 아닙니다" in call(learner, "use_learned_skill", name="double_number", arguments={"n": 4})

    learner.answer = True
    assert "설치했습니다" in call(learner, "learn_skill", name="double_number", summary="수를 두 배로 만드는 능력", code=DOUBLE)
    assert call(learner, "use_learned_skill", name="double_number", arguments={"n": 4}) == "8"
    assert "실패" in call(learner, "use_learned_skill", name="double_number", arguments={"x": 1})
    assert "double_number: 수를 두 배로" in call(learner, "list_learned_skills")
    assert any("double_number" in item["fact"] for item in learner.memory.facts)
    # 원래 있던 스킬은 이 길로 부를 수 없다.
    assert "배운 스킬이 아닙니다" in call(learner, "use_learned_skill", name="power_off", arguments={})


def test_broken_update_keeps_the_working_version(learner):
    call(learner, "learn_skill", name="double_number", summary="두 배", code=DOUBLE)
    crashing = "raise RuntimeError('boom')\n" + DOUBLE
    assert "되돌렸습니다" in call(learner, "learn_skill", name="double_number", summary="두 배", code=crashing)
    assert (learning.learned_dir(learner) / "double_number.py").read_text(encoding="utf-8") == DOUBLE
    assert call(learner, "use_learned_skill", name="double_number", arguments={"n": 5}) == "10"
    registry.REGISTRY.pop("double_number")
    assert "되돌렸습니다" in call(learner, "learn_skill", name="careful_delete", summary="x", code="import no_such_module\n" + DOUBLE.replace("double_number", "careful_delete"))
    assert not (learning.learned_dir(learner) / "careful_delete.py").exists()


def test_learned_skills_load_at_startup_ask_when_dangerous_and_can_be_forgotten(learner):
    code = DOUBLE.replace("double_number", "careful_delete").replace(
        '["n"])', '["n"], confirm=lambda args: f"{args[\'n\']}번을 지울까요?")'
    )
    (learning.learned_dir(learner) / "careful_delete.py").write_text(code, encoding="utf-8")
    assert registry.load_skills(learning.learned_dir(learner), registry.LEARNED_PREFIX) == []
    assert "careful_delete" in {tool["name"] for tool in registry.tool_definitions()}
    learner.answer = False
    assert "허락하지 않아" in call(learner, "use_learned_skill", name="careful_delete", arguments={"n": 3})
    assert learner.questions == ["3번을 지울까요?"]
    assert "없앴습니다" in call(learner, "forget_skill", name="careful_delete")
    assert "careful_delete" not in registry.REGISTRY
    assert len(list((learning.learned_dir(learner) / "removed").glob("careful_delete-*.py"))) == 1
    assert "배운 스킬이 아닙니다" in call(learner, "forget_skill", name="../../main")


# ---- 교환대와 휴대폰 창구 --------------------------------------------------


class Local:
    def __init__(self):
        self.tools = []

    def confirm(self, question):
        return False

    def on_tool(self, name):
        self.tools.append(name)


class ScriptedBrain:
    """말에 따라 정해진 일을 하는 가짜 두뇌."""

    def __init__(self, desk, ctx):
        self.desk, self.ctx, self.heard = desk, ctx, []

    def ask(self, text, log=True):
        self.heard.append((text, self.ctx.origin))
        self.desk.on_tool("design_3d")
        if "오류" in text:
            raise RuntimeError("AI 고장")
        if "실행" in text:
            return "실행했습니다." if self.desk.confirm("실행할까요?") else "실행하지 않았습니다."
        if "컵" in text:
            call(self.ctx, "design_3d", title="머그컵", parts=CUP)
            return "머그컵을 만들었습니다."
        return "네."


@pytest.fixture
def desk(ctx):
    board = Switchboard(ctx, Local())
    board.brain = ScriptedBrain(board, ctx)
    return board


def test_switchboard_routes_questions_to_whoever_is_talking(desk, ctx):
    assert desk.ask("실행해") == "실행하지 않았습니다."  # 컴퓨터 앞의 창구는 아니요라고 답한다
    asked, tools = [], []
    reply, produced = desk.ask_remote("실행해", lambda q: asked.append(q) or True, tools.append)
    assert reply == "실행했습니다." and asked == ["실행할까요?"] and tools == ["design_3d"] and produced == []
    assert desk.brain.heard[-1] == (REMOTE_NOTE + "실행해", "remote")
    reply, produced = desk.ask_remote("컵 만들어", lambda q: True, tools.append)
    assert produced == ["머그컵"] and ctx.opened == []
    # 휴대폰 요청이 끝나면 다시 컴퓨터 앞 창구로 돌아온다. 실패한 뒤에도 마찬가지다.
    with pytest.raises(RuntimeError):
        desk.ask_remote("오류", lambda q: True, tools.append)
    assert ctx.origin == "local" and desk.ask("실행해") == "실행하지 않았습니다." and len(desk.local.tools) == 2


class Phone:
    """쿠키를 기억하는 아주 작은 브라우저."""

    def __init__(self, port):
        self.port, self.cookie = port, ""

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = dict(headers or {})
        if self.cookie:
            headers["Cookie"] = self.cookie
        if body is not None and "Content-Type" not in headers:
            headers["Content-Type"] = "application/json"
            body = json.dumps(body)
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        raw = response.read()
        connection.close()
        cookie = response.getheader("Set-Cookie")
        if cookie:
            self.cookie = cookie.split(";")[0]
        return response, raw

    def json(self, method, path, body=None, headers=None):
        response, raw = self.request(method, path, body, headers)
        return response.status, json.loads(raw)

    def finish(self, job):
        """요청이 끝날 때까지 상태를 물어본다."""
        seen = -1
        for _ in range(20):
            status, state = self.json("GET", f"/api/job?id={job}&seen={seen}")
            assert status == 200
            if state["status"] == "done":
                return state
            seen = state["version"]
        raise AssertionError("끝나지 않음")


@pytest.fixture
def server(desk, ctx, monkeypatch):
    monkeypatch.delenv("LUON_REMOTE_PASSWORD", raising=False)
    remote = remote_module.Remote(desk, ctx.config, lambda exc: f"문제가 생겼습니다. {exc}", port=0)
    remote.start()
    yield remote
    remote.stop()


def test_password_is_generated_once_and_env_wins(tmp_path, monkeypatch):
    monkeypatch.delenv("LUON_REMOTE_PASSWORD", raising=False)
    first, source = remote_module.load_password(tmp_path)
    assert len(first) == 14 and first.count("-") == 2 and source.endswith("remote_password.txt")
    assert remote_module.load_password(tmp_path)[0] == first
    monkeypatch.setenv("LUON_REMOTE_PASSWORD", "내가 정한 비밀번호")
    assert remote_module.load_password(tmp_path) == ("내가 정한 비밀번호", ".env의 LUON_REMOTE_PASSWORD")


def test_everything_needs_login(server):
    phone = Phone(server.port)
    response, raw = phone.request("GET", "/")
    assert response.status == 200 and "루온" in raw.decode() and "frame-ancestors 'none'" in response.getheader("Content-Security-Policy")
    assert phone.json("GET", "/api/me") == (200, {"signed_in": False, "name": "루온"})
    assert phone.json("GET", "/api/works")[0] == 401
    assert phone.json("GET", "/works/x/index.html")[0] == 401
    assert phone.json("POST", "/api/ask", {"text": "안녕"})[0] == 401
    assert phone.json("POST", "/api/login", {"password": "틀린 것"}) == (403, {"error": "비밀번호가 맞지 않습니다."})
    assert phone.json("POST", "/api/login", {"password": server.password})[0] == 200
    assert "HttpOnly" in phone.request("POST", "/api/login", {"password": server.password})[0].getheader("Set-Cookie")
    assert phone.json("GET", "/api/me")[1]["signed_in"] is True
    # 로그인한 기기는 서버를 껐다 켜도 남고, 로그아웃하면 사라진다.
    assert remote_module.Sessions(server.sessions.path).valid(phone.cookie.split("=")[1])
    assert phone.json("POST", "/api/logout", {})[0] == 200
    assert phone.json("GET", "/api/works")[0] == 401


def test_repeated_wrong_passwords_lock_the_door(server):
    phone = Phone(server.port)
    for _ in range(remote_module.MAX_FAILURES):
        assert phone.json("POST", "/api/login", {"password": "추측"})[0] == 403
    status, body = phone.json("POST", "/api/login", {"password": server.password})
    assert status == 403 and "잠겼습니다" in body["error"]
    server.locked_until = 0
    assert phone.json("POST", "/api/login", {"password": server.password})[0] == 200


def test_requests_from_other_sites_and_odd_shapes_are_refused(server):
    phone = Phone(server.port)
    phone.json("POST", "/api/login", {"password": server.password})
    assert phone.json("POST", "/api/ask", {"text": "안녕"}, {"Origin": "https://evil.example"})[0] == 403
    assert phone.json("POST", "/api/ask", {"text": "안녕"}, {"Origin": f"http://127.0.0.1:{server.port}", "Host": f"127.0.0.1:{server.port}"})[0] == 200
    assert phone.request("POST", "/api/ask", "text=hi", {"Content-Type": "application/x-www-form-urlencoded"})[0].status == 400
    assert phone.request("POST", "/api/ask", "[1]", {"Content-Type": "application/json"})[0].status == 400
    assert phone.request("POST", "/api/ask", "x" * (remote_module.MAX_BODY + 1), {"Content-Type": "application/json"})[0].status == 400
    assert phone.json("POST", "/api/ask", {"text": "   "})[0] == 400
    assert phone.json("GET", "/api/job?id=nothing")[0] == 404
    assert phone.json("GET", "/elsewhere")[0] == 404


def test_phone_conversation_with_work_and_downloads(server, ctx):
    phone = Phone(server.port)
    phone.json("POST", "/api/login", {"password": server.password})
    state = phone.finish(phone.json("POST", "/api/ask", {"text": "컵 만들어 줘"})[1]["job"])
    assert state["reply"] == "머그컵을 만들었습니다." and state["activity"] == "design_3d" and ctx.opened == []
    (work,) = state["works"]
    assert work["title"] == "머그컵" and work["kind"] == "3D 모델"
    assert [f["name"] for f in work["files"]] == ["편집용 OBJ", "3D 프린터용 STL"]
    assert phone.json("GET", "/api/works")[1]["works"] == [work]

    response, raw = phone.request("GET", work["url"])
    assert response.status == 200 and b"webgl2" in raw
    assert response.getheader("Content-Security-Policy").startswith("sandbox allow-scripts")
    response, raw = phone.request("GET", work["files"][1]["url"])
    assert response.status == 200 and len(raw) == 84 + 50 * int.from_bytes(raw[80:84], "little")
    assert "attachment" in response.getheader("Content-Disposition") and "nosniff" == response.getheader("X-Content-Type-Options")

    # 작업물 폴더 밖의 파일은 어떤 경로로도 나오지 않는다.
    (ctx.config.data_path / "secret.txt").write_text("비밀", encoding="utf-8")
    for path in ("/works/../secret.txt", "/works/%2e%2e/secret.txt", "/works/..%2fsecret.txt", "/works/%EB%A8%B8%EA%B7%B8%EC%BB%B5/../../secret.txt",
                 "/works/%EB%A8%B8%EA%B7%B8%EC%BB%B5/meta.json", "/works/nothing/index.html"):
        connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
        connection.putrequest("GET", path)
        connection.putheader("Cookie", phone.cookie)
        connection.endheaders()
        response = connection.getresponse()
        body = response.read()
        connection.close()
        assert response.status == 404 and "비밀".encode() not in body, path


def test_phone_is_asked_before_risky_actions_and_errors_are_explained(server):
    phone = Phone(server.port)
    phone.json("POST", "/api/login", {"password": server.password})
    job = phone.json("POST", "/api/ask", {"text": "프로그램 실행해 줘"})[1]["job"]
    seen, state = -1, {}
    for _ in range(10):
        state = phone.json("GET", f"/api/job?id={job}&seen={seen}")[1]
        if state["status"] == "confirm":
            break
        seen = state["version"]
    assert state["status"] == "confirm" and state["question"] == "실행할까요?"
    other = Phone(server.port)
    other.json("POST", "/api/login", {"password": server.password})
    approval = {"job": job, "yes": True, "version": state["version"]}
    assert other.json("GET", f"/api/job?id={job}")[0] == 404
    assert other.json("POST", "/api/answer", approval)[0] == 404
    assert phone.json("POST", "/api/answer", dict(approval, yes="false"))[0] == 409
    assert phone.json("POST", "/api/answer", dict(approval, version=-1))[0] == 409
    reconnected = Phone(server.port)
    reconnected.cookie = phone.cookie
    assert reconnected.json("GET", f"/api/job?id={job}")[1] == state
    assert reconnected.json("POST", "/api/answer", approval)[0] == 200
    assert phone.json("POST", "/api/answer", approval)[0] == 409
    assert phone.finish(job)["reply"] == "실행했습니다."

    # 답하지 않고 두면 거절로 친다.
    remote_module.CONFIRM_WAIT, saved = 0.2, remote_module.CONFIRM_WAIT
    try:
        assert phone.finish(phone.json("POST", "/api/ask", {"text": "프로그램 실행해 줘"})[1]["job"])["reply"] == "실행하지 않았습니다."
    finally:
        remote_module.CONFIRM_WAIT = saved
    assert phone.finish(phone.json("POST", "/api/ask", {"text": "오류"})[1]["job"])["reply"] == "문제가 생겼습니다. AI 고장"
    assert phone.json("POST", "/api/answer", {"job": "없는 것", "yes": True})[0] == 404


def test_voice_and_phone_take_turns(desk, ctx):
    order = []

    class SlowBrain:
        def ask(self, text, log=True):
            order.append(f"시작 {text[-2:]}")
            time.sleep(0.15)
            order.append(f"끝 {text[-2:]}")
            return "네."

    desk.brain = SlowBrain()
    remote_thread = threading.Thread(target=desk.ask_remote, args=("휴대", lambda q: True, lambda n: None))
    remote_thread.start()
    time.sleep(0.03)
    desk.ask("책상")
    remote_thread.join()
    assert order == ["시작 휴대", "끝 휴대", "시작 책상", "끝 책상"]


# ---- 진짜 두뇌와 이어 붙였을 때 ---------------------------------------------


def test_claude_brain_designs_and_learns_through_the_switchboard(ctx):
    from types import SimpleNamespace as NS

    from assistant.brain import ClaudeBrain

    def reply(stop_reason, *blocks):
        return NS(stop_reason=stop_reason, content=list(blocks))

    def tool(name, args, block_id):
        return NS(type="tool_use", name=name, input=args, id=block_id)

    requests = []
    responses = [
        reply("tool_use", tool("design_3d", {"title": "머그컵", "parts": CUP}, "tu_1")),
        reply("end_turn", NS(type="text", text="머그컵을 만들었습니다.")),
        reply("tool_use", tool("learn_skill", {"name": "double_number", "summary": "수를 두 배로 만드는 능력", "code": DOUBLE}, "tu_2")),
        reply("tool_use", tool("use_learned_skill", {"name": "double_number", "arguments": {"n": 21}}, "tu_3")),
        reply("end_turn", NS(type="text", text="새 능력으로 계산하니 42입니다.")),
    ]

    def create(**kwargs):
        requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return responses.pop(0)

    client = NS(messages=NS(create=create), beta=NS(messages=NS(create=create)))
    local = Local()
    local.confirm = lambda question: local.tools.append(question) or True
    desk = Switchboard(ctx, local)
    desk.brain = ClaudeBrain(client, ctx.config, ctx.memory, ctx, desk.confirm, desk.on_tool, model="claude-opus-5-6")
    try:
        assert desk.ask("머그컵 3D로 만들어 줘") == "머그컵을 만들었습니다."
        result = requests[1]["messages"][-1]["content"][0]
        assert "is_error" not in result and json.loads(result["content"])["size_mm"] == [100.0, 100.0, 94.0]
        assert ctx.opened == [works.works_dir(ctx.config.data_path) / "머그컵" / "index.html"]

        assert desk.ask("이 수를 두 배로 해 줘") == "새 능력으로 계산하니 42입니다."
        assert local.tools == ["design_3d", "learn_skill", "새 능력을 만들었습니다. 수를 두 배로 만드는 능력. 설치할까요?", "use_learned_skill"]
        assert requests[4]["messages"][-1]["content"][0]["content"] == "42"
    finally:
        registry.REGISTRY.pop("double_number", None)

    # 실행 도중에 스킬을 배워도, AI에게 보내는 도구 목록과 지시문은 처음 그대로다.
    assert requests[0]["tools"] == requests[4]["tools"] and requests[0]["system"] == requests[4]["system"]
    names = {t["name"] for t in requests[0]["tools"]}
    assert {"design_3d", "write_report", "draw_diagram", "make_webpage", "learn_skill", "use_learned_skill"} <= names
    assert "double_number" not in names
    design_tool = next(t for t in requests[0]["tools"] if t["name"] == "design_3d")
    assert '"type":"revolve"' in design_tool["description"] and "learn_skill" in requests[0]["system"]
