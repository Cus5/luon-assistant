"""물건 찾기: 꾸며 낸 상품 페이지로만 검사한다. 인터넷에 나가지 않는다."""

import io
import json
import socket
import sys
from datetime import datetime

import pytest
from PIL import Image

from assistant import shop
from assistant.skills import REGISTRY, run_skill, tool_definitions

shopping = sys.modules["jarvis_skill_shopping"]


def png(color="navy", size=(40, 30)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


def page(name, price, *, ld=True, brand="", rating=None, extra="", shown=None, site="", tagged=None):
    head = f'<meta property="og:title" content="{name} | 가게"><meta property="og:image" content="/img/{price}.png">'
    if site:
        head += f'<meta property="og:site_name" content="{site}">'
    if tagged:
        head += f'<meta property="product:price:amount" content="{tagged}">'
    if ld:
        node = {"@context": "https://schema.org", "@type": "Product", "name": name, "image": [f"/img/{price}.png"],
                "offers": {"@type": "Offer", "price": price, "priceCurrency": "KRW"}}
        if brand:
            node["brand"] = {"@type": "Brand", "name": brand}
        if rating:
            node["aggregateRating"] = {"ratingValue": rating[0], "reviewCount": rating[1]}
        head += f'<script type="application/ld+json">{json.dumps(node, ensure_ascii=False)}</script>'
    shown = price if shown is None else shown
    return f"<html><head><title>{name}</title>{head}</head><body><h1>{name}</h1><b>{shown:,}원</b> {extra}<script>var x='9,999,999원'</script></body></html>"


def web(pages):
    """주소 → 페이지 글. 사진 주소는 작은 그림을 돌려준다. 목록에 없는 주소는 거절한다."""
    asked = []

    def fetch(url, limit, accept="text/html"):
        asked.append(url)
        if "/img/" in url:
            return png(), "image/png", url
        if url not in pages:
            raise OSError("403")
        return pages[url].encode("utf-8"), "text/html; charset=utf-8", url

    fetch.asked = asked
    return fetch


def test_reads_name_price_photo_brand_and_rating_from_a_product_page():
    fetch = web({"https://shop.example/p/1": page("가짜 원목 침대", 149000, brand="가짜브랜드", rating=("4.5", 12), site="가짜몰")})
    [item] = shop.read("https://shop.example/p/1", fetch)
    assert (item.name, item.price, item.brand, item.mall) == ("가짜 원목 침대", 149000, "가짜브랜드", "가짜몰")
    assert item.review == "4.5 (12개)" and not item.unsure
    assert item.photo.size == (40, 30) and fetch.asked[1] == "https://shop.example/img/149000.png"


def test_page_without_structured_data_uses_preview_tags_and_the_price_next_to_the_name():
    fetch = web({"https://shop.example/p/2": page("가짜 패브릭 침대", 799000, ld=False, tagged=799000, extra="배송비 포함")})
    [item] = shop.read("https://shop.example/p/2", fetch)
    assert (item.name, item.price, item.shipping) == ("가짜 패브릭 침대", 799000, "값에 포함")
    assert item.mall == "shop.example"


def test_hidden_price_that_disagrees_with_the_shown_price_is_flagged():
    text = page("가짜 저상형 침대", 799000, ld=False, tagged=639000)
    [item] = shop.parse(text, "https://shop.example/p/3")
    assert (item.price, item.unsure) == (799000, True)
    same = shop.parse(page("가짜 저상형 침대", 799000, ld=False, tagged=799000), "https://shop.example/p/3")[0]
    assert (same.price, same.unsure) == (799000, False)


def test_price_range_and_foreign_currency_are_kept_as_written():
    node = {"@type": "Product", "name": "가짜 의자", "image": "a.png",
            "offers": {"@type": "AggregateOffer", "lowPrice": "39.90", "highPrice": 59, "priceCurrency": "USD"}}
    [item] = shop.parse(f'<script type="application/ld+json">{json.dumps(node)}</script>', "https://shop.example/c")
    assert (item.price, item.high, shop.money(item)) == (40, 59, ("40", " USD"))


def test_listing_page_gives_each_product_its_own_address():
    nodes = [{"@type": "Product", "name": f"가짜 상품 {i}", "image": f"/img/{i}.png", "url": f"/p/{i}",
              "offers": {"price": 1000 * i}} for i in range(1, 13)]
    text = f'<script type="application/ld+json">{json.dumps({"@type": "ItemList", "itemListElement": nodes})}</script>'
    items = shop.parse(text, "https://shop.example/list")
    assert len(items) == shop.MAX_ITEMS and items[2].url == "https://shop.example/p/3" and items[2].price == 3000


def test_pages_that_are_not_a_single_product_are_not_read_as_one():
    search = page("'후드티' 관련 상품 찾기", 90300, ld=False)                       # 값이 보여도 상품 표식이 없다
    group = search.replace("<head>", '<head><meta property="og:type" content="product.group">')
    empty = '<meta property="og:type" content="product"><meta property="og:title" content="가게 첫 화면">'
    for text in (search, group, empty):
        assert shop.parse(text, "https://shop.example/search") == []


def test_book_pages_are_read_like_products():
    node = {"@type": "Book", "name": "가짜 책", "image": "/img/cover.png", "offers": {"@type": "Offer", "price": "19800", "priceCurrency": "KRW"}}
    [item] = shop.parse(f'<script type="application/ld+json">{json.dumps(node, ensure_ascii=False)}</script>', "https://www.yes24.com/Product/Goods/1")
    assert (item.name, item.price, item.mall) == ("가짜 책", 19800, "예스24")
    tagged = '<meta property="og:type" content="books.book"><meta property="og:title" content="가짜 책 둘 | 지은이"><meta property="og:price" content="16200"><meta property="og:image" content="/c.png">'
    [item] = shop.parse(tagged, "https://www.aladin.co.kr/shop/wproduct.aspx?ItemId=1")
    assert (item.name, item.price, item.mall) == ("가짜 책 둘", 16200, "알라딘")


def test_mall_names_come_from_the_address():
    names = {"https://www.coupang.com/vp/products/1": "쿠팡", "https://emart.ssg.com/item/1": "이마트몰", "https://www.ssg.com/item/1": "SSG",
             "https://www.e-himart.co.kr/app/goods/1": "하이마트", "https://prod.danawa.com/info/?pcode=1": "다나와",
             "https://hottracks.kyobobook.co.kr/ht/1": "핫트랙스", "https://product.kyobobook.co.kr/detail/1": "교보문고",
             "https://www.samsung.com/sec/buds/": "삼성닷컴", "https://notcoupang.com/x": "notcoupang.com"}
    for url, name in names.items():
        assert shop.mall_name(url, "") == name
    assert "쿠팡" in shop.GUIDE and shop.GUIDE in REGISTRY["show_products"].description


def test_shop_that_refuses_reading_is_shown_from_search_results_and_marked(monkeypatch):
    monkeypatch.setattr(shop, "safe_url", lambda url: url if url.startswith("https://www.") else None)
    fetch = web({"https://www.a.example/1": page("가짜 마우스 가", 40000)})
    entries = [
        {"url": "https://www.coupang.com/vp/products/1", "name": "가짜 마우스 쿠팡", "price": 37830, "specs": [{"name": "연결", "value": "무선"}]},
        {"url": "https://www.a.example/1", "name": "AI가 준 다른 이름", "price": 1},                 # 읽히는 곳은 페이지의 것만 쓴다
        {"url": "https://www.11st.co.kr/products/2", "name": "가짜 마우스 11번가"},                   # 값은 모른다
        {"url": "https://www.gmarket.co.kr/item/3"},                                                 # 이름도 없으면 뺀다
        {"url": "http://127.0.0.1:8765/x", "name": "안쪽 주소"},                                     # 안전하지 않은 주소는 뺀다
        {"url": "https://www.oliveyoung.co.kr/4", "name": "가짜", "price": "공짜"},
    ]
    result = shop.gather("마우스", entries, ["연결"], fetch=fetch)
    first, second, third, fourth = result.items
    assert (first.name, first.price, first.source, first.mall, first.note) == ("가짜 마우스 쿠팡", 37830, "search", "쿠팡", "검색에 나온 값")
    assert first.photo is None and first.cell("연결") == "무선" and not first.sure
    assert (second.name, second.price, second.source, second.note) == ("가짜 마우스 가", 40000, "page", "")
    assert (third.mall, third.price, third.note, fourth.price) == ("11번가", None, "", None)
    assert result.best is second                                   # '가장 쌈'은 직접 읽은 값에만 붙는다
    assert result.indirect == ["쿠팡", "11번가", "올리브영"] and result.failed == ["G마켓", "127.0.0.1"]
    text = shop.report(result, True)
    assert "1번 가짜 마우스 쿠팡 / 37,830원 (검색에 나온 값) / 쿠팡" in text and "읽기를 막아" in text


def naver_answer(*rows):
    """네이버 쇼핑 검색의 답을 흉내 낸다. (이름, 값, 쇼핑몰, 그 밖의 칸)"""
    items = []
    for n, (title, price, mall, more) in enumerate(rows):
        items.append({"title": title, "link": f"https://shop.example/n/{n}", "image": f"https://shop.example/img/{price}.png",
                      "lprice": str(price), "hprice": "", "mallName": mall, "productId": str(n), "productType": "2",
                      "brand": "가짜상표", "maker": "가짜상표", "category1": "디지털/가전", "category2": "주변기기", "category3": "마우스", **more})
    return json.dumps({"total": len(items), "items": items}, ensure_ascii=False).encode("utf-8")


def test_naver_shopping_search_fills_the_table_with_photos_from_several_shops(monkeypatch):
    monkeypatch.setenv("NAVER_CLIENT_ID", "fake-id")
    monkeypatch.setenv("NAVER_CLIENT_SECRET", "fake-secret")
    asked = []

    def ask(query, keys):
        asked.append((query, keys))
        return naver_answer(
            ("가짜 <b>마우스</b> 가 &amp; 나", 30000, "11번가", {}),
            ("가짜 마우스 같은 가게 둘째", 20000, "11번가", {}),
            ("가짜 마우스 나", 50000, "G마켓", {"maker": "다른공장", "category4": "무선마우스"}),
            ("가짜 마우스 가격비교", 25000, "네이버", {"productType": "1", "hprice": "90000"}),
            ("가짜 마우스 중고", 1000, "옥션", {"productType": "4"}),
            ("가짜 마우스 값 없음", "", "SSG", {}),
            ("가짜 마우스 이상한 주소", 9000, "SSG", {"link": "javascript:alert(1)"}),
            ("가짜 마우스 비싼 것", 400000, "롯데온", {}),
        )
    fetch = web({"https://www.coupang.example/1": page("가짜 마우스 쿠팡 쪽", 45000)})
    result = shop.gather("마우스", [{"url": "https://www.coupang.example/1"}], ["연결"], search="무선 마우스", max_price=100000, ask=ask, fetch=fetch)

    assert asked == [("무선 마우스", ("fake-id", "fake-secret"))] and result.naver == "ok"
    assert [(item.name, item.price, item.mall, item.source) for item in result.items] == [
        ("가짜 마우스 같은 가게 둘째", 20000, "11번가", "naver"), ("가짜 마우스 가격비교", 25000, "네이버 가격비교", "naver"),
        ("가짜 마우스 가 & 나", 30000, "11번가", "naver"), ("가짜 마우스 쿠팡 쪽", 45000, "coupang.example", "page"),
        ("가짜 마우스 나", 50000, "G마켓", "naver")]
    compare, pick = result.items[1], result.items[4]
    assert compare.high == 90000 and all(item.photo is not None and item.sure and not item.note for item in result.items)
    assert (pick.brand, pick.cell("제조사"), pick.cell("분류")) == ("가짜상표", "다른공장", "무선마우스")
    assert result.best is result.items[0] and result.all_rows == ["파는 곳", "브랜드", "제조사", "분류"]
    assert "1번 가짜 마우스 같은 가게 둘째 / 20,000원 / 11번가" in shop.report(result, True)

    picked, state = shop.search_naver("무선 마우스", count=2, ask=ask, fetch=fetch)       # 자리가 모자라면 쇼핑몰마다 하나씩 먼저
    assert state == "ok" and [item.mall for item in picked] == ["11번가", "G마켓"]


def test_naver_search_without_a_working_key_says_so_and_never_raises(monkeypatch):
    import urllib.error
    fetch = web({"https://a.example/1": page("가짜 의자", 50000)})

    def refuse(code):
        def ask(query, keys):
            raise urllib.error.HTTPError("https://openapi.example", code, "no", {}, None)
        return ask

    monkeypatch.delenv("NAVER_CLIENT_ID", raising=False)
    monkeypatch.setenv("NAVER_CLIENT_SECRET", "fake-secret")                      # 하나만 있으면 없는 것
    result = shop.gather("의자", None, search="의자", ask=lambda *a: 1 / 0, fetch=fetch)
    assert result.naver == "nokey" and result.items == [] and "web_search" in shop.report(result, True)

    monkeypatch.setenv("NAVER_CLIENT_ID", "fake-id")
    for ask, state in [(refuse(401), "denied"), (refuse(429), "limit"), (refuse(500), "failed"), (lambda *a: b"<html>", "failed"),
                       (lambda *a: b'{"items": "x"}', "empty"), (lambda *a: naver_answer(("가짜", 1000, "옥션", {"productType": "7"})), "empty")]:
        result = shop.gather("의자", [{"url": "https://a.example/1"}], search="의자", ask=ask, fetch=fetch)
        text = shop.report(result, True)
        assert result.naver == state and [item.name for item in result.items] == ["가짜 의자"]      # 직접 찾은 것은 그대로 보인다
        assert shop.NAVER_TROUBLE[state] in text and "fake-secret" not in text and "fake-id" not in text
    assert shop.gather("의자", [{"url": "https://a.example/1"}], fetch=fetch).naver == ""           # 검색어가 없으면 부르지 않는다


def test_key_stays_on_the_fixed_address_and_the_skill_explains_both_ways(monkeypatch):
    assert shop.NAVER.startswith("https://openapi.naver.com/") and shop._Stay().redirect_request(None, None, 302, "", {}, "https://x.example") is None
    with_key, without = shopping.describe(True), shopping.describe(False)
    assert "search에 쇼핑 검색어" in with_key and "search에 쇼핑 검색어" not in without
    assert all(shop.GUIDE in text and "web_search" in text and "쿠팡" in text for text in (with_key, without))
    monkeypatch.setattr(shop, "BOARD", shop.Board())
    text, error = run_skill("show_products", {"title": "의자"}, ctx=None)
    assert not error and "search" in text


def test_junk_pages_never_raise():
    for text in ["", "<html>", "<script type='application/ld+json'>{broken</script>",
                 '<script type="application/ld+json">' + "[" * 5000 + "</script>",
                 '<script type="application/ld+json">{"@type":"Product","name":{"a":1},"offers":[1,2],"image":5}</script>',
                 '<meta property="og:title" content="">', "<meta property=og:title content=x>"]:
        assert shop.parse(text, "https://shop.example/x") == []
    assert shop.load_photo(b"not a picture") is None
    assert shop.read("https://shop.example/none", web({})) == []


def test_text_from_pages_is_flattened_to_one_short_line():
    assert shop.clean("  가\n나\t<b>\x00다\u202e  ") == "가 나 <b> 다"
    assert len(shop.clean("가" * 500)) == 120
    assert shop.clean({"name": "브랜드"}) == "브랜드" and shop.clean(None) == "" and shop.clean(True) == ""


def test_only_public_web_addresses_are_fetched(monkeypatch):
    table = {"shop.example": "93.184.216.34", "inside.example": "192.168.0.7", "loop.example": "127.0.0.1", "v6.example": "::1"}

    def lookup(host, port, **_):
        if host not in table:
            raise socket.gaierror
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (table[host], port))]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    assert shop.safe_url("https://shop.example/p/1#top") == "https://shop.example/p/1"
    for bad in ["http://inside.example/", "http://loop.example:8765/", "https://v6.example/", "https://nowhere.example/",
                "file:///C:/Users/x", "ftp://shop.example/", "https://user:pw@shop.example/", "https://shop.example:8443/",
                "javascript:alert(1)", "", None, 5, "https://" + "a" * 3000]:
        assert shop.safe_url(bad) is None
    with pytest.raises(ValueError):
        shop.fetch("http://loop.example/", 10)


