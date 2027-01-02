import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from ui.morning import KST, claim_day, read_report, summary
from ui.session import Session
from ui.window import Window


NOW = datetime(2027, 1, 1, 8, tzinfo=KST)


def test_clock(tmp_path):
    utc = NOW.astimezone(timezone.utc)
    assert not claim_day(tmp_path, utc - timedelta(seconds=1))
    assert claim_day(tmp_path, utc)
    assert not claim_day(tmp_path, utc + timedelta(hours=5))
    assert claim_day(tmp_path, utc + timedelta(days=1, hours=7))


def test_read_only_and_allowlist(tmp_path):
    path = tmp_path / "report.json"
    data = {"as_of": NOW.isoformat(), "accounts": [
        {"currency": "KRW", "balance": 100, "cash": 10, "total": 120, "name": "SECRET"},
        {"currency": "USD", "unrealized": -3.5, "previous_realized": 0}],
        "status": "running", "status_at": NOW.isoformat(), "recent_error": False,
        "previous_fills": 1, "open_orders": 0, "logs": "SECRET"}
    raw = json.dumps(data)
    path.write_text(raw, encoding="utf8")
    result = read_report(path, NOW)
    assert path.read_text(encoding="utf8") == raw
    assert len(result.splitlines()) == 5 and "SECRET" not in result
    assert "120 KRW" in result and "130 KRW" not in result
    assert "-3.5 USD" in result and "실현 0 USD" in result
    assert "미체결 0" in result and "최근 오류 없음" in result
    assert "갱신 확인 필요" in read_report(path, NOW + timedelta(days=1))
    assert "확인 불가" in read_report(path, NOW - timedelta(seconds=1))


def test_missing_or_invalid(tmp_path):
    path = tmp_path / "missing.json"
    assert "확인 불가" in read_report(path, NOW)
    assert not path.exists()
    for raw in ["{", "[]", "0", "{}", "X" * 262145]:
        path.write_text(raw, encoding="utf8")
        assert "확인 불가" in read_report(path, NOW)
    result = summary({"as_of": NOW.isoformat(), "accounts": [{"currency":"SECRET","cash":123}],
                      "recent_error": 0, "status": "SECRET", "open_orders": False}, NOW)
    assert "자료 누락" in result.splitlines()[0] and "SECRET" not in result
    assert "최근 오류 확인 불가" in result and "미체결 확인 불가" in result


def test_manual_never_reaches_speech_or_brain(tmp_path):
    cfg = SimpleNamespace(morning_report=str(tmp_path / "report.json"), all_wake_words=lambda: [])
    s = Session(cfg, mic=False, sound=True, local=True)
    s._ask("오늘 브리핑")
    assert s.events.get_nowait() == ("morning", "")
    assert s.events.empty()


def test_display_once_and_manual_refresh(tmp_path, monkeypatch):
    import ui.window as win
    monkeypatch.setattr(win, "datetime", SimpleNamespace(now=lambda zone: NOW))
    path = tmp_path / "report.json"
    config = SimpleNamespace(data_path=tmp_path, morning_report=str(path))
    pages = []
    w = Window.__new__(Window)
    w.s = SimpleNamespace(config=config, brain=True)
    w.root = SimpleNamespace(state=lambda: "normal")
    monkeypatch.setattr(win, "BriefCanvas", lambda host, rows: pages.append(rows) or True)
    w.brief = None
    w.compact = False
    w.entry = SimpleNamespace(get=lambda: "입력 중")
    w.morning_row = w.morning_day = None
    w.morning_poll = 0
    w.question = True
    w.morning_manual = False
    w.messages = []
    w._morning(1)
    assert not pages
    w.question = False
    w._morning(2)
    assert not pages
    w.entry = SimpleNamespace(get=lambda: "")
    w._morning(3)
    assert pages == [[]] and w.brief
    w._morning(65)
    assert w.brief and not w.morning_row and not w.messages
    w.brief = None
    path.write_text(json.dumps({"as_of": NOW.isoformat(), "open_orders": 4}), encoding="utf8")
    w._event("morning", "")
    w._morning(66)
    assert pages[1][0].open_count == "4" and len(pages) == 2
