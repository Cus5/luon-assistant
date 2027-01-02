"""설명 화면: AI가 넘긴 설명을 다듬어 화면에 올리고, 하는 법은 말로 넘겨 가며 본다."""
import tkinter as tk
from types import SimpleNamespace

import pytest

from assistant import explain
from assistant.config import Config
from assistant.skills import REGISTRY

POINTS = [{"title": "중력이 너무 센 곳", "text": "큰 질량이 작은 곳에 모여, 빛조차 빠져나오지 못해요.", "strong": "빛조차 빠져나오지 못해요."},
          {"title": "사건의 지평선", "text": "이 안으로 들어간 것은 다시 나올 수 없어요.", "strong": "화면에 없는 구절"}]
STEPS = [{"title": "녹화할 창을 누르세요", "text": "맨 앞의 창이 녹화돼요."},
         {"title": "단축키를 누르세요", "text": "녹화 표시가 나타나요.", "keys": ["Win", "Alt", "R"]},
         {"title": "같은 키로 멈추세요"}]


@pytest.fixture
def board(monkeypatch):
    fresh = explain.Board()
    fresh.attached = True
    monkeypatch.setattr(explain, "BOARD", fresh)
    return fresh


def full(**more):
    base = dict(kind="explain", topic="우주", question="블랙홀이 뭐야?", headline="블랙홀은 빛도 빠져나오지 못하는 곳이에요",
                summary="아주 무거운 것이 작은 곳에 뭉친 곳이에요.", points=POINTS,
                numbers=[{"value": "약 400만", "unit": "배", "text": "우리은하 한가운데 블랙홀의 질량."}, {"unit": "년", "text": "값이 없는 칸"}],
                table={"title": "두 종류", "columns": ["별 질량 블랙홀", "초대질량 블랙홀"],
                       "rows": [{"label": "예", "cells": ["백조자리 X-1", "궁수자리 A*, M87*"]}, {"label": "빈 줄", "cells": []}]},
                notes_title="자주 헷갈리는 것",
                notes=[{"label": "오해", "text": "전부 빨아들인다"}, {"label": "사실", "text": "멀리서는 보통 별과 같아요."}])
    base.update(more)
    return base


def test_build_cleans_what_the_ai_wrote_and_drops_empty_parts():
    item = explain.build(**full(headline="**블랙홀**은 `빛도`\n빠져나오지 못하는 곳이에요"))
    assert item.headline == "블랙홀은 빛도 빠져나오지 못하는 곳이에요"
    assert item.points[0].strong and item.points[1].strong == ""          # 글에 없는 구절은 강조하지 않는다
    assert [n.value for n in item.numbers] == ["약 400만"]                 # 숫자가 없는 칸은 뺀다
    assert item.rows == [("예", ["백조자리 X-1", "궁수자리 A*, M87*"])]     # 별표 하나는 이름이라 남기고, 빈 줄은 뺀다
    assert explain.points_title(item) == "핵심 두 가지" and explain.notes_title(item) == "자주 헷갈리는 것"


def test_build_needs_a_headline_and_points_and_keeps_within_limits():
    assert explain.build(headline="", points=POINTS) is None
    assert explain.build(headline="답", points=[{"text": ""}, "글자", None]) is None
    many = explain.build(kind="howto", headline="답", points=[{"title": f"{i}단계"} for i in range(20)],
                         notes=[{"text": "x"}] * 9, table={"columns": ["가"], "rows": "표가 아님"})
    assert len(many.points) == 7 and len(many.notes) == 4 and many.rows == [] and many.columns == []
    assert explain.build(kind="이상한 값", headline="답", points=POINTS).kind == "explain"
    assert len(explain.build(headline="가" * 200, points=POINTS).headline) == 60


