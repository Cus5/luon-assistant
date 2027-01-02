"""Public metadata only. External text is inert and never turned into commands."""
import json
import re
import sqlite3
import threading
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from html import unescape
from math import sqrt
from .morning import KST

SOURCES = {
    "뉴스": "https://news.google.com/rss?hl=ko&gl=KR&ceid=KR:ko",
    "기술": "https://hnrss.org/frontpage",
    "GitHub": "https://api.github.com/search/repositories?q=topic%3Aautomation+stars%3A%3E100&sort=updated&per_page=10",
    "논문": "https://rss.arxiv.org/rss/cs.AI",
    "모델": "https://huggingface.co/api/models?sort=downloads&direction=-1&limit=10",
    "제품": "https://www.producthunt.com/feed",
    "공식": "https://github.blog/feed/",
    "커뮤니티": "https://www.reddit.com/r/technology/.rss",
    "특허": "https://www.uspto.gov/feeds/news.xml",
    "공공": "https://www.federalregister.gov/api/v1/documents.json?per_page=10",
}
SCHEDULE = [(600, "뉴스 기술 제품 커뮤니티 공식 특허 공공"), (630, "GitHub 논문 모델"),
            (700, "사례"), (730, "기회"), (800, "요약"), (2100, "검토"),
            (2200, "예측"), (2300, "내일")]
KINDS = "개인 세계 역사 기술 인과 전략 예측 자체 성공 실패 공부 프로젝트 오류 해결".split()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "LuonReader/1.0", **(headers or {})})
    with urllib.request.build_opener(NoRedirect).open(req, timeout=6) as response:
        raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("자료 크기 초과")
        return raw.decode("utf-8-sig")


def clean(value):
    return " ".join(re.sub("<[^>]*>", "", unescape(str(value))).split())[:240]


def parse(source, raw):
    if source in ("GitHub", "모델", "공공"):
        data = json.loads(raw)
        rows = data if source == "모델" else data.get("items", data.get("results", []))
        for r in rows[:10]:
            if source == "모델":
                yield clean(r["id"]), "https://huggingface.co/" + urllib.parse.quote(r["id"])
            else:
                yield clean(r.get("title") or r.get("full_name", "") + " " + (r.get("description") or "")), r["html_url"]
    else:
        if "<!ENTITY" in raw.upper() or "<!DOCTYPE" in raw.upper():
            raise ValueError("피드 형식 오류")
        root = ET.fromstring(raw)
        for item in (root.findall(".//{*}item") + root.findall(".//{*}entry"))[:10]:
            link = item.find("{*}link")
            if link is not None:
                yield clean(item.findtext("{*}title", "")), link.get("href") or link.text or ""


def vector(text):
    words = re.findall(r"[가-힣a-z0-9]+", text.lower())
    return Counter(words + [w[i:i+2] for w in words for i in range(len(w)-1)])


def overlap(x, y):
    a, b = vector(x), vector(y)
    return sum(a[w]*b[w] for w in a.keys() & b.keys()) / sqrt(
        max(1, sum(n*n for n in a.values()) * sum(n*n for n in b.values())))


