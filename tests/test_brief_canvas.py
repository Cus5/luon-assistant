from datetime import datetime
from types import SimpleNamespace
import tkinter as tk
import pytest

from ui.briefing import accounts, UNKNOWN, KST
from ui.brief_canvas import BriefCanvas

NOW = datetime(2027, 1, 2, 8, tzinfo=KST)


def sample(**extra):
    return accounts(dict(as_of=NOW.isoformat(), accounts=[dict(currency="KRW", **extra)]), NOW)[0]


def test_fields():
    for name in ("a"*21, "<script>", "이름\n", "a\tb", 1234):
        p = sample(fills=[dict(name=name, side="SECRET", time="44:09")])
        assert p.fills[0][:3] == (UNKNOWN, "종목 1", UNKNOWN)
    p = sample(total=0, holdings=[dict(value=1, profit=1),dict(value=-1,profit=-2)])
    assert all(row[-2:] == (None,None) for row in p.holdings)
    assert p.note == ""
    assert accounts({"as_of":"invalid"},NOW) == []


def test_priorities():
    for n,word in [(5,"줄었어요"), (10,"같아요"), (20,"늘었어요")]:
        assert word in sample(total=n,history=[dict(date="2027-01-01",total=10)]).note
    a = dict(currency="KRW",total=100,holdings=[dict(name="가상",value=90,profit=-10)])
    data = dict(accounts=[a], as_of=NOW.isoformat())
    assert accounts(data,NOW)[0].checks[0][0] == "가상"
    data.update(delayed=True, recent_error=True, open_orders=2)
    checks = accounts(data,NOW)[0].checks
    assert len(checks)==3 and checks[0][2] and checks[1][2] and "미체결" in checks[2][0]


def test_counts_are_local_to_selected_account():
    first,second,third = accounts(dict(as_of=NOW.isoformat(),open_orders=4,previous_fills=6,accounts=[
        dict(currency="KRW",orders=[dict(name="가상",quantity=2,limit=30)],fills=[{}]),
        dict(orders=[],fills=[]),dict(total=100)]),NOW)
    assert first.orders[0][-2:] == ("2주","30원")
    assert (first.open_count,first.fill_count)==("1","1")
    assert (second.open_count,second.fill_count)==("0","0")
    assert not any("미체결" in title for title,_,_ in second.checks)
    assert (third.open_count,third.fill_count)==(UNKNOWN,UNKNOWN)


def test_canvas():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("needs Tk display")
    root.withdraw()
    try:
        host = SimpleNamespace(root=root,ko="맑은 고딕")
        page = sample(total=1234500, stocks=984500,cash=250000,unrealized=1234,previous_realized=-234,
                      history=[dict(date="2027-01-01",total=1200000)],
                      holdings=[dict(name="가상전자",quantity=12,value=50000,profit=100)]*51,
                      fills=[dict(name="가상전자",quantity=2,price=500,time="10:32",side="buy")])
        assert len(page.holdings)==50
        canvas = host.brief = BriefCanvas(host,[page,sample(total=0)])
        for w,h in [(1920,1080),(1366,768),(446,616)]:
            canvas.winfo_width = lambda:w
            canvas.winfo_height = lambda:h
            canvas.paint()
            if w==446:
                for item in canvas.find_all():
                    if canvas.type(item)=="text" and 148 <= canvas.coords(item)[1] <= 522:
                        _,top,_,bottom = canvas.bbox(item)
                        assert top>=148 and bottom<=522
            assert canvas.limit>0
            canvas.move(1)
            assert canvas.offset>0
            for item in canvas.find_all():
                if canvas.type(item)=="text":
                    left,_,right,_ = canvas.bbox(item)
                    assert left >= 0 and right <= w
                    assert not canvas.itemcget(item,"width").strip("0.")
            canvas.key(SimpleNamespace(keysym="Right"))
            assert canvas.index==1 and not canvas.offset
            canvas.key(SimpleNamespace(keysym="Left"))
        assert canvas.key(SimpleNamespace(keysym="Escape"))=="break"
        assert host.brief is None
    finally:
        root.destroy()
