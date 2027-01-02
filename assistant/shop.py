"""물건 찾기: 쇼핑몰 상품 페이지에서 이름, 값, 사진을 읽어 비교할 자료로 만든다.

링크 미리보기가 하듯이 페이지가 공개해 둔 표식(og 태그, JSON-LD 상품 정보)과 보이는 글만 읽는다.
로그인, 장바구니, 결제는 하지 않는다. 읽지 못한 항목은 지어내지 않고 비워 둔다.
"""

from __future__ import annotations

import html
import io
import ipaddress
import json
import os
import re
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime

AGENT = "Mozilla/5.0 (compatible; LuonAssistant/1.0; personal desktop assistant link preview)"
PAGE_LIMIT, PHOTO_LIMIT = 3_000_000, 6_000_000
MAX_URLS, MAX_ITEMS, MAX_ROWS = 8, 8, 4
TIMEOUT = 12
UNKNOWN = "확인 못 함"
# 주소로 쇼핑몰 이름을 알아낸다. 더 구체적인 주소를 앞에 둔다.
MALLS = {
    "coupang.com": "쿠팡", "11st.co.kr": "11번가", "gmarket.co.kr": "G마켓", "auction.co.kr": "옥션",
    "emart.ssg.com": "이마트몰", "ssg.com": "SSG", "lotteon.com": "롯데온",
    "smartstore.naver.com": "네이버 스마트스토어", "brand.naver.com": "네이버 브랜드스토어", "shopping.naver.com": "네이버 쇼핑",
    "danawa.com": "다나와", "enuri.com": "에누리", "e-himart.co.kr": "하이마트",
    "samsung.com": "삼성닷컴", "lge.co.kr": "LG전자", "apple.com": "애플",
    "ohou.se": "오늘의집", "hanssem.com": "한샘몰", "ikea.com": "이케아", "costco.co.kr": "코스트코",
    "musinsa.com": "무신사", "29cm.co.kr": "29CM", "wconcept.co.kr": "W컨셉",
    "oliveyoung.co.kr": "올리브영", "kurly.com": "컬리",
    "yes24.com": "예스24", "aladin.co.kr": "알라딘", "hottracks.kyobobook.co.kr": "핫트랙스", "kyobobook.co.kr": "교보문고",
}
# AI에게 알려 주는 것: 물건 종류마다 어디서 찾으면 좋은지. 스킬 설명에 그대로 들어간다.
GUIDE = ("가구와 인테리어는 오늘의집, 한샘몰, 이케아, 코스트코. 가전과 컴퓨터와 디지털 기기는 다나와, 하이마트, 삼성닷컴이나 LG전자 같은 "
         "만든 회사의 공식몰. 옷과 신발과 가방은 무신사, 29CM, W컨셉. 화장품은 올리브영. 먹을거리와 생활용품은 컬리, 이마트몰. "
         "책은 예스24, 알라딘, 교보문고. 어떤 물건이든 쿠팡은 한 곳 넣고, 11번가나 G마켓 같은 오픈마켓도 함께 본다.")
KINDS = ("Product", "Book", "IndividualProduct")
NAVER = "https://openapi.naver.com/v1/search/shop.json"   # 네이버 쇼핑 검색. .env의 NAVER_CLIENT_ID, NAVER_CLIENT_SECRET이 있어야 쓴다.
NAVER_ROWS = ("제조사", "분류")
WON = re.compile(r"(?<![\d,.])(\d{1,3}(?:,\d{3})+|\d{4,9})\s*원")


