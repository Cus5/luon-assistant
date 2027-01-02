"""Local, read-only presentation model for the morning canvas."""
import re
from datetime import timedelta
from decimal import Decimal

from .morning import UNKNOWN, STATES, KST, stamp

UNITS = "KRW USD JPY EUR GBP CNY HKD CAD AUD".split()


def number(n):
    if type(n) is int and abs(n) < 10**18:
        return Decimal(n)
    if type(n) is Decimal and n.is_finite() and len(n.as_tuple().digits) <= 30 and -18 <= n.as_tuple().exponent <= 18 and abs(n) < 10**18:
        return n


def fmt(n, signed=False):
    if n is None:
        return UNKNOWN
    return ("+" if signed and n > 0 else "") + f"{n:,.2f}".rstrip("0").rstrip(".")


def percent(n):
    return UNKNOWN if n is None else ("+" if n > 0 else "") + f"{n:.2f}%"


def share(n):
    return UNKNOWN if n is None else f"{n:.1f}%"


def with_unit(value, unit):
    return value if value == UNKNOWN else value + unit


def rows(data, key):
    items = data.get(key)
    if isinstance(items, list):
        for i, item in enumerate(items[:50], 1):
            if isinstance(item, dict):
                name = item.get("name")
                name = name.strip(" ") if isinstance(name, str) else ""
                yield (name if re.fullmatch(r"[가-힣a-zA-Z0-9&.() -]{1,20}", name) else f"종목 {i}"), item


def accounts(record, now):
    at = stamp(record.get("as_of")) if record else None
    if not at or at > now:
        return []
    items = record.get("accounts")
    if not isinstance(items, list) or not 1 <= len(items) <= 10:
        items = [{}]
    return [Page(record, item if isinstance(item, dict) else {}, at, now) for item in items]


class Page:
    def __init__(self, data, account, at, now):
        self.at = at
        unit = account.get("currency")
        self.unit = ("원" if unit == "KRW" else unit) if unit in UNITS else ""
        def money(value):
            return number(value) if self.unit else None

        self.total, self.balance, self.cash, self.pnl, self.realized = (
            money(account.get(key)) for key in ("total", "balance", "cash", "unrealized", "previous_realized"))
        self.stocks = money(account.get("stocks"))
        history = account.get("history")
        dates = {r.get("date"): money(r.get("total")) for r in history
                 if isinstance(r, dict) and isinstance(r.get("date"), str)} if isinstance(history, list) else {}
        self.series = [dates.get(str(at.date()-timedelta(days=i))) for i in range(6, 0, -1)] + [self.total]
        previous = self.series[-2]
        self.delta = self.total - previous if None not in (self.total, previous) else None
        self.change = self.delta * 100 / previous if previous and previous > 0 and self.delta is not None else None
        self.note = ""
        if self.delta is not None:
            self.note = "어제와 같아요" if not self.delta else (
                f"어제보다 {fmt(abs(self.delta))}{self.unit} " + ("늘었어요" if self.delta > 0 else "줄었어요"))

        self.holdings = []
        for name, item in rows(account, "holdings"):
            v, p = money(item.get("value")), money(item.get("profit"))
            valid = v is not None and v >= 0
            rate = p*100/(v-p) if valid and p is not None and v > p else None
            weight = v*100/self.total if valid and self.total and self.total > 0 else None
            self.holdings.append((name, fmt(number(item.get("quantity"))), v, p, rate, weight))
        self.holdings.sort(key=lambda row: (row[2] is not None, row[2] or 0), reverse=True)
        self.fills, self.orders = [], []
        for key in ("fills", "orders"):
            for name, item in rows(account, key):
                side = item.get("side")
                label = "매수" if side == "buy" else "매도" if side == "sell" else UNKNOWN
                qty = number(item.get("quantity"))
                price = money(item.get("price" if key == "fills" else "limit"))
                if key == "orders":
                    self.orders.append((name, label, fmt(qty), fmt(price)))
                else:
                    t = item.get("time")
                    clock = t if isinstance(t, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", t) else UNKNOWN
                    amount = qty * price if None not in (qty, price) else None
                    self.fills.append((clock, name, label, fmt(qty), fmt(price), fmt(amount)))

        status = stamp(data.get("status_at"))
        self.when = status.strftime("%m/%d %H:%M") if status and status <= at else UNKNOWN
        state = STATES.get(str(data.get("status")), UNKNOWN)
        self.state = state if self.when != UNKNOWN else UNKNOWN
        error = data.get("recent_error")
        self.error = ("있음" if error else "없음") if type(error) is bool else UNKNOWN
        def count(key, detail):
            items = account.get(detail)
            if isinstance(items, list) and all(isinstance(row,dict) for row in items):
                return str(len(items))
            if isinstance(data.get("accounts"), list) and len(data["accounts"]) > 1:
                return UNKNOWN
            n = data.get(key)
            return str(n) if type(n) is int and 0 <= n < 10**8 else UNKNOWN
        self.open_count = count("open_orders", "orders")
        self.fill_count = count("previous_fills", "fills")
        self.orders = [(name,side,with_unit(q,"주"),with_unit(price,self.unit))
                       for name,side,q,price in self.orders]
        self.fills = [(clock,name,side,with_unit(q,"주"),with_unit(price,self.unit),with_unit(amount,self.unit))
                      for clock,name,side,q,price,amount in self.fills]
        checks = []
        if at.date() < now.astimezone(KST).date() or data.get("delayed") is True:
            checks.append(("자료가 오래됐어요", f"기준 {at:%m/%d %H:%M}", True))
        if error is True or state in ("오류", "정지"):
            checks.append(("실행 기록을 확인해 주세요", f"상태 {self.state} · 최근 오류 {self.error}", True))
        if self.orders or self.open_count not in ("0", UNKNOWN):
            checks.append((f"미체결 주문 {self.open_count}건", "  ".join(self.orders[0]) if self.orders else "", False))
        worst = min((r for r in self.holdings if r[4] is not None and r[4] <= -5), key=lambda r:r[4], default=None)
        if worst:
            checks.append((worst[0], f"평가 수익률 {percent(worst[4])} · 하락률이 가장 커요", False))
        if self.total is None:
            checks.insert(0, ("총평가 자료 누락", UNKNOWN, True))
        self.checks = checks[:3] or [("확인할 것이 없어요", "", False)]
