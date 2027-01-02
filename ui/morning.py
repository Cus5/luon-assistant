"""Read one explicitly configured snapshot. Never pass source strings to the UI."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

KST = timezone(timedelta(hours=9))
UNKNOWN = "확인 불가"
STATES = {"running": "실행", "stopped": "정지", "error": "오류", "idle": "대기"}


def stamp(value):
    try:
        dt = datetime.fromisoformat(value)
        return dt.astimezone(KST) if dt.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def summary(record, now):
    at = stamp(record.get("as_of"))
    if not at or at > now:
        return "기준 시각 확인 불가 · 기록을 확인해 주세요."
    status = stamp(record.get("status_at"))
    when = status.strftime("%m/%d %H:%M") if status and status <= at else UNKNOWN
    state = STATES.get(str(record.get("status")), UNKNOWN) if when != UNKNOWN else UNKNOWN
    error = record.get("recent_error")
    errors = ("있음" if error else "없음") if type(error) is bool else UNKNOWN

    def count(key):
        n = record.get(key)
        return str(n) if type(n) is int and 0 <= n < 10**8 else UNKNOWN

    accounts = record.get("accounts")
    if not isinstance(accounts, list) or not accounts or len(accounts) > 10:
        accounts = [{}]
    balances, results = [], []
    for i, row in enumerate(accounts, 1):
        row = row if isinstance(row, dict) else {}
        unit = row.get("currency")

        def amount(key):
            n = row.get(key)
            if (unit not in ("KRW", "USD", "JPY", "EUR", "GBP", "CNY", "HKD", "CAD", "AUD")
                    or type(n) not in (int, Decimal) or not -10**18 < n < 10**18
                    or isinstance(n, Decimal) and len(n.as_tuple().digits) > 30):
                return UNKNOWN
            return f"{n:,} {unit}"

        balances.append(f"#{i} 잔액 {amount('balance')} · 총평가 {amount('total')} · 예수금 {amount('cash')}")
        results.append(f"#{i} 직전 거래일 실현 {amount('previous_realized')} · 평가 {amount('unrealized')}")
    lines = [" / ".join(balances), " / ".join(results),
             f"직전 거래일 체결 {count('previous_fills')} · 미체결 {count('open_orders')}",
             f"마지막 기록 {when} {state} · 최근 오류 {errors}"]
    warnings = []
    if at.date() < now.astimezone(KST).date() or record.get("delayed") is True:
        warnings.append("갱신 확인 필요")
    if any(UNKNOWN in line for line in lines):
        warnings.append("자료 누락")
    return "\n".join([" · ".join([f"기준 {at:%Y-%m-%d %H:%M} KST", *warnings]), *lines])


def load_report(source):
    try:
        path = Path(source)
        if not path.is_absolute() or str(path).startswith("//") or str(path).startswith("\\\\"):
            raise ValueError
        if path.suffix.lower() != ".json" or path.is_symlink() or not path.is_file():
            raise ValueError
        with path.open("rb") as stream:
            raw = stream.read(262145)
        if len(raw) <= 262144:
            record = json.loads(raw.decode("utf-8-sig"), parse_float=Decimal)
            if isinstance(record, dict):
                return record
    except (OSError, ValueError, TypeError, ArithmeticError, RecursionError):
        pass


def read_report(source, now):
    record = load_report(source)
    if record is not None:
        return summary(record, now)
    return "기준 시각 확인 불가 · 보고서가 없거나 형식을 읽을 수 없어요."


def claim_day(folder, now):
    """An atomic, PC-local receipt containing only the KST date."""
    local = now.astimezone(KST)
    if local.hour < 8:
        return False
    db = sqlite3.connect(folder / "morning.sqlite3", timeout=0.1)
    try:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS shown(day TEXT PRIMARY KEY)")
            return db.execute("INSERT OR IGNORE INTO shown VALUES (?)",
                              (local.date().isoformat(),)).rowcount == 1
    finally:
        db.close()
