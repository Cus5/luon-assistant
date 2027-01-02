"""Local follow-up, shopping evidence, and reviewable drafts. No external actions."""
from contextlib import closing
from datetime import date, timedelta
import math
import re
import statistics


def rank_products(rows, budget):
    """Prices include delivery. Use explicit component ratings, never invented ratings."""
    choices = []
    for name,price,shipping,performance,review,count,service,drawback in rows:
        if price<=0 or shipping<0 or price+shipping>budget or count<0:
            continue
        if not all(math.isfinite(v) and 0<=v<=5 for v in (performance,review,service)):
            continue
        adjusted=(review*count+3*20)/(count+20)
        score=8*performance + 6*adjusted + 3*service + 15*(1-(price+shipping)/budget)
        choices.append((score,price+shipping,name,drawback,count))
    return "\n".join(["직접 입력한 자료 기준 · 성능 40, 후기 30, AS 15, 가격 15",
                      *(f"{i}. {name} · 배송 포함 {cost:,}원 · {score:.1f}점 · 후기 {count}건 · {minus}"
                        for i,(score,cost,name,minus,count) in enumerate(
                            sorted(choices,key=lambda x:(-x[0],x[1]))[:3],1))]) if choices else "예산 내 평가 자료 없음"


class Life:
    def __init__(self, journal):
        self.journal=journal
        with closing(journal.db()) as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS products(name TEXT PRIMARY KEY, price INTEGER, shipping INTEGER,
                  performance REAL, review REAL, count INTEGER, service REAL, drawback TEXT);
              CREATE TABLE IF NOT EXISTS tracked(kind TEXT, title TEXT, due TEXT, state TEXT,
                  PRIMARY KEY(kind,title));
              CREATE TABLE IF NOT EXISTS prices(name TEXT,day TEXT,price INTEGER,UNIQUE(name,day,price));
              CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,kind TEXT,detail TEXT,state TEXT);
            """)

    def command(self, text, day, confirm):
        with closing(self.journal.db()) as db:
            if text.startswith("상품 등록 "):
                parts=[s.strip() for s in text[6:].split("|")]
                if len(parts)!=8 or not parts[0]:
                    return "상품 등록 이름 | 가격 | 배송비 | 성능 | 평점 | 후기수 | AS | 단점"
                name,p,s,perf,r,n,service,d=parts
                try:
                    values=(name,int(p),int(s),float(perf),float(r),int(n),float(service),d)
                except ValueError:
                    return "가격, 배송비, 성능, 평점, 후기 수, AS는 숫자로 적어 주세요."
                if rank_products([values],10**13)=="예산 내 평가 자료 없음":
                    return "가격과 0~5점 범위의 평가를 확인하세요."
                db.execute("INSERT OR REPLACE INTO products VALUES(?,?,?,?,?,?,?,?)",values)
                db.execute("INSERT OR IGNORE INTO prices VALUES(?,?,?)",(name,day,int(p)+int(s)))
                return "비교 목록에 저장했어요."
            if m:=re.fullmatch(r"상품 순위 (\d+)(?: (.+))?",text):
                return rank_products(db.execute("SELECT * FROM products WHERE instr(name,?)>0",
                                                 (m[2] or "",)),int(m[1]))
            if m:=re.fullmatch(r"가격 기록 (.+)",text):
                start=(date.fromisoformat(day)-timedelta(days=89)).isoformat()
                prices=[p for p, in db.execute("SELECT price FROM prices WHERE name=? AND day>=? "
                                               "AND day<=? ORDER BY rowid",(m[1],start,day))]
                if not prices:
                    return "가격 기록이 없어요."
                return f"90일 내 입력 {len(prices)}건 · 최저 {min(prices):,}원 · 중앙값 {statistics.median(prices):,.0f}원 · 최근 {prices[-1]:,}원"
            if m:=re.fullmatch(r"(배송|보증|소모품|구독|공부) 관리 (\d{4}-\d\d-\d\d) (.+?) \| (.+)",text):
                try:
                    date.fromisoformat(m[2])
                except ValueError:
                    return "관리 날짜를 확인해 주세요. 예시  2027-05-01"
                db.execute("INSERT OR REPLACE INTO tracked VALUES(?,?,?,?)",(m[1],m[3],m[2],m[4]))
                return "관리 목록에 저장했어요."
            if text=="생활 관리":
                return "\n".join(f"{kind} · {title} · {due} · {state}"+
                                 (" · 기한 경과" if due<day and state!="완료" else "")
                                 for kind,title,due,state in db.execute(
                                     "SELECT * FROM tracked ORDER BY due LIMIT 40")) or "관리 항목 없음"
            if m:=re.fullmatch(r"(구매|예약|교환|환불) 초안 (.+)",text):
                number=db.execute("INSERT INTO requests(kind,detail,state) VALUES(?,?,'검토 대기')",
                                  (m[1],m[2][:400])).lastrowid
                return f"#{number} {m[1]} 초안 · {m[2][:400]}\n‘초안 검토 {number}’로 확인하세요. 외부 전송 없음."
            if m:=re.fullmatch(r"초안 검토 (\d+)",text):
                row=db.execute("SELECT kind,detail FROM requests WHERE id=? AND state='검토 대기'",(m[1],)).fetchone()
                if not row:
                    return "대기 중인 초안이 없어요."
                ok=confirm(f"{row[0]} 초안을 확인 처리할까요? 실제 요청은 전송되지 않아요.")
                state="직접 처리 대기" if ok else "거절"
                db.execute("UPDATE requests SET state=? WHERE id=?",(state,m[1]))
                return f"{row[0]} · {row[1]} · {state}"
            if text=="초안 목록":
                return "\n".join(f"#{i} {kind} · {body} · {state}" for i,kind,body,state in db.execute(
                    "SELECT * FROM requests ORDER BY id DESC LIMIT 20")) or "초안 없음"
            if re.match(r"(?:상품 순위|(?:배송|보증|구독|소모품|공부) 관리|초안 검토)\s+\d",text):
                return "명령 형식을 확인하세요. 개인 정보나 결제 정보는 입력하지 마세요."
        return None
