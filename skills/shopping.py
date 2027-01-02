"""물건 찾기 스킬: 상품 페이지들을 읽어 사진과 비교표를 화면에 띄운다. 결제는 하지 않는다."""

from assistant import shop
from assistant.skills import skill


@skill(
    "show_products",
    "사용자가 어떤 물건을 찾아 달라, 추천해 달라, 비교해 달라고 하면 쓴다. 먼저 web_search로 그 물건에 알맞은 쇼핑몰들의 "
    "상품 페이지(상품 하나만 있는 쪽) 주소를 네 개에서 여섯 개, 되도록 서로 다른 쇼핑몰에서 찾는다. " + shop.GUIDE + " "
    "그 주소들을 넘기면 각 페이지에서 이름, 값, 사진을 읽어 사진과 비교표를 화면에 띄운다. "
    "쿠팡, 11번가, G마켓, 오늘의집, 올리브영처럼 읽기를 막는 쇼핑몰이 있으니, 항목마다 검색 결과에 나온 name과 price도 함께 넣는다. "
    "검색 화면만 띄우는 search_in_browser 대신 이것을 쓴다. 결제는 하지 않는다.",
    {
        "title": {"type": "string", "description": "찾는 물건을 짧게. 예: 슈퍼싱글 침대"},
        "items": {
            "type": "array",
            "description": "비교할 상품들. 서로 다른 상품 페이지 주소로 넷에서 여섯 개",
            "items": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "쇼핑몰 상품 페이지 주소"},
                    "name": {"type": "string", "description": "검색 결과에 나온 상품 이름. 쿠팡처럼 쇼핑몰이 읽기를 막을 때 대신 보여 준다."},
                    "price": {"type": "integer", "description": "검색 결과에 적혀 있던 값(원). 쇼핑몰이 읽기를 막을 때만 쓰이고 "
                                                               "'검색에 나온 값'이라고 표시된다. 적혀 있지 않았으면 빼고, 지어내지 않는다."},
                    "specs": {
                        "type": "array",
                        "description": "비교표에 넣을 칸. name은 rows에 적은 이름 그대로, value는 검색 결과에 실제로 적혀 있던 것만 짧게. 모르면 뺀다.",
                        "items": {
                            "type": "object",
                            "properties": {"name": {"type": "string"}, "value": {"type": "string"}},
                            "required": ["name", "value"],
                        },
                    },
                    "good": {"type": "array", "items": {"type": "string"}, "description": "좋은 점. 짧게 두 개까지"},
                    "watch": {"type": "array", "items": {"type": "string"}, "description": "살필 점. 짧게 두 개까지"},
                },
                "required": ["url"],
            },
        },
        "rows": {
            "type": "array",
            "items": {"type": "string"},
            "description": "비교표의 줄 이름. 이 물건을 고를 때 중요한 것으로 네 개까지. 예: 크기, 소재, 매트리스. "
                           "파는 곳, 브랜드, 배송비, 후기는 자동으로 들어가니 넣지 않는다.",
        },
        "summary": {"type": "string", "description": "고르는 데 도움이 될 한두 문장. 화면 왼쪽에 보인다."},
    },
    ["title", "items"],
)
def show_products(ctx, title, items, rows=None, summary=""):
    result = shop.gather(title, items, rows, summary)
    shown = bool(result.items) and shop.BOARD.attached and getattr(ctx, "origin", "local") == "local"
    if shown:
        shop.BOARD.post("show", result)
    return shop.report(result, shown)


@skill(
    "show_product_detail",
    "물건 비교표가 떠 있을 때, 사용자가 고른 번호의 상품을 크게 자세히 보여 준다.",
    {"number": {"type": "integer", "description": "비교표에 적힌 번호"}},
    ["number"],
)
def show_product_detail(ctx, number):
    result = shop.BOARD.result
    if not (result and shop.BOARD.attached):
        return "먼저 물건을 찾아 비교표를 띄워야 합니다."
    if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= len(result.items):
        return f"그 번호는 없습니다. 1번부터 {len(result.items)}번까지 있습니다."
    shop.BOARD.post("detail", number - 1)
    item = result.items[number - 1]
    digits, unit = shop.money(item)
    note = f" 다만 {item.note}이라 지금과 다를 수 있습니다." if item.note else ""
    return f"{number}번 {item.name}을 화면에 크게 띄웠습니다. {item.mall}에서 {digits}{unit}입니다.{note}"
