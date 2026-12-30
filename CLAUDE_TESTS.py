"""Claude Code가 더한 회귀 테스트. 저장소 루트에서 `python -m pytest CLAUDE_TESTS.py`."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path.cwd()))

from local_tools import text_tool  # noqa: E402
from reflection import review_once  # noqa: E402

CHANGING = {"remember", "add_note", "forget", "set_timer"}


# 음성 인식 결과에는 물음표가 없는 경우가 많다.
@pytest.mark.parametrize("text", [
    "너 내 이름 기억해", "어제 한 얘기 기억해", "3시간 걸리는 거리 알려줘", "5분 만에 만드는 요리 알려줘",
    "2", "119", "12-25",
])
def test_questions_and_bare_numbers_reach_the_ai(text):
    assert text_tool(text) is None


@pytest.mark.parametrize("text", ["1시간 후 날씨 알려줘", "30분 뒤에 도착하는 버스 알려줘"])
def test_asking_about_a_later_time_is_not_a_timer(text):
    result = text_tool(text)
    assert result is None or result[0] not in CHANGING


@pytest.mark.parametrize("text,tool", [
    ("10분 뒤에 알려줘", "set_timer"), ("25분 타이머", "set_timer"),
    ("나 매운 거 못 먹어 기억해 줘", "remember"), ("(37+15)*8", "calculate"),
])
def test_commands_still_work(text, tool):
    assert text_tool(text)[0] == tool


@pytest.mark.parametrize("stop_reason,content", [
    ("max_tokens", [SimpleNamespace(type="text", text="잘린 답")]),
    ("end_turn", []),
])
def test_unfinished_or_empty_review_is_reported(stop_reason, content):
    result = SimpleNamespace(stop_reason=stop_reason, content=content)
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **_: result))
    client.with_options = lambda **_: client
    with pytest.raises(ValueError):
        review_once(SimpleNamespace(client=client, label="Claude", model="m"), "자료")
