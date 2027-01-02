from datetime import datetime, timedelta
from ui.intelligence import Journal, SOURCES, KST

NOW = datetime(2027,1,2,8,tzinfo=KST)


def test_retry_persists_and_refreshes(tmp_path):
    calls = []
    def fetch(url):
        calls.append(url)
        if url == SOURCES["뉴스"] and calls.count(url)>1:
            return "<rss><item><title>복구된 자료</title><link>https://example.org</link></item></rss>"
        raise OSError
    for m in (0,1,4,5,34,35,36,65):
        book = Journal(tmp_path)
        book.tick(NOW+timedelta(minutes=m),fetch)
        assert calls.count(SOURCES["뉴스"]) == (1 if m<5 else 2)
        assert calls.count(SOURCES["GitHub"]) == (1 if m<5 else 2 if m<35 else 3)
    assert "복구된 자료" in book.daily("2027-01-02").split("08.00")[1]
    assert "오늘 종료" in book.daily("2027-01-02")
    book.tick(NOW+timedelta(days=1),fetch)
    assert calls.count(SOURCES["GitHub"]) == 4


def test_nested_tick_does_not_duplicate_downloads(tmp_path):
    calls = []
    def fetch(url):
        calls.append(url)
        if len(calls)==1:
            Journal(tmp_path).tick(NOW,fetch)
        raise OSError
    Journal(tmp_path).tick(NOW,fetch)
    assert sorted(calls)==sorted(SOURCES.values())
