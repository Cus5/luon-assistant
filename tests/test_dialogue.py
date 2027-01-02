"""Questions are not saved as drafts or records, a colon or quotes give content as written, 15xx numbers."""
import sqlite3

import pytest

from ui.desk import Desk
from ui.intent import about_saving, no_argument, stated


def refuse(_):
    raise AssertionError("ordinary conversation must not request approval")


def saved(folder):
    with sqlite3.connect(folder / "desk.sqlite3") as db:
        return (db.execute("SELECT count(*) FROM requests").fetchone()[0],
                db.execute("SELECT count(*) FROM facts").fetchone()[0])


TALK = [
    "구매 초안 어떻게 써?", "구매 초안을 어떻게 써?", "예약 초안 내일 쓸까", "구매 초안 써 줘 키보드로",
    "교환 초안 좀 도와줘", "환불 초안 좀 도와줄래", "환불 초안 뭐부터 적어야 해", "예약 초안 이렇게 쓰면 돼?",
    "구매 초안 좀 작성해 줘 내일까지", "교환 초안 왜 안 돼?", "환불 초안 어디서 봐", "구매 초안 써도 돼?",
    "환불 초안 작성할 수 있나요", "구매 초안 하나 써 줄 수 있니", "구매 초안 이거 어떻게 쓰는 거야",
    "기록 실패 했어 오늘도", "기록 성공 했어!", "기록 실패 안 했어", "기록 공부 하고 싶어", "기록 해결 됐어 드디어",
    "기록 개인 어떻게 남겨?", "기록 프로젝트 뭐가 있어?", "기록 기술 뭐야", "기록 예측 해야 하나",
    "동향 분석 해 줄 수 있니", "통화 메모 기능 있어?", "상품 비교 좀",
]
CONTENT = [
    "구매 초안 키보드 A 한 개", "예약 초안 토요일 오전 회의실", "예약 초안 토요일 두 명으로 만들어 줘",
    "구매 초안 키보드로 써 줘", "환불 초안 배송이 늦어 환불 가능한가요?", "환불 초안 배송이 왜 늦는지 문의",
    "교환 초안 색상 교환 가능한지 문의", "예약 초안 언제 가능한지 문의", "환불 초안 교환도 돼?",
    "구매 초안 어떻게든 이번 주 안에 받을 수 있는지 판매자에게 문의하는 글",
    "기록 프로젝트 음성 자막", "기록 실패 소음이 커서 자막 누락", "기록 해결 마이크 위치 조정",
    "기록 개인 하루 정리 습관", "기록 공부 해석학 복습", "기록 기술 할당 알고리즘 비교", "기록 개인 된장찌개 조리법",
    "기록 개인 안 좋은 습관 목록", "기록 실패 해상도 설정 누락", "기록 세계 언제나 변하는 환율",
    "기록 역사 왜란 이후 변화", "기록 실패 했던 실험을 다시 보려고 남김",
]


def test_questions_and_remarks_are_not_saved(tmp_path):
    desk = Desk(tmp_path)
    for text in TALK:
        assert desk.command(text, refuse, None, True) is None, text
    assert saved(tmp_path) == (0, 0)
    assert desk.command("초안 목록", refuse, None) == "초안 없음"


def test_real_content_is_still_saved(tmp_path):
    desk = Desk(tmp_path)
    for text in CONTENT:
        result = desk.command(text, refuse, None, True)
        assert result and "#" in result, (text, result)
    drafts, records = saved(tmp_path)
    assert drafts + records == len(CONTENT)
    assert "토요일 두 명으로 만들어 줘" in desk.command("초안 목록", refuse, None)


def test_question_with_a_number_stays_on_the_pc(tmp_path):
    desk = Desk(tmp_path)
    for text in ("예약 초안 내일 3시에 쓸까", "구매 초안 왜 2번 저장돼?", "환불 초안 써 줘 주문 2027"):
        result = desk.command(text, refuse, None, True)
        assert "외부로 보내지 않았어요" in result and "저장하지 않았어요" in result, (text, result)
        assert not any(ch.isdigit() for ch in result), result
    assert saved(tmp_path) == (0, 0)