def test_gather_sorts_by_price_keeps_ai_notes_and_reports_blocked_malls():
    fetch = web({
        "https://a.example/1": page("가짜 침대 가", 300000),
        "https://b.example/2": page("가짜 침대 나", 100000, extra="무료배송"),
        "https://c.example/3": page("가짜 침대 다", 200000),
    })
    entries = [
        {"url": "https://a.example/1", "specs": [{"name": "크기", "value": "120 × 200 cm"}, {"name": "", "value": "x"}], "good": ["튼튼해요"], "watch": "문자열"},
        {"url": "https://b.example/2", "specs": {"소재": "원목"}},
        "https://c.example/3", {"url": "https://www.ssg.com/item/9"}, {"url": "https://a.example/1"}, {"no": "url"}, 7,
    ]
    result = shop.gather("침대", entries, ["크기", "소재", "후기", "없는 칸"], "요약\n한 줄", fetch, datetime(2027, 1, 2, 13, 31))
    assert [item.price for item in result.items] == [100000, 200000, 300000]
    assert result.failed == ["SSG"] and result.summary == "요약 한 줄"
    assert result.all_rows == ["파는 곳", "크기", "소재", "배송비"]   # 값이 하나도 없는 줄은 빠진다
    first, last = result.items[0], result.items[2]
    assert (first.cell("소재"), first.cell("배송비"), first.cell("크기")) == ("원목", "무료", shop.UNKNOWN)
    assert (last.cell("크기"), last.good, last.watch) == ("120 × 200 cm", ["튼튼해요"], [])
    assert sum("/img/" not in url for url in fetch.asked) == 4   # 같은 주소는 한 번만, 잘못된 항목은 건너뛴다


