"""휴대폰 창구: 브라우저로 접속해 루온과 대화하고 작업물을 볼 수 있는 작은 웹 서버.

기본으로는 이 컴퓨터 안(127.0.0.1)에서만 열린다. 집 밖에서는 Tailscale이 이 주소를 내 기기들에게만 이어 준다.
그래도 비밀번호를 한 번 더 확인하고, 틀린 시도가 이어지면 잠시 잠근다.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import mimetypes
import os
import secrets
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import works

COOKIE = "luon_session"
SESSION_DAYS = 30
MAX_FAILURES = 5
LOCK_SECONDS = 300
MAX_BODY = 64 * 1024
CONFIRM_WAIT = 120
POLL_WAIT = 20
PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # 헷갈리는 글자(i, l, o, 0, 1)는 뺐다.
# AI가 만든 웹페이지는 서버와 다른 출처로 격리해, 그 안의 스크립트가 로그인한 사용자인 척 요청하지 못하게 한다.
SANDBOX = "sandbox allow-scripts allow-downloads allow-forms allow-modals allow-pointer-lock"
# 휴대폰에서 내려받을 수 있는 파일과, 버튼에 적을 이름.
DOWNLOADS = {".stl": "3D 프린터용 STL", ".obj": "편집용 OBJ", ".py": "코드", ".md": "글 원본", ".svg": "그림 파일"}


def load_password(data_dir: Path) -> tuple[str, str]:
    """(비밀번호, 어디서 왔는지). .env에 정해 둔 것이 없으면 새로 만들어 파일에 적어 둔다."""
    fixed = os.environ.get("LUON_REMOTE_PASSWORD", "").strip()
    if fixed:
        return fixed, ".env의 LUON_REMOTE_PASSWORD"
    path = Path(data_dir) / "remote_password.txt"
    if path.exists():
        saved = path.read_text(encoding="utf-8").strip()
        if saved:
            return saved, str(path)
    groups = ["".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(4)) for _ in range(3)]
    path.write_text("-".join(groups) + "\n", encoding="utf-8")
    return "-".join(groups), str(path)


class Sessions:
    """로그인한 기기들. 토큰 자체가 아니라 그 지문만 파일에 남긴다."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        try:
            self.items: dict[str, float] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.items = {}

    @staticmethod
    def _print(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def _save(self) -> None:
        self.path.write_text(json.dumps(self.items), encoding="utf-8")

    def create(self) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self.lock:
            self.items = {k: v for k, v in self.items.items() if v > now}
            self.items[self._print(token)] = now + SESSION_DAYS * 86400
            self._save()
        return token

    def valid(self, token: str) -> bool:
        with self.lock:
            return bool(token) and self.items.get(self._print(token), 0) > time.time()

    def remove(self, token: str) -> None:
        with self.lock:
            if self.items.pop(self._print(token), None) is not None:
                self._save()


class Job:
    """휴대폰에서 보낸 말 하나의 처리 과정. 휴대폰은 끝날 때까지 상태를 되풀이해 물어본다."""

    def __init__(self, owner: str = ""):
        self.owner = owner
        self.id = secrets.token_urlsafe(12)
        self.changed = threading.Condition()
        self.version = 0
        self.status = "working"  # working → (confirm → working)* → done
        self.activity = ""
        self.question = ""
        self.reply = ""
        self.works: list[dict] = []
        self._answer: bool | None = None

    def _update(self, **fields) -> None:
        with self.changed:
            for key, value in fields.items():
                setattr(self, key, value)
            self.version += 1
            self.changed.notify_all()

    def on_tool(self, name: str) -> None:
        self._update(activity=name)

    def confirm(self, question: str) -> bool:
        """휴대폰 화면에 예/아니요를 띄우고 답을 기다린다. 한참 답이 없으면 아니요로 친다."""
        with self.changed:
            self._answer = None
            self.status, self.question = "confirm", question
            self.version += 1
            self.changed.notify_all()
            self.changed.wait_for(lambda: self._answer is not None, timeout=CONFIRM_WAIT)
            answer = bool(self._answer)
            self.status, self.question = "working", ""
            self.version += 1
            self.changed.notify_all()
        return answer

    def answer(self, yes: bool, version: int) -> bool:
        with self.changed:
            if (self.status != "confirm" or self._answer is not None or type(yes) is not bool
                    or type(version) is not int or self.version != version):
                return False
            self._answer = yes
            self.changed.notify_all()
            return True

    def snapshot(self, seen: int) -> dict:
        with self.changed:
            self.changed.wait_for(lambda: self.version != seen, timeout=POLL_WAIT)
            return {
                "status": self.status,
                "version": self.version,
                "activity": self.activity,
                "question": self.question,
                "reply": self.reply,
                "works": self.works,
            }


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows에서는 이 옵션이 켜져 있으면 다른 프로그램이 같은 포트를 겹쳐 열 수 있다.
    allow_reuse_address = sys.platform != "win32"


class Remote:
    def __init__(self, desk, config, describe_error, host: str | None = None, port: int | None = None):
        self.desk = desk
        self.config = config
        self.describe_error = describe_error
        self.data_dir = config.data_path
        self.password, self.password_source = load_password(self.data_dir)
        self.sessions = Sessions(self.data_dir / "remote_sessions.json")
        self.jobs: dict[str, Job] = {}
        self.failures = 0
        self.locked_until = 0.0
        self.guard = threading.Lock()
        handler = type("Handler", (Handler,), {"remote": self})
        self.server = Server(
            (config.remote_host if host is None else host, config.remote_port if port is None else port), handler
        )
        self.port = self.server.server_address[1]

    def start(self) -> None:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    # ---- 로그인 ---------------------------------------------------------

    def login(self, password: str) -> tuple[str | None, str]:
        """(세션 토큰 또는 None, 실패했을 때 보여 줄 말)."""
        with self.guard:
            wait = self.locked_until - time.time()
            if wait > 0:
                return None, f"비밀번호를 여러 번 틀려 잠겼습니다. {int(wait // 60) + 1}분 뒤에 다시 해 주세요."
            if hmac.compare_digest(password.encode(), self.password.encode()):
                self.failures = 0
                return self.sessions.create(), ""
            self.failures += 1
            if self.failures >= MAX_FAILURES:
                self.failures = 0
                self.locked_until = time.time() + LOCK_SECONDS
            return None, "비밀번호가 맞지 않습니다."

    # ---- 대화 -----------------------------------------------------------

    def describe_work(self, meta: dict) -> dict:
        base = "/works/" + urllib.parse.quote(meta["slug"]) + "/"
        return {
            "title": meta["title"],
            "kind": works.KINDS.get(meta["kind"], meta["kind"]),
            "note": meta.get("note", ""),
            "updated": meta.get("updated", ""),
            "url": base + urllib.parse.quote(meta["main"]),
            "files": [
                {"name": DOWNLOADS[Path(name).suffix], "url": base + urllib.parse.quote(name)}
                for name in meta.get("files", [])
                if Path(name).suffix in DOWNLOADS
            ],
        }

    def list_works(self) -> list[dict]:
        return [self.describe_work(meta) for meta in works.all_works(self.data_dir)[:50]]

    def find_job(self, ident: str, token: str) -> Job | None:
        with self.guard:
            job = self.jobs.get(ident)
            return job if job and job.owner == Sessions._print(token) else None

    def start_job(self, text: str, token: str) -> Job:
        job = Job(Sessions._print(token))
        with self.guard:
            # Never evict a pending confirmation or an active job on reconnect.
            finished = [key for key, item in self.jobs.items() if item.status == "done"]
            for key in finished[:-20]:
                del self.jobs[key]
            self.jobs[job.id] = job

        def work():
            try:
                reply, slugs = self.desk.ask_remote(text, job.confirm, job.on_tool)
            except Exception as exc:
                print(f"  (휴대폰 요청 처리 중 오류: {type(exc).__name__}: {exc})")
                reply, slugs = self.describe_error(exc), []
            found = {meta["slug"]: meta for meta in works.all_works(self.data_dir)}
            job._update(
                status="done", reply=reply, works=[self.describe_work(found[s]) for s in slugs if s in found]
            )

        threading.Thread(target=work, daemon=True).start()
        return job


class Handler(BaseHTTPRequestHandler):
    remote: Remote
    timeout = 75  # 말없이 붙잡고만 있는 연결은 끊는다.
    server_version = "Luon"
    sys_version = ""

    def log_message(self, *args) -> None:  # 요청마다 실행 창에 줄이 쌓이지 않게 한다.
        pass

    # ---- 보내기 ---------------------------------------------------------

    def send(self, status: int, body: bytes, content_type: str, headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, data, status: int = 200, headers: dict | None = None) -> None:
        self.send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8", headers)

    # ---- 받기 -----------------------------------------------------------

    def token(self) -> str:
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE:
                return value
        return ""

    def signed_in(self) -> bool:
        return self.remote.sessions.valid(self.token())

    def same_origin(self) -> bool:
        """다른 사이트에 심긴 코드가 사용자의 브라우저를 시켜 보낸 요청을 걸러 낸다."""
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        host = urllib.parse.urlsplit(origin).netloc.lower()
        ours = {self.headers.get("Host", "").lower(), self.headers.get("X-Forwarded-Host", "").lower()}
        return bool(host) and host in ours

    def read_json(self) -> dict | None:
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            return None
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if not 0 < length <= MAX_BODY:
            return None
        try:
            data = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None

    # ---- 주소별 처리 ----------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/":
            page = works.template("app.html").replace("{{NAME}}", html.escape(self.remote.config.name))
            self.send(
                200,
                page.encode(),
                "text/html; charset=utf-8",
                {"Content-Security-Policy": "default-src 'self' 'unsafe-inline'; frame-ancestors 'none'"},
            )
        elif url.path == "/api/me":
            self.send_json({"signed_in": self.signed_in(), "name": self.remote.config.name})
        elif not self.signed_in():
            self.send_json({"error": "로그인이 필요합니다."}, 401)
        elif url.path == "/api/works":
            self.send_json({"works": self.remote.list_works()})
        elif url.path == "/api/job":
            query = urllib.parse.parse_qs(url.query)
            job = self.remote.find_job(query.get("id", [""])[0], self.token())
            if job is None:
                self.send_json({"error": "그 요청을 찾지 못했습니다."}, 404)
                return
            try:
                seen = int(query.get("seen", ["-1"])[0])
            except ValueError:
                seen = -1
            snapshot = job.snapshot(seen)
            if not self.signed_in():
                self.send_json({"error": "다시 로그인해 주세요."}, 401)
                return
            self.send_json(snapshot)
        elif url.path.startswith("/works/"):
            self.send_work(urllib.parse.unquote(url.path[len("/works/"):]))
        else:
            self.send_json({"error": "없는 주소입니다."}, 404)

    do_HEAD = do_GET  # noqa: N815

    def send_work(self, relative: str) -> None:
        root = works.works_dir(self.remote.data_dir).resolve()
        target = (root / relative).resolve()
        # 작업물 폴더 밖의 파일은 어떤 경로를 넣어도 내주지 않는다.
        if not target.is_relative_to(root) or not target.is_file() or target.name == "meta.json":
            self.send_json({"error": "없는 파일입니다."}, 404)
            return
        suffix = target.suffix.lower()
        headers = {}
        if suffix in (".html", ".htm"):
            content_type = "text/html; charset=utf-8"
            headers["Content-Security-Policy"] = SANDBOX
        else:
            content_type = "application/octet-stream" if suffix in DOWNLOADS else (
                mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            )
            # 이름은 주소의 마지막 부분(model.stl 등)을 따른다. 한글 이름을 실어 보내면 이름을 잃는 브라우저가 있다.
            headers["Content-Disposition"] = "attachment"
        self.send(200, target.read_bytes(), content_type, headers)

    def do_POST(self) -> None:  # noqa: N802
        if not self.same_origin():
            self.send_json({"error": "허용되지 않는 요청입니다."}, 403)
            return
        data = self.read_json()
        if data is None:
            self.send_json({"error": "요청 형식이 잘못되었습니다."}, 400)
            return
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/login":
            token, problem = self.remote.login(str(data.get("password", "")))
            if token is None:
                self.send_json({"error": problem}, 403)
                return
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto", "").lower() == "https" else ""
            cookie = f"{COOKIE}={token}; Path=/; Max-Age={SESSION_DAYS * 86400}; HttpOnly; SameSite=Lax{secure}"
            self.send_json({"ok": True}, headers={"Set-Cookie": cookie})
        elif not self.signed_in():
            self.send_json({"error": "로그인이 필요합니다."}, 401)
        elif path == "/api/logout":
            self.remote.sessions.remove(self.token())
            self.send_json({"ok": True}, headers={"Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0"})
        elif path == "/api/ask":
            text = str(data.get("text", "")).strip()[:4000]
            if not text:
                self.send_json({"error": "보낼 말이 비어 있습니다."}, 400)
                return
            self.send_json({"job": self.remote.start_job(text, self.token()).id})
        elif path == "/api/answer":
            job = self.remote.find_job(str(data.get("job", "")), self.token())
            if job is None:
                self.send_json({"error": "그 요청을 찾지 못했습니다."}, 404)
                return
            if not job.answer(data.get("yes"), data.get("version")):
                self.send_json({"error": "확인 요청이 바뀌었어요. 현재 질문을 다시 확인해 주세요."}, 409)
                return
            self.send_json({"ok": True})
        else:
            self.send_json({"error": "없는 주소입니다."}, 404)
