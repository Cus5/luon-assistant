from datetime import datetime, timedelta

from ui.desk import Desk
from ui.morning import KST


def test_conversation_does_not_run_or_store_commands(tmp_path):
    desk = Desk(tmp_path)
    def unexpected(_):
        raise AssertionError("ordinary conversation must not request tool approval")

    for text in (
        "구매 초안 좀 써 줘", "환불 초안 좀 작성해 주세요.", "예약 초안 하나 만들어줘",
        "가격 기록 좀 알려 줘", "전화 준비 해 줘", "일정 등록 해 줘", "예약 후보 알려 줘",
        "통화 메모 남겨 줘", "상품 순위 알려 줘", "공부 관리 해 줘", "쇼핑 검색 좀 해 줘",
        "기록 개인 좀 보여줘", "지식 검색 방법", "파일 백업 어떻게 해?", "AI 협업 좀 설명해줘",
    ):
        assert desk.command(text, unexpected, None) is None, text
    assert desk.command("초안 목록", unexpected, None) == "초안 없음"
    assert desk.command("통화 목록", unexpected, None) == "통화 메모 없음"
    assert not desk.book.search()


def test_real_content_and_private_incomplete_commands(tmp_path):
    desk = Desk(tmp_path)
    def run(text):
        return desk.command(text, None, None, True)
    assert "#1" in run("예약 초안 토요일 오전 회의실")
    assert "토요일 오전 회의실" in run("초안 목록")
    for text in ("전화 준비 010-0000-0000", "전화 준비해 줘 010", "통화 메모 가상 발신자 용건"):
        result = run(text)
        assert "외부로 보내지 않았어요" in result and "010" not in result
    assert "등록" in run("일정 등록 2027-01-01 12:30 30 약속")
    assert "날짜" in run("일정 등록 2027-02-30 12:30 30 약속")
    assert "숫자" in run("상품 등록 예시 | 미정 | 0 | 4 | 4 | 3 | 3 | 없음")


def test_midnight_and_next_day(tmp_path):
    desk = Desk(tmp_path)
    def run(text):
        return desk.command(text, None, None, True)
    day = datetime.now(KST).date()
    tomorrow = day + timedelta(days=1)
    run(f"일정 등록 {day} 23:30 60 자료 정리")
    assert "23:30–24:00" in run("PC 일정")
    assert "00:00–00:30" in run("내일 PC 일정 보여 줘")
    assert "겹치는" in run(f"일정 등록 {tomorrow} 00:15 30 회의")
    assert "등록했어요" in run(f"일정 등록 {tomorrow} 00:30 30 회의")
    assert "회의" in run("pc 일정 내일")
    assert "회의" not in run("PC 일정 모레")
    assert run("오늘 일정") is None