@dataclass
class Item:
    url: str
    name: str = ""
    price: int | None = None
    high: int | None = None          # 값이 범위로 적혀 있을 때의 높은 쪽
    currency: str = "KRW"
    unsure: bool = False             # 페이지 안에서 값이 서로 달라 확인이 필요함
    mall: str = ""
    brand: str = ""
    rating: float | None = None
    reviews: int | None = None
    shipping: str = ""
    photo_url: str = ""
    photo: object = None             # PIL 이미지. 화면에만 쓰고 저장하지 않는다.
    source: str = "page"             # "page": 상품 페이지를 직접 읽음. "naver": 네이버 쇼핑 검색에서 받음.
                                     # "search": 쇼핑몰이 읽기를 막아 AI가 검색 결과에서 본 것만 앎
    specs: dict = field(default_factory=dict)   # AI가 검색 결과를 보고 정리한 칸
    good: list = field(default_factory=list)
    watch: list = field(default_factory=list)

    @property
    def review(self) -> str:
        if self.rating is None:
            return ""
        return f"{self.rating:.1f}" + (f" ({self.reviews:,}개)" if self.reviews else "")

    @property
    def sure(self) -> bool:
        """값을 페이지나 네이버 쇼핑에서 직접, 어긋남 없이 받았다."""
        return self.price is not None and self.source != "search" and not self.unsure

    @property
    def note(self) -> str:
        """값 옆에 붙이는 짧은 말."""
        if self.source == "search":
            return "검색에 나온 값" if self.price is not None else ""
        return "값 확인 필요" if self.unsure else ""

    def cell(self, row: str) -> str:
        built_in = {"파는 곳": self.mall, "브랜드": self.brand, "배송비": self.shipping, "후기": self.review}
        return built_in.get(row) or self.specs.get(row) or UNKNOWN


@dataclass
class Result:
    title: str
    items: list
    rows: list
    summary: str = ""
    at: datetime = field(default_factory=datetime.now)
    failed: list = field(default_factory=list)   # 읽지 못해 뺀 쇼핑몰 이름
    naver: str = ""                  # 네이버 쇼핑 검색: ""(안 씀), "ok", "empty", "nokey", "denied", "limit", "failed"

    @property
    def indirect(self) -> list:
        """직접 읽지 못해 검색에 나온 것만 보여 주는 쇼핑몰 이름."""
        return list(dict.fromkeys(item.mall for item in self.items if item.source == "search"))

    @property
    def best(self):
        """직접 읽은 값 가운데 가장 싼 물건. 없으면 None."""
        return next((item for item in self.items if item.sure), None)

    @property
    def all_rows(self) -> list:
        """표의 줄. 어느 물건에도 값이 없는 줄은 뺀다."""
        rows = ["파는 곳", "브랜드", *[r for r in self.rows if r not in ("파는 곳", "브랜드", "배송비", "후기")], "배송비", "후기"]
        return [r for r in rows if any(item.cell(r) != UNKNOWN for item in self.items)]


class Board:
    """스킬(일하는 쪽)이 찾은 것을 창(그리는 쪽)에 넘기는 곳. 창은 틈틈이 take()로 가져간다."""

    def __init__(self):
        self._lock = threading.Lock()
        self._orders: list = []
        self.attached = False   # 그려 줄 창이 있다
        self.open = False       # 물건 찾기 화면이 떠 있다
        self.result: Result | None = None

    def post(self, kind: str, value=None) -> None:
        with self._lock:
            if kind == "show":
                self.result = value
            self._orders.append((kind, value))

    def take(self):
        with self._lock:
            return self._orders.pop(0) if self._orders else None

    def heard(self, text: str) -> str | None:
        """화면이 떠 있는 동안 "2번 자세히" 같은 말을 AI를 거치지 않고 처리한다. 처리했으면 알릴 말을 돌려준다."""
        if not (self.open and self.result):
            return None
        said = re.sub(r"[\s.!?~]+", "", text)
        if re.fullmatch(r"(표|비교|목록)(로|으로)?(돌아가|보여|볼래|돌아갈래).*|뒤로(가|가기|가줘)?", said):
            self.post("back")
            return "비교표로 돌아왔어요."
        number = pick_number(said)
        if number is None:
            return None
        if not 1 <= number <= len(self.result.items):
            return f"{number}번은 없어요. 1번부터 {len(self.result.items)}번까지 있어요."
        self.post("detail", number - 1)
        return f"{number}번을 열었어요."


BOARD = Board()
COUNT = {"첫": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8}
AFTER = r"(것|거|꺼|제품|물건|상품)?(을|를|이|가|으로|로)?(자세히|보여|열어|골라|선택|볼래|알려|어때|할게|$).*"
PICK = re.compile(rf"(?:(\d)번(?:째)?|({'|'.join(COUNT)})번째){AFTER}")