def test_gather_reads_at_most_eight_addresses():
    pages = {f"https://shop.example/p/{i}": page(f"가짜 상품 {i}", 1000 + i) for i in range(20)}
    result = shop.gather("상품", list(pages), fetch=web(pages))
    assert len(result.items) == 8


def test_spoken_pick_is_handled_only_while_the_screen_is_open():
    board = shop.Board()
    board.result = shop.Result("침대", [shop.Item("https://a.example/1", "가"), shop.Item("https://a.example/2", "나")], [])
    assert board.heard("2번 자세히 보여 줘") is None     # 화면이 없으면 AI에게 넘긴다
    board.open = True
    assert board.heard("2번 자세히 보여 줘") == "2번을 열었어요." and board.take() == ("detail", 1)
    assert board.heard("첫 번째 거 보여 줘") == "1번을 열었어요." and board.take() == ("detail", 0)
    assert board.heard("두번째") == "2번을 열었어요." and board.take() == ("detail", 1)
    assert "없어요" in board.heard("5번 보여 줘") and board.take() is None
    assert board.heard("표로 돌아가 줘") and board.take() == ("back", None)
    for other in ["2번 타이머 꺼 줘", "오늘 날씨 어때", "이번 주 일정 알려 줘", "3번 버스 언제 와", "일번가 가는 길", "이번에는 의자 찾아 줘",
                  "이번 거 보여 줘", "한번 보여 줘", "두 번 보여 줘", "네 번 알려 줘"]:
        assert board.heard(other) is None and board.take() is None


