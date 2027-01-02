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
    fetch = web({"https://shop.example/p/2": page("가짜 패브릭 침대", 799000, ld=False, extra="배송비 포함")})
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
    monkeypatch.setattr(shop, "gather", lambda *args, gather=shop.gather: gather(*args, fetch=fetch))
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