def test_skill_puts_the_explanation_on_screen_and_tells_the_ai_to_keep_it_short(board):
    show = REGISTRY["show_explanation"].func
    answer = show(SimpleNamespace(origin="local"), **full())
    kind, item = board.take()
    assert kind == "show" and item.headline.startswith("블랙홀") and board.result is item
    assert "한두 문장만" in answer and "읽어 주지 말고" in answer
    assert "다시 부르세요" in show(SimpleNamespace(origin="local"), headline="", summary="", points=[])
    assert board.take() is None


def test_skill_does_not_draw_for_the_phone_or_without_a_window(board):
    show = REGISTRY["show_explanation"].func
    assert "말로 설명하세요" in show(SimpleNamespace(origin="remote"), **full())
    board.attached = False
    assert "말로 설명하세요" in show(SimpleNamespace(origin="local"), **full())
    assert board.take() is None and board.result is None


def test_spoken_next_and_back_move_through_the_steps_without_the_ai(board):
    board.post("show", explain.build(kind="howto", headline="단축키 하나로 돼요", summary="", points=STEPS))
    board.take()
    assert board.heard("다음") is None                       # 화면이 떠 있지 않으면 끼어들지 않는다
    board.open = True
    assert board.heard("다음").startswith("2번. 단축키를 누르세요. Win, Alt, R 키를 함께 누릅니다.")
    assert board.take() == ("step", 1) and board.current == 1
    assert board.heard("다음 단계 알려 줘").startswith("3번.") and board.heard("다음") == "마지막 단계까지 왔어요."
    assert board.heard("이전").startswith("2번.") and board.heard("다시 말해 줘").startswith("2번.")
    assert board.heard("1번 다시").startswith("1번.") and board.heard("뒤로") == "지금이 첫 단계예요."
    assert board.heard("9번") == "9번은 없어요. 1번부터 3번까지 있어요."
    for other in ("다음 주 날씨 알려 줘", "앞으로 어떻게 해?", "2번만 자세히 설명해 줘", "다시 설명해 줘", "소리도 녹음돼?"):
        assert board.heard(other) is None, other             # 다른 말은 AI에게 간다


def test_steps_shortcuts_stay_off_for_a_plain_explanation(board):
    board.post("show", explain.build(**full()))
    board.open = True
    assert board.heard("다음") is None and board.heard("2번") is None


def test_saved_report_carries_every_part():
    text = explain.markdown(explain.build(**full()))
    for part in ("## 핵심 두 가지", "1. **중력이 너무 센 곳**", "## 숫자로 보면", "**약 400만 배**", "## 두 종류",
                 "| 예 | 백조자리 X-1 | 궁수자리 A*, M87* |", "## 자주 헷갈리는 것", "**오해** 전부 빨아들인다", "한 번 더 확인"):
        assert part in text, part
    steps = explain.markdown(explain.build(kind="howto", headline="답", summary="", points=STEPS))
    assert "2. **단축키를 누르세요** (Win + Alt + R) — 녹화 표시가 나타나요." in steps


def test_session_reads_the_next_step_itself(tmp_path, board, monkeypatch):
    import ui.session as session_module
    from ui.session import Session

    monkeypatch.setattr(session_module, "explaining", explain)
    session = Session(Config(data_dir=str(tmp_path)), mic=False, sound=False, local=True)
    session.desk = None
    session.brain = SimpleNamespace(ask=lambda text: pytest.fail("AI를 부르면 안 된다"))
    board.post("show", explain.build(kind="howto", headline="답", summary="", points=STEPS))
    board.open = True
    session._ask("다음")
    events = []
    while not session.events.empty():
        events.append(session.events.get())
    assert ("user", "다음") in events and any(kind == "assistant" and text.startswith("2번.") for kind, text in events)


def test_the_ai_is_told_to_use_the_screen_for_long_explanations():
    from assistant.brain import SYSTEM_TEMPLATE

    assert "show_explanation" in SYSTEM_TEMPLATE and "요약 한두 문장만" in SYSTEM_TEMPLATE
    described = REGISTRY["show_explanation"]
    assert described.required == ["headline", "summary", "points"] and "howto" in described.description


