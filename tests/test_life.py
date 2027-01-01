from ui.desk import Desk


def test_comparison_and_follow_up(tmp_path):
    desk=Desk(tmp_path)
    def run(text):
        return desk.command(text,None,None,True)
    assert "저장" in run("상품 등록 기기 A | 10000 | 500 | 4 | 4 | 150 | 3 | 무거움")
    assert "저장" in run("상품 등록 기기 B | 10000 | 0 | 3 | 4 | 0 | 3 | 무거움")
    assert "기기 A" not in run("상품 순위 10000")
    assert "1. 기기 A" in run("상품 순위 20000")
    assert "10,500" in run("가격 기록 기기 A")
    run("배송 관리 2020-01-01 기기 A | 대기")
    assert "기한 경과" in run("생활 관리")


def test_review_does_not_place_order(tmp_path):
    d=Desk(tmp_path)
    assert "#1" in d.command("예약 초안 가상 일정",None,None)
    assert "직접 처리 대기" in d.command("초안 검토 1",lambda _:True,None)
    assert "없어요" in d.command("초안 검토 1",None,None)


def test_desktop_no_network_no_voice(tmp_path):
    from assistant.config import Config
    from ui.session import Session
    s=Session(Config(data_dir=str(tmp_path)),mic=False,sound=True,local=True)
    s.desk=Desk(tmp_path)
    s._ask("AI 협업 분석 테스트")
    kind,text=s.events.get_nowait()
    assert kind=="desk" and "중지" in text
    assert s.events.empty()
    assert s.submit("긴급 정지") and s.desk.stop.is_set()
