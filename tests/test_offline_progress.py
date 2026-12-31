"""Use isolated data, simulated audio, and fake providers only."""
from concurrent.futures import ThreadPoolExecutor
import sys
import threading
import time
from types import SimpleNamespace as NS

import pytest

from assistant import watch, voice
from assistant.config import Config
from assistant.ears import Ears
from assistant.skills import skill_module
from local_brain import LocalBrain, OfflineVoice, build_local
from local_tools import text_tool
from reflection import Reflection
from ui.session import Session


@pytest.fixture
def local(tmp_path):
    return build_local(Config(data_dir=str(tmp_path)), lambda _: False, lambda _: None)


def test_resume_goal_after_restart(local):
    local.ask("목표 물리 시험 준비")
    assert "제안" in local.ask("어디까지 했지?")
    assert len(local.tasks()) == 1
    local.ask("제안 수락")
    local.ask("2번 완료")
    resumed = LocalBrain(local.ctx, remote=NS(label="fake", ask=lambda q: pytest.fail("remote call")))
    before = resumed.tasks()
    for cmd in ("진행률", "1번 목표 진행률", "다음 할 일", "이어서 하자", "어디까지 했어?"):
        result = resumed.ask(cmd)
        assert "3단계 중 1개 완료" in result and "다음은 3번 25분" in result
    assert before == resumed.tasks()
    assert not local.ctx.timers.list()
    resumed.ask("3번 완료")
    resumed.ask("4번 완료")
    assert "남은 할 일이 없어요" in resumed.ask("어디까지 했지?")
    assert "완료" in resumed.ask("1번 진행률")
    assert "없어요" in resumed.ask("2번 진행률")


def test_progress_does_not_revive_a_rejected_plan_or_confuse_goals(local):
    local.ask("목표 그림 그리기")
    local.ask("제안 거절")
    local.ask("목표 물리 시험")
    local.ask("제안 수락")
    local.ask("할 일 장보기")
    report = local.ask("1번 목표 진행 상황")
    assert "그림 그리기" in report and "제안" not in report and "물리" not in report
    all_tasks = local.ask("어디까지 했지?")
    assert "장보기" in all_tasks and "다음은 3번" in all_tasks
    assert "물리" in local.ask("2번 목표 진행률")
    assert not local.suggestion()
    assert text_tool("목표 진행률 그래프 만들기")[0] == "goal"


def test_nonexistent_goal_number_is_answered_locally(local):
    brain = LocalBrain(local.ctx, remote=NS(label="fake", ask=lambda q: pytest.fail("remote call")))
    assert "목표가 없어요" in brain.ask("0번 목표 진행률")
    assert not brain.tasks()


@pytest.mark.parametrize("query", [
    "PC 상태", "배터리 얼마 남았어?", "컴퓨터 상태 알려 줘", "메모리 사용량",
    "배터리 몇 퍼센트야?", "노트북 배터리 몇 프로 남았어?", "PC 상태가 왜 이래?", "내 컴퓨터 상태 어때?",
])
def test_pc_health_uses_the_local_skill(local, monkeypatch, query):
    system = skill_module("system")
    monkeypatch.setattr(system, "_need_windows", lambda: None)
    monkeypatch.setattr(system, "measure", lambda: dict(cpu=7, memory=(2, 8), battery=(13, False), disks=[]))
    assert "배터리 13" in local.ask(query)
    assert not local.memory.facts
    assert text_tool("배터리 수명 늘리는 방법은?") is None
    assert text_tool("배터리 몇 퍼센트까지 충전하는 게 좋아?") is None


def test_local_watcher_never_loads_calendar_even_when_configured(local, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(watch.Watcher, "start", lambda self: None)
    monkeypatch.setattr(watch, "_measure", lambda: {"battery": (8, False)})
    monkeypatch.setattr(watch, "_upcoming", lambda now: pytest.fail("calendar access"))
    watcher = watch.start(local.ctx, offline=True)
    assert "배터리" in watcher.check()[0]
    assert not watcher.check()
    local.ctx.config.proactive = False
    assert watch.start(local.ctx, offline=True) is None


def test_worker_releases_offline_watcher_on_close(tmp_path, monkeypatch):
    session = Session(Config(data_dir=str(tmp_path)), mic=False, sound=False, local=True)
    stopped = threading.Event()
    calls = []

    def start(ctx, *, offline):
        calls.append((ctx, offline))
        session.close()
        return NS(stop=stopped)

    monkeypatch.setattr(watch, "start", start)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(session._worker)
        try:
            assert stopped.wait(3)
        finally:
            session.close()
        future.result(timeout=2)
    assert calls == [(session.ctx, True)]


def test_offline_voice_can_be_stopped(monkeypatch):
    started = threading.Event()
    outcome = []

    def say(text, stop=None):
        started.set()
        outcome.append(stop.wait(2))

    monkeypatch.setattr(voice, "IS_WINDOWS", True)
    monkeypatch.setattr(voice, "_speak_offline", say)
    session = Session(Config(), mic=False, sound=True, local=True)
    session.voice = OfflineVoice()
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(session._say, "임시 음성")
        assert started.wait(1)
        assert session.hush()
        result.result(timeout=3)
    assert outcome == [True]


@pytest.mark.parametrize("action", ["keyboard", "mute"])
def test_interruption_during_pause_discards_partial_command(tmp_path, action):
    session = Session(Config(data_dir=str(tmp_path)), mic=True, sound=False, local=True)
    session._prepare()
    ears = Ears.__new__(Ears)
    ears.pause_grace = 1.0
    flushed = []
    ears.flush = lambda: flushed.append(True)
    session.ears = ears

    def piece(timeout):
        if timeout == .2:
            return session.wake_words[0] + " 메모 저장하지 말기"
        if action == "keyboard":
            assert session.submit("1+1")
        else:
            session.mic = False
        session._frame(0, False)
        pytest.fail("an interruption must stop the pending voice command")

    ears._listen_once = piece
    session._listen()
    assert flushed and not session.notes()
    assert session.requests.empty() == (action == "mute")


def test_review_skips_tool_turns_and_does_not_repeat_model_answers(tmp_path, monkeypatch):
    monkeypatch.setattr("reflection.IDLE_SECONDS", 0)
    session = Session(Config(data_dir=str(tmp_path)), mic=False, sound=False, local=True)
    session._prepare()
    brain = session.brain
    review = brain.reflection = Reflection(brain.db, tmp_path/"budget.db", None)

    def ask(text):
        if "확인" in text:
            session._tool("read_file")
            session._tool("pc_status")
        return "이전 답변의 일부"

    brain.remote = NS(ask=ask)
    brain.ask("내용 확인 좀 해줘")
    assert not review._reserve() and review.count() == 0
    brain.ask("독서 습관을 들이고 싶어")
    assert review._reserve() == "독서 습관을 들이고 싶어"


def test_review_ignores_stale_and_private_input(local, tmp_path, monkeypatch):
    monkeypatch.setattr("reflection.IDLE_SECONDS", 0)
    review = Reflection(local.db, tmp_path/"budget.db", None)
    for text in ("메일을 읽어줘", "x@example.org", "a"*520+"비밀번호", "캘린더 확인", "https://example.org"):
        review.record(text, "")
    assert not review._reserve()
    with local.connect() as db:
        db.executemany("INSERT INTO new_input(content,stamp) VALUES(?,?)",
                       [("어제 입력", time.time()-86400*2), ("예전 질문\n답변 내용", time.time())])
    review.record("오늘 입력", "답변")
    assert review._reserve() == "오늘 입력"
    assert review.count() == 1
