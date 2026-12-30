import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS

import pytest

from assistant.config import Config
from local_brain import LocalBrain, build_local
from local_tools import calculate, text_tool
from reflection import Reflection, review_once
from ui.session import Session


@pytest.fixture
def local(tmp_path):
    brain = build_local(Config(data_dir=str(tmp_path)), lambda _: False, lambda _: None)
    yield brain
    for i, _, _ in brain.ctx.timers.list():
        brain.ctx.timers.cancel(i)


def test_offline_commands(local):
    assert "메모했" in local.ask("메모 물리 보고서 마무리")
    assert "물리 보고서" in local.ask("메모 검색 물리")
    assert "기억했" in local.ask("나는 아침형이라고 기억해 줘")
    assert "아침형" in local.ask("기억 목록")
    assert "취소" in local.ask("잊어줘 아침형")
    assert "아침형" in local.memory.as_text()
    assert "2시간 3분" in local.ask("2시간 3분 뒤에 알려줘")
    assert "취소" in local.ask("1번 타이머 취소")
    assert not local.ctx.timers.list()
    assert "2500m" in local.ask("2.5km를 m로")
    assert "416" == local.ask("(37 + 15) * 8")
    assert text_tool("계산기 켜줘") == ("open_app", {"name": "계산기"})
    assert text_tool("알 수 없는 프로그램 열어줘") is None
    assert "이해" in local.ask("처음 보는 문장")


@pytest.mark.parametrize("expr", ["a()", "9**99999", "1/0", "(-1)^0.5", "1//3", "(2+1", "9"*222])
def test_bounded_calculator(expr):
    with pytest.raises(ValueError):
        calculate(expr)


def test_routines_are_bounded_and_learn_from_repeats(local):
    assert "다섯" in local.ask("루틴 위험 = 계산기 열어줘")
    assert not local.lessons()
    for _ in range(2):
        assert "42" in local.ask("6*7 그리고 지금 몇 시야")
    assert local.suggestion()[0] == "자주 쓰는 순서"
    assert not local.lessons()
    local.ask("제안 수락")
    assert "42" in local.ask("자주 쓰는 순서")
    assert "다섯" in local.ask(" 그리고 ".join(["시작"]*6))
    assert "취소" in local.ask("메모 보류 그리고 3분 타이머")
    assert not local.ctx.timers.list()
    assert not (local.ctx.config.data_path / "notes.md").exists()


def test_revise_persist_forget_and_retrieve(local):
    local.ask("공부 장소는 어디야?")
    local.ask("정정 도서관 2층")
    later = LocalBrain(local.ctx)
    assert later.ask("공부 장소는 어디야") == "도서관 2층"
    assert "도서관 2층" in later.ask("공부 장소는 어디인가요")
    assert "삭제" in later.ask("학습 삭제 공부 장소는 어디야")
    assert not later.lessons()


def test_goal_review_requires_acceptance(local):
    local.ask("목표 물리 시험 준비")
    assert len(local.tasks()) == 1 and "문제" in local.suggestion()[1]
    local.ask("제안 수락")
    assert len(local.tasks()) == 4
    assert "먼저" in local.ask("1번 완료")
    for ident in range(2, 5):
        local.ask(f"{ident}번 완료")
    assert local.tasks() == []
    local.ask("목표 영어 단어 외우기")
    local.ask("제안 거절")
    assert len(local.tasks()) == 1
    assert not local.suggestion()


def test_api_is_used_for_open_conversation_and_respects_corrections(local):
    calls = []
    class Remote:
        label = "GPT"
        def ask(self, text, context=""):
            calls.append((text, context))
            return "답변"
    b = LocalBrain(local.ctx, remote=Remote())
    assert b.ask("공부하기 좋은 곳이 어디야?") == "답변"
    b.ask("정정 도서관")
    assert b.ask("공부하기 좋은 곳이 어디야?") == "도서관"
    assert len(calls) == 1
    b.ask("목표 물리 시험 준비")
    b.ask("내 목표를 위해 추천해 줘")
    assert "물리 시험" in calls[-1][1]


def test_review_limited_after_restart_and_across_data_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr("reflection.IDLE_SECONDS", 0)
    monkeypatch.setattr("reflection.date_key", lambda: "2026-12-30")
    budget = tmp_path / "budget.db"
    reviews = [Reflection(tmp_path/f"{i}.db", budget, None) for i in range(7)]
    assert reviews[0]._reserve() is None
    reviews[0].record("비밀번호는 뭐지?", "")
    assert reviews[0]._reserve() is None
    for r in reviews:
        r.record("학교 프로젝트", "시작")
    with ThreadPoolExecutor(max_workers=7) as pool:
        claims = list(pool.map(lambda r: r._reserve(), reviews))
    assert len([c for c in claims if c]) == 3
    r = Reflection(tmp_path/"next.db", budget, None)
    r.record("새 목표", "")
    assert r.count() == 3 and r._reserve() is None
    monkeypatch.setattr("reflection.date_key", lambda: "2026-12-31")
    assert r.count() == 0 and r._reserve()
    assert r.count() == 1 and r._reserve() is None