def _canvas(item, said=None, ctx=None):
    from ui.explain_canvas import ExplainCanvas

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("needs Tk display")
    root.withdraw()
    host = SimpleNamespace(root=root, ko="맑은 고딕", explain=None,
                           s=SimpleNamespace(submit=lambda text: (said if said is not None else []).append(text) or True, ctx=ctx))
    canvas = host.explain = ExplainCanvas(host, item)
    return root, host, canvas


def _texts(canvas):
    return [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"]


@pytest.mark.parametrize("size", [(1920, 1080), (1366, 768), (446, 616)])
def test_canvas_draws_every_part_inside_the_window(board, size):
    root, host, canvas = _canvas(explain.build(**full()))
    try:
        canvas.winfo_width, canvas.winfo_height = (lambda: size[0]), (lambda: size[1])
        canvas.paint()
        texts = _texts(canvas)
        assert any("블랙홀" in t for t in texts) and "중력이 너무 센 곳" in texts
        if size[0] > 960:
            assert "빛조차 빠져나오지 못해요." in texts              # 강조 구절은 따로 밝게 쓴다
            assert "400" in "".join(texts) and "궁수자리 A*, M87*" in texts and "사실" in texts
        for i in canvas.find_all():
            left, top, right, bottom = canvas.bbox(i)
            assert left >= -2 and top >= -2 and right <= size[0] + 2 and bottom <= size[1] + 2, canvas.itemcget(i, "text")
        assert board.open is True
        assert canvas.key(SimpleNamespace(keysym="Escape", state=0)) == "break"
        assert board.open is False and host.explain is None
    finally:
        root.destroy()


def test_canvas_keys_ask_for_more_or_move_the_step(board):
    said = []
    root, host, canvas = _canvas(explain.build(**full()), said)
    try:
        canvas.winfo_width, canvas.winfo_height = (lambda: 1920), (lambda: 1080)
        canvas.key(SimpleNamespace(keysym="2", state=0))
        canvas.key(SimpleNamespace(keysym="9", state=0))                 # 없는 번호는 아무 일도 없다
        canvas.key(SimpleNamespace(keysym="Down", state=0))              # 설명에서는 단계가 없다
        assert said == ["2번 “사건의 지평선” 부분을 더 자세히 설명해 줘"] and canvas.current == 0
        canvas.show(explain.build(kind="howto", headline="단축키 하나로 돼요", summary="요약", points=STEPS,
                                  notes=[{"label": "안 될 때", "text": "설정을 확인하세요."}]))
        canvas.key(SimpleNamespace(keysym="Down", state=0))
        assert canvas.current == 1 and board.current == 1 and "지금 단계" in _texts(canvas) and "Win" in _texts(canvas)
        canvas.key(SimpleNamespace(keysym="3", state=0))
        canvas.key(SimpleNamespace(keysym="Down", state=0))              # 마지막 단계에서 더 내려가지 않는다
        assert canvas.current == 2 and len(said) == 1
        assert canvas.key(SimpleNamespace(keysym="l", state=4)) is None and host.explain is None   # Ctrl+L은 창이 받는다
    finally:
        root.destroy()


def test_canvas_saves_what_is_on_screen_as_a_report(board, monkeypatch):
    saved = []
    writer = SimpleNamespace(func=lambda ctx, title, markdown: saved.append((title, markdown)) or "문서를 저장했습니다. 화면에 띄웠습니다.")
    monkeypatch.setitem(REGISTRY, "write_report", writer)
    root, host, canvas = _canvas(explain.build(**full()), ctx=SimpleNamespace())
    try:
        canvas.winfo_width, canvas.winfo_height = (lambda: 1920), (lambda: 1080)
        assert canvas.key(SimpleNamespace(keysym="s", state=4)) == "break"
        assert saved[0][0].startswith("블랙홀") and "## 두 종류" in saved[0][1] and "보고서로 저장했어요" in _texts(canvas)
        writer.func = lambda ctx, title, markdown: 1 / 0
        canvas.save()
        assert "저장하지 못했어요" in _texts(canvas)
    finally:
        root.destroy()