def test_skill_shows_the_table_only_when_a_window_is_attached(monkeypatch):
    fetch = web({"https://a.example/1": page("가짜 책상", 50000), "https://b.example/2": page("가짜 책상 둘", 70000)})
    board = shop.Board()
    monkeypatch.setattr(shop, "BOARD", board)
    monkeypatch.setattr(shop, "gather", lambda *args, gather=shop.gather, **more: gather(*args, fetch=fetch, **more))
    args = {"title": "책상", "items": [{"url": "https://a.example/1"}, {"url": "https://b.example/2"}]}

    text, error = run_skill("show_products", args, ctx=None)
    assert not error and "화면이 없습니다" in text and board.take() is None
    assert "1번 가짜 책상 / 50,000원" in text and "2번 가짜 책상 둘 / 70,000원" in text

    board.attached = True
    text, error = run_skill("show_products", args, ctx=None)
    kind, result = board.take()
    assert not error and "비교표를 띄웠습니다" in text and kind == "show" and len(result.items) == 2

    class Phone:
        origin = "remote"
    text, _ = run_skill("show_products", args, ctx=Phone())
    assert "화면이 없습니다" in text and board.take() is None    # 휴대폰에서 온 요청은 PC 화면을 덮지 않는다

    text, _ = run_skill("show_product_detail", {"number": 2}, ctx=None)
    assert "2번 가짜 책상 둘" in text and board.take() == ("detail", 1)
    assert "없습니다" in run_skill("show_product_detail", {"number": 9}, ctx=None)[0] and board.take() is None

    text, _ = run_skill("show_products", {"title": "책상", "items": [{"url": "https://blocked.example/1"}]}, ctx=None)
    assert "하나도 읽지 못했습니다" in text and board.take() is None


def test_tool_definition_has_no_open_ended_objects():
    entry = next(tool for tool in tool_definitions() if tool["name"] == "show_products")

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node.get("properties"), node
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(entry["input_schema"])
    assert REGISTRY["show_products"].confirm is None and shopping.show_products