def test_thinking_never_executes_a_tool(local, tmp_path, monkeypatch):
    events = queue.SimpleQueue()
    r = local.reflection = Reflection(local.db, tmp_path/"budget.db", None)
    r.record("계획", "")
    assert r._reserve() is None
    monkeypatch.setattr("reflection.IDLE_SECONDS",0)
    monkeypatch.setattr("reflection.review_once", lambda *_: "5분 타이머")
    r.poll(events,threading.Event())
    assert events.get(timeout=2)[0] == "idea"
    assert local.suggestion()[1] == "5분 타이머"
    assert not local.tasks()
    local.ask("제안 수락")
    assert len(local.tasks()) == 1 and not local.ctx.timers.list()


def test_no_review_retry_on_failure(local,tmp_path,monkeypatch):
    monkeypatch.setattr("reflection.IDLE_SECONDS", 0)
    monkeypatch.setattr("reflection.review_once",lambda *_: 1 / 0)
    r = Reflection(local.db,tmp_path/"budget.db",None)
    events = queue.SimpleQueue()
    r.record("안녕", "안녕")
    r.poll(events, threading.Event())
    assert events.get(timeout=2)[0]=="notice"
    assert r.count()==1 and not r._reserve()


@pytest.mark.parametrize("label",["Claude","GPT","Gemini"])
def test_review_sdk_request_is_single_and_tool_free(label):
    calls = []
    def send(**kw):
        calls.append(kw)
        assert "tools" not in kw
        return NS(stop_reason="end_turn",content=[NS(type="text",text="작업 제안")],choices=[NS(message=NS(content="작업 제안"))])
    def options(**kw):
        assert kw["max_retries"]==0
        return NS(messages=NS(create=send),chat=NS(completions=NS(create=send)))
    b=NS(label=label,model="fake",client=NS(with_options=options))
    assert review_once(b,"검사") == "작업 제안"
    assert len(calls)==1


def test_no_key_fallback_and_explicit_local(tmp_path,monkeypatch):
    monkeypatch.setattr("main.build",lambda *a,**kw:None)
    s=Session(Config(data_dir=str(tmp_path)),mic=False,sound=False)
    s._prepare()
    assert s.local and s.provider=="Luon Local" and not s.brain.reflection
    assert s.brain.ask("2+2") == "4"
    assert not (tmp_path/"history.jsonl").exists()
    monkeypatch.setattr("main.build", lambda *a,**kw: pytest.fail("should not load an API client"))
    s2=Session(Config(data_dir=str(tmp_path)),mic=False,sound=False,local=True)
    s2._prepare()
    assert s2.ctx.memory.recent_exchanges(1)[0]["assistant"] == "4"


def test_confirmation_rejects_on_close(tmp_path):
    s=Session(Config(data_dir=str(tmp_path)),mic=False,sound=False,local=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        approval=pool.submit(s._confirm,"실행할까요?")
        assert s.events.get(timeout=1)[0]=="confirm"
        s.close()
        assert not approval.result(timeout=1)


@pytest.mark.parametrize("query", [
    "너 내 이름 기억해?", "어제 한 얘기 기억해?", "너 내 이름 기억해", "목표 뭐야?",
    "3시간 걸리는 거리 알려줘", "5분 만에 만드는 요리 알려줘", "2", "119", "12-25", "2026-12-30"
])
def test_ambiguous_text_reaches_the_conversation_instead_of_becoming_a_command(local,query):
    remote = NS(label="GPT", ask=lambda text: f"대화 {text}")
    b = LocalBrain(local.ctx,remote=remote)
    assert b.ask(query) == f"대화 {query}"
    assert not b.memory.facts and not b.tasks() and not b.ctx.timers.list()


def test_context_does_not_pollute_history_in_older_installations(local):
    class Installed:
        label = "Claude"

        def ask(self, text, log=True):
            assert not log and "물리" in text
            return "답변"

    b = LocalBrain(local.ctx, remote=Installed())
    b.ask("목표 물리 시험 준비")
    b.ask("내 목표를 위해 추천해 줘")
    assert local.memory.recent_exchanges(1) == [dict(local.memory.recent_exchanges(1)[0],
                                                   user="내 목표를 위해 추천해 줘",assistant="답변")]


def test_empty_and_truncated_reviews_are_reported():
    client = NS(with_options=lambda **kw: NS(messages=NS(create=lambda **args: NS(stop_reason="max_tokens",content=[]))))
    with pytest.raises(ValueError):
        review_once(NS(label="Claude",model="fake",client=client), "목표")


@pytest.mark.parametrize("text", ["1시간 후 날씨 알려줘", "30분 뒤에 도착하는 버스 알려줘"])
def test_asking_about_a_later_time_goes_to_the_ai(text):
    assert text_tool(text) is None


@pytest.mark.parametrize("text", ["10분 뒤에 알려줘", "30분 뒤에 빨래 꺼내라고 알려줘", "7시간 뒤에 깨워줘"])
def test_reminder_requests_are_still_timers(text):
    assert text_tool(text)[0] == "set_timer"