def pick_number(said: str) -> int | None:
    """띄어쓰기를 뺀 말에서 "2번 자세히", "두 번째 거 보여 줘"의 번호를 읽는다. "한번 보여 줘" 같은 말은 번호가 아니다."""
    m = PICK.fullmatch(said)
    if not m:
        return None
    return int(m.group(1)) if m.group(1) else COUNT[m.group(2)]


# ---------------------------------------------------------------- 주소 확인과 가져오기

def safe_url(url) -> str | None:
    """바깥 인터넷의 http(s) 주소만 통과시킨다. 이 컴퓨터나 집 안 기기의 주소는 막는다."""
    if not isinstance(url, str) or len(url) > 2000:
        return None
    try:
        parts = urllib.parse.urlsplit(url.strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
        return None
    if port not in (None, 80, 443):
        return None
    try:
        found = socket.getaddrinfo(host, port or 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return None
    if not found or not all(ipaddress.ip_address(entry[4][0].split("%")[0]).is_global for entry in found):
        return None
    return urllib.parse.urlunsplit(parts._replace(fragment=""))


class _Careful(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not safe_url(newurl):
            raise urllib.error.HTTPError(newurl, code, "막힌 주소로 넘기려 했습니다", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, limit: int, accept: str = "text/html,application/xhtml+xml") -> tuple[bytes, str, str]:
    """(내용, 종류, 실제 주소). 주소가 안전하지 않거나 가져오지 못하면 예외."""
    checked = safe_url(url)
    if not checked:
        raise ValueError("열 수 없는 주소입니다")
    quoted = urllib.parse.quote(checked, safe=":/?#[]@!$&'()*+,;=%~")
    request = urllib.request.Request(quoted, headers={"User-Agent": AGENT, "Accept": accept, "Accept-Language": "ko-KR,ko;q=0.9"})
    with urllib.request.build_opener(_Careful()).open(request, timeout=TIMEOUT) as response:
        return response.read(limit), response.headers.get("Content-Type", ""), response.geturl()


# ---------------------------------------------------------------- 페이지 읽기

def clean(value, limit: int = 120) -> str:
    """한 줄짜리 글로 만든다. 화면과 AI에게 넘기는 글은 모두 이것을 거친다."""
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    if isinstance(value, dict):
        value = value.get("name") or value.get("@id") or ""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ""
    text = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u2028-\u202f\ufeff]", " ", html.unescape(str(value)))).strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        m = re.fullmatch(r"\s*(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*(원|KRW)?\s*", value)
        if m:
            return float(m.group(1).replace(",", "") + (m.group(2) or ""))
    return None


def amount(value) -> int | None:
    n = number(value)
    return round(n) if n is not None and 0 < n < 10_000_000_000 else None


def decode(raw: bytes, kind: str) -> str:
    m = re.search(r"charset=([\w-]+)", kind, re.I) or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", raw[:4000], re.I)
    name = (m.group(1).decode() if m and isinstance(m.group(1), bytes) else m.group(1) if m else "utf-8").lower()
    for codec in (name, "utf-8", "cp949"):
        try:
            return raw.decode(codec)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "replace")


def metas(page: str) -> dict:
    found = {}
    for tag in re.findall(r"<meta\b[^>]*>", page, re.I):
        attrs = {k.lower(): v[1:-1] for k, v in re.findall(r"([\w:-]+)\s*=\s*(\"[^\"]*\"|'[^']*')", tag)}
        key = attrs.get("property") or attrs.get("name") or attrs.get("itemprop")
        if key and attrs.get("content") and key.lower() not in found:
            found[key.lower()] = attrs["content"]
    return found


def products(page: str) -> list:
    """JSON-LD에서 상품(Product) 항목을 찾는다. 상품 안에 든 다른 상품(추천 등)은 세지 않는다."""
    out = []

    def walk(node, depth=0):
        if depth > 8 or len(out) >= 40:
            return
        if isinstance(node, list):
            for child in node[:200]:
                walk(child, depth + 1)
        elif isinstance(node, dict):
            kind = node.get("@type")
            if kind in KINDS or (isinstance(kind, list) and any(k in KINDS for k in kind)):
                out.append(node)
                return
            for child in node.values():
                if isinstance(child, (dict, list)):
                    walk(child, depth + 1)

    for block in re.findall(r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", page, re.S | re.I):
        try:
            walk(json.loads(block.strip(), strict=False))
        except (ValueError, RecursionError):
            continue
    return out


def visible(page: str) -> str:
    text = re.sub(r"<(script|style|noscript|template|svg)\b.*?</\1>", " ", page, flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text)))


def mall_name(url: str, site: str = "") -> str:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    for domain, name in MALLS.items():
        if host == domain or host.endswith("." + domain):
            return name
    return clean(site, 24) or host.removeprefix("www.")


def _offer(node) -> tuple[int | None, int | None, str]:
    offers = node.get("offers")
    if isinstance(offers, list):
        offers = next((o for o in offers if isinstance(o, dict)), None)
    if not isinstance(offers, dict):
        return None, None, ""
    low = amount(offers.get("price")) or amount(offers.get("lowPrice"))
    high = amount(offers.get("highPrice"))
    return low, high if low and high and high > low else None, clean(offers.get("priceCurrency"), 6)


def _picture(value, base: str) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    if isinstance(value, dict):
        value = value.get("url") or value.get("contentUrl") or ""
    return urllib.parse.urljoin(base, value.strip()) if isinstance(value, str) and value.strip() else ""


def _shown_price(text: str, name: str) -> tuple[int | None, str]:
    """보이는 글에서 상품 이름 바로 뒤에 나오는 값과, 그 옆에 적힌 배송비 말을 찾는다."""
    key = name[:24]
    start = 0
    while key:
        at = text.find(key, start)
        if at < 0:
            break
        m = WON.search(text, at + len(key), at + len(key) + 400)
        if m:
            near = text[m.end():m.end() + 120]
            ship = "값에 포함" if "배송비 포함" in near else "무료" if re.search(r"무료\s?배송|배송비\s?무료", near) else ""
            return amount(m.group(1)), ship
        start = at + len(key)
    return None, ""


def parse(page: str, url: str) -> list:
    """페이지 하나에서 상품을 읽는다. 상품 한 개짜리 쪽이면 하나, 목록 쪽이면 여러 개가 나온다."""
    meta, found = metas(page), products(page)
    site = meta.get("og:site_name", "")
    if len(found) > 1:   # 목록 쪽: 이름과 사진이 있는 것만, 각자의 주소로
        items = []
        for node in found:
            offers = node.get("offers") if isinstance(node.get("offers"), dict) else {}
            name, link = clean(node.get("name")), _picture(node.get("url") or offers.get("url"), url)
            photo = _picture(node.get("image"), url)
            low, high, currency = _offer(node)
            if not (name and photo and low and link.startswith(("http://", "https://")) and link != url):
                continue
            items.append(_finish(Item(url=link, name=name, price=low, high=high, currency=currency or "KRW",
                                      photo_url=photo, mall=mall_name(url, site)), node))
            if len(items) >= MAX_ITEMS:
                break
        if items:
            return items
    node = found[0] if found else {}
    name = clean(node.get("name")) or clean(re.split(r"\s+[|:]\s+", meta.get("og:title", ""))[0])
    if not name:
        return []
    low, high, currency = _offer(node)
    tagged = next((n for n in (amount(meta.get(key)) for key in ("product:price:amount", "og:price:amount", "og:price")) if n), None)
    if not (found or tagged or meta.get("og:type", "").lower() in ("product", "product.item", "og:product", "books.book")):
        return []   # 상품 표식이 없는 쪽(검색 결과, 첫 화면, 안내문)은 상품으로 읽지 않는다
    text = visible(page)
    shown, shipping = _shown_price(text, name)
    price = low or tagged
    unsure = False
    if price and shown and shown != price and f"{price:,}" not in text:
        price, unsure, high = shown, True, None   # 숨은 표식과 보이는 값이 다르면 보이는 값을 쓰고 표시해 둔다
    elif not price:
        price = shown
    item = Item(url=url, name=name, price=price, high=high, unsure=unsure, shipping=shipping,
                currency=currency or clean(meta.get("product:price:currency"), 6) or "KRW",
                photo_url=_picture(node.get("image"), url) or _picture(meta.get("og:image", ""), url),
                mall=mall_name(url, site), brand=clean(meta.get("product:brand"), 30))
    if item.price is None and not item.photo_url:
        return []   # 값도 사진도 없으면 비교할 것이 없다
    return [_finish(item, node)]


def _finish(item: Item, node: dict) -> Item:
    item.brand = clean(node.get("brand"), 30) or item.brand
    rating = node.get("aggregateRating")
    if isinstance(rating, dict):
        value = number(rating.get("ratingValue"))
        if value is not None and 0 < value <= 5:
            item.rating = value
            count = number(rating.get("reviewCount")) or number(rating.get("ratingCount"))
            item.reviews = int(count) if count and count < 100_000_000 else None
    return item


def load_photo(raw: bytes):
    """사진을 화면용으로 줄여 연다. 너무 크거나 사진이 아니면 None."""
    from PIL import Image
    try:
        image = Image.open(io.BytesIO(raw))
        if image.format not in ("JPEG", "PNG", "WEBP", "GIF") or image.width * image.height > 40_000_000:
            return None
        image.draft("RGB", (900, 900))
        image = image.convert("RGBA")
        image.thumbnail((900, 900))
        flat = Image.new("RGB", image.size, "white")
        flat.paste(image, mask=image.getchannel("A"))
        return flat
    except Exception:
        return None


def read(url: str, fetch=fetch) -> list:
    """주소 하나를 읽어 상품 목록으로. 못 읽으면 빈 목록."""
    try:
        raw, kind, final = fetch(url, PAGE_LIMIT)
    except Exception:
        return []
    items = parse(decode(raw, kind), final if isinstance(final, str) and final.startswith("http") else url)
    for item in items[:MAX_ITEMS]:
        if item.photo_url:
            try:
                item.photo = load_photo(fetch(item.photo_url, PHOTO_LIMIT, "image/*")[0])
            except Exception:
                item.photo = None
    return items


# ---------------------------------------------------------------- 네이버 쇼핑 검색

def naver_keys() -> tuple[str, str] | None:
    """.env에 적어 둔 네이버 검색 키. 둘 다 있어야 쓴다. 값은 어디에도 찍지 않는다."""
    pair = os.environ.get("NAVER_CLIENT_ID", "").strip(), os.environ.get("NAVER_CLIENT_SECRET", "").strip()
    return pair if all(pair) else None


class _Stay(urllib.request.HTTPRedirectHandler):
    """키를 실은 요청은 다른 주소로 따라가지 않는다."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def ask_naver(query: str, keys: tuple[str, str]) -> bytes:
    """네이버 쇼핑 검색 한 번. 키는 네이버의 정해진 주소로만 보낸다."""
    url = NAVER + "?" + urllib.parse.urlencode({"query": query, "display": 40})
    request = urllib.request.Request(url, headers={"X-Naver-Client-Id": keys[0], "X-Naver-Client-Secret": keys[1], "User-Agent": AGENT})
    with urllib.request.build_opener(_Stay()).open(request, timeout=TIMEOUT) as response:
        return response.read(PAGE_LIMIT)


def _naver_item(entry) -> Item | None:
    """검색 결과 한 줄을 상품으로. 중고, 단종, 판매 예정이거나 이름, 값, 주소가 없으면 None."""
    if not isinstance(entry, dict):
        return None
    kind = number(entry.get("productType"))
    if kind is not None and not 1 <= kind <= 3:
        return None
    name = clean(re.sub(r"<[^>]*>", "", html.unescape(str(entry.get("title") or ""))))
    price, link = amount(entry.get("lprice")), entry.get("link")
    if len(name) < 2 or not price or not isinstance(link, str) or len(link) > 2000:
        return None
    if urllib.parse.urlsplit(link.strip()).scheme not in ("http", "https"):
        return None
    high = amount(entry.get("hprice"))
    mall = clean(entry.get("mallName"), 20)
    brand, maker = clean(entry.get("brand"), 30), clean(entry.get("maker"), 30)
    image = entry.get("image")
    item = Item(url=link.strip(), name=name, price=price, high=high if high and high > price else None,
                mall="네이버 가격비교" if mall == "네이버" else mall or mall_name(link), brand=brand or maker,
                photo_url=image.strip() if isinstance(image, str) else "", source="naver")
    kinds = [text for text in (clean(entry.get(f"category{n}"), 20) for n in (4, 3, 2, 1)) if text]
    if kinds:
        item.specs["분류"] = kinds[0]
    if maker and brand and maker != brand:
        item.specs["제조사"] = maker
    return item


def search_naver(query, count: int = 6, max_price=None, ask=ask_naver, fetch=fetch) -> tuple[list, str]:
    """네이버 쇼핑에서 찾아 (상품들, 상태). 쇼핑몰이 겹치지 않게 먼저 고른다. 키가 없거나 실패하면 빈 목록과 까닭."""
    query, keys = clean(query, 60), naver_keys()
    if not query:
        return [], ""
    if not keys:
        return [], "nokey"
    try:
        found = json.loads(ask(query, keys).decode("utf-8", "replace")).get("items")
    except urllib.error.HTTPError as error:
        return [], {401: "denied", 403: "denied", 429: "limit"}.get(error.code, "failed")
    except Exception:
        return [], "failed"
    limit = max_price if isinstance(max_price, (int, float)) and not isinstance(max_price, bool) and max_price > 0 else None
    items, seen = [], set()
    for entry in found[:100] if isinstance(found, list) else []:
        item = _naver_item(entry)
        if item and item.url not in seen and (limit is None or item.price <= limit):
            seen.add(item.url)
            items.append(item)
    picked, malls = [], set()
    for item in items:                       # 먼저 쇼핑몰마다 하나씩
        if item.mall not in malls and len(picked) < count:
            malls.add(item.mall)
            picked.append(item)
    picked += [item for item in items if item not in picked][:max(0, count - len(picked))]

    def photo(item):
        try:
            item.photo = load_photo(fetch(item.photo_url, PHOTO_LIMIT, "image/*")[0]) if item.photo_url else None
        except Exception:
            item.photo = None
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(photo, picked))
    return picked, "ok" if picked else "empty"


def _notes(entry: dict, item: Item) -> None:
    specs = entry.get("specs")
    if isinstance(specs, dict):
        specs = [{"name": key, "value": value} for key, value in specs.items()]
    for spec in specs[:8] if isinstance(specs, list) else []:
        if isinstance(spec, dict):
            key, value = clean(spec.get("name"), 12), clean(spec.get("value"), 40)
            if key and value:
                item.specs[key] = value
    for name in ("good", "watch"):
        values = entry.get(name)
        if isinstance(values, list):
            setattr(item, name, [text for text in (clean(v, 60) for v in values[:3]) if text])


def _from_search(entry: dict):
    """쇼핑몰이 읽기를 막았을 때, AI가 검색 결과에서 본 이름과 값으로 자리를 만든다. 사진은 없고, 검색에 나온 값이라고 표시된다."""
    name, url = clean(entry.get("name")), entry["url"].strip()
    if len(name) < 2 or not safe_url(url):
        return None
    price = entry.get("price")
    return Item(url=url, name=name, price=amount(price) if isinstance(price, (int, float, str)) else None,
                mall=mall_name(url), source="search")


def gather(title, entries=None, rows=None, summary="", fetch=fetch, now=None, search="", max_price=None, ask=ask_naver) -> Result:
    """네이버 쇼핑에서 찾은 것과 AI가 찾아 준 주소들을 값이 싼 순서로 정리한다. 사진과 값은 받아 온 것만 쓴다."""
    wanted, seen = [], set()
    for entry in entries if isinstance(entries, list) else []:
        entry = {"url": entry} if isinstance(entry, str) else entry
        url = entry.get("url") if isinstance(entry, dict) else None
        if isinstance(url, str) and url.strip() and url.strip() not in seen and len(wanted) < MAX_URLS:
            seen.add(url.strip())
            wanted.append(entry)
    with ThreadPoolExecutor(max_workers=5) as pool:  # 네이버 검색과 상품 페이지 읽기를 함께 한다
        asked = pool.submit(search_naver, search, max(2, min(6, MAX_ITEMS - len(wanted))), max_price, ask, fetch) if search else None
        pages = list(pool.map(lambda entry: read(entry["url"].strip(), fetch), wanted))
        items, state = asked.result() if asked else ([], "")
    failed, known = [], {item.url for item in items}
    for entry, found in zip(wanted, pages):
        if not found:
            shown = _from_search(entry)
            if shown:
                found = [shown]
            else:
                failed.append(mall_name(entry["url"]) or "알 수 없는 곳")
                continue
        if len(found) == 1:
            _notes(entry, found[0])
        for item in found:
            if item.url not in known:
                known.add(item.url)
                items.append(item)
    items.sort(key=lambda item: (item.price is None, item.price or 0))
    rows = [text for text in (clean(r, 12) for r in rows if isinstance(rows, list)) if text] if isinstance(rows, list) else []
    if state == "ok":
        rows += NAVER_ROWS
    return Result(title=clean(title, 30) or "물건", items=items[:MAX_ITEMS], rows=list(dict.fromkeys(rows))[:MAX_ROWS],
                  summary=clean(summary, 150), at=now or datetime.now(), failed=list(dict.fromkeys(failed)), naver=state)


def money(item: Item, value: int | None = None) -> tuple[str, str]:
    """(숫자, 단위). 값이 없으면 ("", "값 확인 못 함")."""
    value = item.price if value is None else value
    if value is None:
        return "", "값 " + UNKNOWN
    return f"{value:,}", "원" if item.currency.upper() in ("KRW", "WON", "") else " " + item.currency.upper()


NAVER_TROUBLE = {
    "nokey": "네이버 쇼핑 키가 없어 search로는 찾지 못했습니다. web_search로 상품 페이지 주소를 찾아 items에 넣어 다시 부르세요.",
    "denied": "네이버 쇼핑 키가 맞지 않아 search로는 찾지 못했습니다. 사용자에게 .env의 네이버 키를 확인해 달라고 알리고, "
              "web_search로 상품 페이지 주소를 찾아 items에 넣어 다시 부르세요.",
    "limit": "네이버 쇼핑 검색의 오늘 한도를 다 써서 search로는 찾지 못했습니다. web_search로 상품 페이지 주소를 찾아 items에 넣어 다시 부르세요.",
    "failed": "네이버 쇼핑 검색에 실패했습니다. web_search로 상품 페이지 주소를 찾아 items에 넣어 다시 부르세요.",
    "empty": "네이버 쇼핑에서 그 검색어로 나온 상품이 없습니다. 검색어를 더 짧게 바꾸거나 값 한도를 풀어 다시 해 보세요.",
}


def report(result: Result, shown: bool) -> str:
    """AI에게 돌려줄 글. 표에 띄운 것과 같은 내용이다."""
    trouble = NAVER_TROUBLE.get(result.naver, "")
    if not result.items:
        return trouble or ("상품 페이지를 하나도 읽지 못했습니다. 쇼핑몰이 읽기를 막았거나 상품 한 개짜리 쪽 주소가 아닙니다. "
                           "다른 쇼핑몰의 상품 페이지 주소로 다시 해 보세요.")
    lines = []
    for i, item in enumerate(result.items, 1):
        digits, unit = money(item)
        parts = [f"{i}번 {item.name}", digits + unit + (f" ({item.note})" if item.note else ""), item.mall]
        parts += [p for p in (item.brand, "배송비 " + item.shipping if item.shipping else "", "후기 " + item.review if item.review else "") if p]
        lines.append(" / ".join(parts))
    head = ("화면에 사진과 비교표를 띄웠습니다. 표 내용을 하나하나 읽지 말고, 가장 싼 것과 눈에 띄는 차이만 한두 문장으로 말하세요. "
            "사용자는 \"2번 자세히\"라고 말하거나 사진을 눌러 하나를 자세히 볼 수 있습니다."
            if shown else "표를 띄울 화면이 없습니다. 아래 내용을 말로 짧게 알려 주세요.")
    tail = f"\n읽지 못한 곳: {', '.join(result.failed)}" if result.failed else ""
    if result.indirect:
        tail += (f"\n{', '.join(result.indirect)}은(는) 쇼핑몰이 읽기를 막아 사진 없이 검색에 나온 이름과 값만 띄웠습니다. "
                 "그 값은 지금과 다를 수 있다고 한마디 덧붙이세요.")
    return head + "\n값이 싼 순서:\n" + "\n".join(lines) + tail + ("\n" + trouble if trouble else "")