class Journal:
    def __init__(self, folder):
        self.path = folder / "desk.sqlite3"
        self.cancel = threading.Event()
        with closing(self.db()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS facts(
                  id INTEGER PRIMARY KEY, day TEXT, kind TEXT, body TEXT, url TEXT,
                  UNIQUE(kind,body,url));
                CREATE TABLE IF NOT EXISTS daily(day TEXT, slot INTEGER, body TEXT, PRIMARY KEY(day,slot));
                CREATE TABLE IF NOT EXISTS feeds(day TEXT, source TEXT, attempts INTEGER, ready INTEGER,
                    message TEXT, PRIMARY KEY(day,source));
                CREATE TABLE IF NOT EXISTS results(id INTEGER PRIMARY KEY, prediction INTEGER UNIQUE,
                  day TEXT, verdict TEXT, evidence TEXT);
                CREATE TABLE IF NOT EXISTS links(a INTEGER, b INTEGER, relation TEXT, UNIQUE(a,b,relation));
            """)

    def db(self):
        return sqlite3.connect(self.path, timeout=3, isolation_level=None)

    def add(self, kind, body, url="", day=None):
        if kind not in KINDS and kind not in SOURCES or not body.strip():
            raise ValueError("분류와 내용을 확인해 주세요.")
        with closing(self.db()) as db:
            db.execute("INSERT OR IGNORE INTO facts(day,kind,body,url) VALUES(?,?,?,?)",
                       (day or str(datetime.now(KST).date()), kind, body.strip()[:1000], url))
            return db.execute("SELECT id FROM facts WHERE kind=? AND body=? AND url=?",
                              (kind, body.strip()[:1000], url)).fetchone()[0]

    def search(self, query="", kinds=(), limit=6, before=None):
        with closing(self.db()) as db:
            rows = db.execute("SELECT id,day,kind,body,url FROM facts WHERE day<=? ORDER BY id DESC LIMIT 3000",
                              (before or "9999-12-31",)).fetchall()
        scores = [(overlap(query, r[3]) if query else 1, r) for r in rows if not kinds or r[2] in kinds]
        return [r for score, r in sorted(scores, reverse=True) if score > 0.08][:limit]

    def link(self, a, b, relation):
        with closing(self.db()) as db:
            if db.execute("SELECT count(*) FROM facts WHERE id IN (?,?)", (a,b)).fetchone()[0] != 2:
                raise ValueError("서로 다른 기록 두 개를 지정해 주세요.")
            db.execute("INSERT OR IGNORE INTO links VALUES(?,?,?)", (a,b,relation[:80]))

    def related(self, number):
        with closing(self.db()) as db:
            return "\n".join(f"#{a} → {rel} → #{b}  {body}" for a,b,rel,body in db.execute(
                "SELECT a,b,relation,body FROM links JOIN facts ON facts.id=CASE WHEN a=? THEN b ELSE a END "
                "WHERE a=? OR b=? LIMIT 20", (number,number,number))) or "연결된 기록이 없어요."

    def evaluate(self, number, verdict, evidence):
        if verdict not in ("적중","오류","부분") or not evidence.strip():
            raise ValueError("적중·오류·부분 중 하나와 근거를 입력하세요.")
        with closing(self.db()) as db:
            row = db.execute("INSERT OR IGNORE INTO results(prediction,day,verdict,evidence) "
                             "SELECT id,?,?,? FROM facts WHERE id=? AND kind='예측'",
                             (str(datetime.now(KST).date()),verdict,evidence[:500],number))
            return "평가를 남겼어요." if row.rowcount else "이미 평가했거나 예측 번호가 없어요."

    def review(self):
        with closing(self.db()) as db:
            stats = db.execute("SELECT verdict,count(*) FROM results GROUP BY verdict").fetchall()
            open_items = db.execute("SELECT id,body FROM facts WHERE kind='예측' AND id NOT IN "
                                    "(SELECT prediction FROM results) ORDER BY id LIMIT 5").fetchall()
            errors = db.execute("SELECT evidence FROM results WHERE verdict='오류' ORDER BY id DESC LIMIT 2")
            return "\n".join(["예측 검토  " + (" · ".join(f"{v} {n}건" for v,n in stats) or "평가 전"),
                              *(f"미평가 #{i} {body}" for i,body in open_items),
                              *("다시 볼 근거  "+e[0] for e in errors)])

    def collect(self, sources, day, fetch=request):
        status = []
        for name in sources:
            if self.cancel.is_set():
                break
            try:
                n = 0
                for title,url in parse(name,fetch(SOURCES[name])):
                    if self.cancel.is_set():
                        break
                    if title and url.startswith("https://") and len(url)<1000 and not re.search(r"\s",url):
                        self.add(name,title,url,day)
                        n += 1
                status.append(f"{name} {n}건 확인")
            except (OSError, ValueError, KeyError, TypeError, ET.ParseError, AttributeError):
                status.append(name+" 조회 실패")
        return " · ".join(status)

    def analysis(self, topic):
        cases = self.search(topic, ("성공","실패","인과","역사","전략","해결","오류"), 5)
        projects = self.search(topic, ("프로젝트","공부","개인"), 2)
        evidence = self.search(topic, SOURCES, 4)
        return "\n".join([f"분석 대상  {topic}", "관련 자료 · 제목만으로 인과관계를 판단할 수 없어요.",
                          display(evidence), "과거 사례와 대응", display(cases),
                          "연결할 목표", display(projects), "시나리오 · 확률은 근거 부족으로 미산정",
                          "확산 | 30일 내 독립적인 도입 사례가 늘면 소규모 시험으로 시간을 절약할 수 있어요. 재현 실패 시 보류.",
                          "유지 | 90일 동안 일부 사례에 그치면 기존 방식과 비용을 비교하세요. 반복 수요가 생기면 재검토.",
                          "위축 | 비용·오류가 늘면 대체 방식을 준비하세요. 안정화되면 다시 시험하세요.",
                          "변수 | 새 규정이나 도구가 나오면 의존성을 확인하고 전환 비용을 측정하세요.",
                          "기회 검증  " + (f"‘{projects[0][3][:80]}’에서 " if projects else "") +
                          f"‘{topic[:70]}’ 관련 불편과 기존 해결책을 인터뷰로 비교하고, 시간 절감과 실패 비용을 기록하세요."])

    def _refresh(self, db, day, slot, names, now, fetch):
        # A lease survives process exits. No write transaction spans a network request.
        old = db.execute("SELECT body FROM daily WHERE day=? AND slot=?", (day,slot)).fetchone()
        if old and old[0] != "작업 중" and not db.execute(
                "SELECT 1 FROM feeds WHERE day=? AND source=?", (day,names[0])).fetchone():
            return  # Existing installations already ran this slot before the upgrade.
        for name in names:
            if self.cancel.is_set():
                return
            claim = db.execute("""
                INSERT INTO feeds VALUES(?,?,1,?,?)
                ON CONFLICT(day,source) DO UPDATE SET attempts=attempts+1,
                    ready=excluded.ready,message=excluded.message
                WHERE ready>0 AND ready<=? AND attempts<3 RETURNING attempts
            """, (day,name,now+600,name+" 조회 중",now)).fetchone()
            if not claim:
                continue
            attempt = claim[0]
            try:
                message = self.collect([name],day,fetch)
            except Exception:
                message = name+" 조회 실패"
            if self.cancel.is_set():
                return
            ready = 0
            if message.endswith("조회 실패"):
                if attempt < 3:
                    minutes = (5,30)[attempt-1]
                    ready = now + minutes*60
                    message += f" ({minutes}분 뒤 재시도)"
                else:
                    message += " (오늘 종료)"
            db.execute("UPDATE feeds SET ready=?,message=? WHERE day=? AND source=? AND attempts=?",
                       (ready,message,day,name,attempt))
        db.execute("BEGIN IMMEDIATE")
        messages = dict(db.execute("SELECT source,message FROM feeds WHERE day=?", (day,)))
        result = " · ".join(messages.get(name,name+" 대기") for name in names)
        current = db.execute("SELECT body FROM daily WHERE day=? AND slot=?", (day,slot)).fetchone()
        if current != (result,):
            db.execute("INSERT OR REPLACE INTO daily VALUES(?,?,?)",(day,slot,result))
            db.execute("DELETE FROM daily WHERE day=? AND slot IN (700,730,800,2100,2300)",(day,))
            db.execute("DELETE FROM feeds WHERE day<?",(day,))
        db.commit()

    def tick(self, now, fetch=request, tasks=()):
        local = now.astimezone(KST)
        day = str(local.date())
        for slot,action in SCHEDULE:
            if self.cancel.is_set() or local.hour*100+local.minute < slot:
                return
            with closing(self.db()) as db:
                if slot <= 630:
                    self._refresh(db,day,slot,action.split(),int(local.timestamp()),fetch)
                    continue
                if not db.execute("INSERT OR IGNORE INTO daily VALUES(?,?,?)",(day,slot,"작업 중")).rowcount:
                    continue
                try:
                    if slot in (700,730):
                        recent = self.search(kinds=SOURCES,limit=80)
                        recent = [r for r in recent if r[1]==day]
                        interests = " ".join(tasks)[:500]
                        best = max(recent,key=lambda r: overlap(interests,r[3]) +
                                   (0.1 if r[2] in ("공식","논문","공공") else 0),default=None)
                        result = self.analysis(best[3]) if best else "오늘 확인된 새 자료가 없어요."
                        if slot==730:
                            result = result.splitlines()[-1]
                    elif slot==2100:
                        result = "기술 검토 후보 · 라이선스와 실행 권한 미확인, 설치 안 함\n"+display(self.search(kinds=("GitHub",),limit=3))
                    elif slot==2200:
                        result = self.review()
                    else:
                        result = ("다음 목표  " + (" · ".join(tasks[:3]) or "등록된 목표 없음") +
                                  "\n" + display(self.search(kinds=SOURCES,limit=3)))
                except Exception as exc:
                    result = "처리 실패 · " + type(exc).__name__
                if self.cancel.is_set():
                    db.execute("DELETE FROM daily WHERE day=? AND slot=?",(day,slot))
                    return
                db.execute("UPDATE daily SET body=? WHERE day=? AND slot=?",(result,day,slot))
                db.execute("DELETE FROM daily WHERE day<?",(str(local.date()-timedelta(days=30)),))

    def daily(self, day):
        with closing(self.db()) as db:
            return "\n\n".join(f"{s//100:02d}.{s%100:02d}  {b}" for s,b in db.execute(
                "SELECT slot,body FROM daily WHERE day=? ORDER BY slot",(day,))) or "오늘 수집 기록이 없어요."


def display(rows):
    return "\n".join(f"#{i} [{kind} · {day}] {body}" + ("\n"+url if url else "")
                     for i,day,kind,body,url in rows) or "관련 기록 없음"
