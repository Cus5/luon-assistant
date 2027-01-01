import json
from datetime import datetime
from types import SimpleNamespace

from ui.desk import Desk, compare
from ui.intelligence import KST, Journal, SOURCES


def test_feed_is_data_and_runs_once(tmp_path):
    j = Journal(tmp_path)
    urls = []
    def fetch(url):
        urls.append(url)
        if url == SOURCES["GitHub"]:
            return '{"items":[{"full_name":"test/app","html_url":"https://example.org"}]}'
        if url == SOURCES["뉴스"]:
            return "<rss><item><title>새 기술</title><link>https://example.org</link></item></rss>"
        raise OSError
    now = datetime(2027,1,1,23,tzinfo=KST)
    j.tick(now,fetch,["앱"])
    Journal(tmp_path).tick(now,fetch)
    assert len(urls)==len(SOURCES) and all("앱" not in url for url in urls)
    assert len(j.search(kinds=SOURCES))==2
    report=j.daily("2027-01-01")
    assert "조회 실패" in report and "test/app" in report and "새 기술" in report
    j.cancel.set()
    j.tick(now.replace(day=2),fetch)
    assert len(urls)==len(SOURCES)


def test_feedback(tmp_path):
    j=Journal(tmp_path)
    i=j.add("예측","음성 인식 개선")
    k=j.add("실패","음성 인식 소음")
    j.link(i,k,"검토")
    assert "소음" in j.related(i)
    assert "소음" in j.analysis("음성 인식")
    assert "평가를" in j.evaluate(i,"오류","오차")
    assert "이미" in j.evaluate(i,"적중","재시도")
    assert "오차" in j.review()


def test_team_ranking_and_stop(tmp_path):
    members=[SimpleNamespace(key=k,model=k,label=k) for k in "AB"]
    d=Desk(tmp_path,members)
    calls=[]
    def ask(m,c,q):
        calls.append(m.key)
        return "응답"
    d.collaborate("코딩","테스트",lambda _:False,None,ask)
    assert not calls
    d.collaborate("코딩","테스트",lambda _:True,None,ask)
    assert calls==list("ABA")
    d.command("AI 평가 2 5",None,None)
    assert d.rank("코딩")[0].key=="B"
    d.pause(True)
    assert Desk(tmp_path).stop.is_set()
    assert "중지" in d.command("쇼핑 검색 시험",None,None)


def test_local_only(tmp_path):
    d=Desk(tmp_path)
    def run(t):
        return d.command(t,None,None,True)
    assert "중지" in run("AI 협업 분석 시험")
    assert "등록했어요" in run("일정 등록 2027-05-01 15:00 60 회의")
    assert "겹치는" in run("일정 등록 2027-05-01 15:05 30 회의")
    assert "15:00" not in d.slots(60,10,20,datetime(2027,5,1,14,tzinfo=KST))
    run("통화 메모 예시 | 긴급 회신")
    assert "긴급" in run("통화 목록")
    assert "발신하지" in run("전화 준비 000 확인")
    assert run("안녕") is None
    for text in ("오늘 일정","기록 좀 보여 줘","전화 준비해 줘","AI 협업이 뭐야","구매 초안 써 줘","가격 기록 알려 줘"):
        assert run(text) is None
    assert run("초안 목록")=="초안 없음"


def test_compare_no_actual_service(monkeypatch):
    for key in ("NAVER_CLIENT_ID","NAVER_CLIENT_SECRET"):
        monkeypatch.setenv(key,"test")
    def fake(url,headers):
        return json.dumps({"items":[{"productId":str(n),"title":"사례"+str(n),"lprice":n}
                                    for n in [8,2,1,1,4,3]]})
    text=compare("자료",5,fake)
    assert "사례1" in text and "사례4" not in text and "미검증" in text