def test_colon_or_quotes_keep_the_words_as_written(tmp_path):
    desk = Desk(tmp_path)
    def run(text):
        return desk.command(text, refuse, None, True)
    for text in ("기록 프로젝트 정리", "지식 검색 방법", "구매 초안 확인", "기록 개인 좀 보여줘"):
        assert run(text) is None, text
    assert "#1 저장" in run("기록 프로젝트: 정리")
    assert "#2 저장" in run("기록 개인 “좀 보여줘”")
    assert "정리" in run('지식 검색 "정리"') and "좀 보여줘" in run("지식 검색: 좀 보여줘")
    assert "#1 구매 초안 · 확인" in run("구매 초안: 확인")
    assert "#2 예약 초안 · 어떻게 써?" in run("예약 초안 ‘어떻게 써?’")
    assert "#3 환불 초안 · 내일 3시에 쓸까" in run("환불 초안： 내일 3시에 쓸까")
    assert saved(tmp_path) == (3, 2)
    listing = run("초안 목록")
    assert ":" not in listing and "‘" not in listing


def test_marker_needs_a_known_command_and_real_content():
    assert stated("기록 프로젝트: 정리") == "기록 프로젝트 정리"
    assert stated("기록  프로젝트 :  정리 ") == "기록 프로젝트 정리"
    assert stated("쇼핑 검색 '키보드'") == "쇼핑 검색 키보드"
    assert stated("통화 메모: 가상 발신자 | 회신") == "통화 메모 가상 발신자 | 회신"
    for text in ("기록 프로젝트:", '기록 프로젝트 ""', '기록 프로젝트 "정리', "기록 메모: 정리", "안녕: 하세요",
                 '기록 프로젝트 "가" 와 "나"', "일정 등록 2027-05-01 15:00 60 회의", "오늘 일정: 회의", "기록 프로젝트 정리"):
        assert stated(text) is None, text


def test_marker_does_not_skip_approval(tmp_path, monkeypatch):
    import webbrowser
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: opened.append(url) or True)
    desk = Desk(tmp_path)
    asked = []
    assert desk.command("쇼핑 검색: 해 줘", lambda q: asked.append(q) or False, None) == "취소했어요."
    assert len(asked) == 1 and "해 줘" in asked[0] and not opened
    assert "중지" in desk.command('쇼핑 검색 "추천"', refuse, None, True)
    assert not opened


def test_representative_numbers(tmp_path):
    desk = Desk(tmp_path)
    def run(text):
        return desk.command(text, refuse, None, True)
    for number in ("1588-0000", "1600-0000", "1899-0000", "15880000", "010-0000-0000", "02-000-0000"):
        result = run(f"전화 준비 {number} 분실 신고")
        assert f"번호 {number}\n" in result and "발신하지 않았어요" in result, (number, result)
    assert "번호 1588-0000\n" in run("전화 준비: 1588-0000 분실 신고")
    for text in ("전화 준비 1588-000 분실 신고", "전화 준비 1788-0000 분실 신고",
                 "전화 준비 1588-0000", "전화 준비 158-0000 분실 신고"):
        result = run(text)
        assert "내용을 확인해 주세요" in result and "외부로 보내지 않았어요" in result, (text, result)
        assert not any(ch.isdigit() for ch in result), result


@pytest.mark.parametrize("text", [
    "구매 초안 " + "좀 " * 40000 + "써 줘", "기록 실패 " + "했어 " * 40000, "예약 초안 " + "어떻게 " * 40000 + "?",
    "기록 프로젝트: " + "가" * 200000, '지식 검색 "' + '"' * 100000, "구매 초안" + " " * 100000 + ": 내용",
])
def test_long_input_is_quick(text):
    import time
    start = time.perf_counter()
    no_argument(text), about_saving(text), stated(text)
    assert time.perf_counter() - start < 2
