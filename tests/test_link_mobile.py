"""휴대폰 창구: 같은 요청을 한 번만 처리하기, 진행 단계, 시작 전 취소, 연결 해제, 홈 화면 설치.

가짜 두뇌와 임시 폴더만 쓴다. 인터넷, 실제 계정, 실제 비밀번호를 쓰지 않는다.
"""

import json
import threading
import time

import pytest

from assistant import remote as remote_module
from assistant.switchboard import Switchboard
from test_making import Local, Phone, ctx, desk, server  # noqa: F401  (검사 준비물을 함께 쓴다)

KEY = "k" * 24


class Gate:
    """막아 두었다가 열어 주는 가짜 두뇌. 무엇을 들었는지 적어 둔다."""

    def __init__(self, desk):
        self.desk, self.heard, self.open, self.started = desk, [], threading.Event(), threading.Event()

    def ask(self, text, log=True):
        self.heard.append(text.split(") ", 1)[-1])
        self.desk.on_tool("write_report")
        self.started.set()
        if "확인" in text and not self.desk.confirm("지울까요?"):
            return "지우지 않았습니다."
        assert self.open.wait(10)
        return "끝."


def signed_in(server):
    phone = Phone(server.port)
    assert phone.json("POST", "/api/login", {"password": server.password})[0] == 200
    return phone


def state_of(phone, job, seen=-1):
    return phone.json("GET", f"/api/job?id={job}&seen={seen}")[1]


def wait_for(check, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def gate(server):
    server.desk.brain = Gate(server.desk)
    yield server.desk.brain
    server.desk.brain.open.set()


def test_me_tells_a_signed_in_phone_which_login_and_which_run_it_is(server):
    assert Phone(server.port).json("GET", "/api/me")[1] == {"signed_in": False, "name": "루온"}
    first, second = signed_in(server), signed_in(server)
    one, two = first.json("GET", "/api/me")[1], second.json("GET", "/api/me")[1]
    assert one["session"] != two["session"] and one["boot"] == two["boot"] == server.boot
    assert first.json("GET", "/api/me")[1] == one  # 같은 로그인은 늘 같은 표시
    token = first.cookie.split("=")[1]
    assert token not in json.dumps(one) and remote_module.Sessions._print(token) not in json.dumps(one)
    assert remote_module.Remote(server.desk, server.config, str, port=0).boot != server.boot  # 다시 켜면 바뀐다


def test_the_same_request_number_runs_once(server, gate):
    phone = signed_in(server)
    first = phone.json("POST", "/api/ask", {"text": "보고서 써 줘", "key": KEY})
    again = phone.json("POST", "/api/ask", {"text": "보고서 써 줘", "key": KEY})
    assert first[0] == again[0] == 200 and first[1]["duplicate"] is False
    assert again[1] == {"job": first[1]["job"], "duplicate": True}
    gate.open.set()
    assert phone.finish(first[1]["job"])["reply"] == "끝."
    # 끝난 뒤에 같은 번호가 또 와도 다시 하지 않고 그 결과를 돌려준다.
    assert phone.json("POST", "/api/ask", {"text": "보고서 써 줘", "key": KEY})[1]["job"] == first[1]["job"]
    assert gate.heard == ["보고서 써 줘"]

    # 같은 번호에 다른 말이 오면 어느 쪽도 실행하지 않는다.
    status, body = phone.json("POST", "/api/ask", {"text": "파일 지워 줘", "key": KEY})
    assert status == 409 and "duplicate" not in body and gate.heard == ["보고서 써 줘"]

    # 결과가 정리된 뒤에도 다시 실행하지 않는다.
    with server.guard:
        server.jobs.clear()
    status, body = phone.json("POST", "/api/ask", {"text": "보고서 써 줘", "key": KEY})
    assert status == 409 and body["duplicate"] is True and gate.heard == ["보고서 써 줘"]

    # 번호는 로그인마다 따로다. 다른 기기가 같은 번호를 써도 남의 작업에 붙지 않는다.
    other = signed_in(server)
    mine = other.json("POST", "/api/ask", {"text": "보고서 써 줘", "key": KEY})[1]
    assert mine["duplicate"] is False and phone.json("GET", f"/api/job?id={mine['job']}")[0] == 404
    assert other.finish(mine["job"])["reply"] == "끝." and len(gate.heard) == 2


def test_simultaneous_copies_of_one_request_start_one_job(server, gate):
    phone = signed_in(server)
    jobs, barrier = [], threading.Barrier(8)

    def post():
        copy = Phone(server.port)
        copy.cookie = phone.cookie
        barrier.wait()
        jobs.append(copy.json("POST", "/api/ask", {"text": "한 번만", "key": KEY})[1])

    threads = [threading.Thread(target=post) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len({job["job"] for job in jobs}) == 1 and sum(not job["duplicate"] for job in jobs) == 1
    gate.open.set()
    phone.finish(jobs[0]["job"])
    assert gate.heard == ["한 번만"]


@pytest.mark.parametrize("key", ["short", "x" * 65, "한글로된요청번호한글로된요청번호", "a" * 15 + " ", "a" * 20 + "\n", 7, None, ["a" * 20], {"k": 1}])
def test_odd_request_numbers_are_refused_before_anything_runs(server, gate, key):
    phone = signed_in(server)
    assert phone.json("POST", "/api/ask", {"text": "안녕", "key": key})[0] == 400
    assert gate.heard == [] and server.jobs == {} and server.keys == {}


def test_requests_without_a_number_still_work_as_before(server, gate):
    phone = signed_in(server)
    gate.open.set()
    one = phone.json("POST", "/api/ask", {"text": "안녕"})[1]
    two = phone.json("POST", "/api/ask", {"text": "안녕", "key": ""})[1]
    assert one["job"] != two["job"] and not one["duplicate"] and not two["duplicate"]
    assert phone.finish(one["job"])["reply"] == phone.finish(two["job"])["reply"] == "끝."
    assert gate.heard == ["안녕", "안녕"] and server.keys == {}


def test_stages_waiting_turn_and_cancel_before_start(server, gate):
    phone, other = signed_in(server), signed_in(server)
    running = phone.json("POST", "/api/ask", {"text": "첫 번째"})[1]["job"]
    assert gate.started.wait(5)
    state = state_of(phone, running)
    assert state["stage"] == "tool" and state["status"] == "working" and state["activity"] == "write_report"
    assert state["steps"] == [{"stage": "queued"}, {"stage": "thinking"}, {"stage": "tool", "name": "write_report"}]

    waiting = phone.json("POST", "/api/ask", {"text": "두 번째"})[1]["job"]
    state = state_of(phone, waiting)
    assert state["stage"] == "queued" and state["status"] == "working" and state["steps"] == [{"stage": "queued"}]

    # 남의 요청은 취소할 수 없고, 이미 시작한 일도 취소할 수 없다.
    assert other.json("POST", "/api/cancel", {"job": waiting})[0] == 404
    assert Phone(server.port).json("POST", "/api/cancel", {"job": waiting})[0] == 401
    assert phone.json("POST", "/api/cancel", {"job": running})[0] == 409
    assert phone.json("POST", "/api/cancel", {"job": "없는 것"})[0] == 404
    assert phone.json("POST", "/api/cancel", {"job": waiting}, {"Origin": "https://evil.example"})[0] == 403
    assert state_of(phone, waiting)["stage"] == "queued"

    assert phone.json("POST", "/api/cancel", {"job": waiting}) == (200, {"ok": True})
    state = state_of(phone, waiting)
    assert state["status"] == "done" and state["stage"] == "cancelled" and "취소" in state["reply"] and state["works"] == []
    assert state["steps"] == [{"stage": "queued"}, {"stage": "cancelled"}]
    assert phone.json("POST", "/api/cancel", {"job": waiting})[0] == 409  # 두 번 취소할 수 없다

    gate.open.set()
    done = phone.finish(running)
    assert done["stage"] == "done" and done["steps"][-1] == {"stage": "done"} and done["reply"] == "끝."
    assert phone.json("POST", "/api/cancel", {"job": running})[0] == 409  # 끝난 일도 마찬가지
    # 취소한 말은 두뇌에 넘어가지 않았고, 끝난 뒤에도 취소 상태가 바뀌지 않는다.
    assert wait_for(lambda: not server.desk.lock.locked())
    time.sleep(0.1)
    assert gate.heard == ["첫 번째"] and state_of(phone, waiting)["stage"] == "cancelled"
    # 취소한 자리는 비워져서 다음 요청은 정상으로 돈다.
    assert phone.finish(phone.json("POST", "/api/ask", {"text": "세 번째"})[1]["job"])["reply"] == "끝."
    assert gate.heard == ["첫 번째", "세 번째"]


def test_a_confirmation_is_one_step_and_work_resumes_after_it(server, gate):
    phone = signed_in(server)
    gate.open.set()
    job = phone.json("POST", "/api/ask", {"text": "확인하고 지워 줘"})[1]["job"]
    assert wait_for(lambda: state_of(phone, job)["status"] == "confirm")
    state = state_of(phone, job)
    assert state["stage"] == "confirm" and state["steps"][-2:] == [{"stage": "tool", "name": "write_report"}, {"stage": "confirm"}]
    assert phone.json("POST", "/api/cancel", {"job": job})[0] == 409
    assert phone.json("POST", "/api/answer", {"job": job, "yes": True, "version": state["version"]})[0] == 200
    done = phone.finish(job)
    assert done["reply"] == "끝." and [step["stage"] for step in done["steps"]] == ["queued", "thinking", "tool", "confirm", "tool", "done"]


def test_repeated_steps_are_counted_not_piled_up():
    job = remote_module.Job("owner")
    assert job.begin()
    for _ in range(3):
        job.on_tool("search")
    for index in range(100):
        job.on_tool(f"tool{index}")
    snapshot = job.snapshot(-1)
    assert snapshot["steps"][2] == {"stage": "tool", "name": "search", "count": 3}
    assert len(snapshot["steps"]) == remote_module.MAX_STEPS and snapshot["activity"] == "tool99" and snapshot["stage"] == "tool"
    snapshot["steps"][0]["stage"] = "changed"  # 돌려준 것을 고쳐도 원본은 그대로
    assert job.snapshot(-1)["steps"][0] == {"stage": "queued"}


def test_one_phone_cannot_pile_up_endless_requests(server, gate):
    phone, other = signed_in(server), signed_in(server)
    jobs = [phone.json("POST", "/api/ask", {"text": f"요청 {n}"})[1]["job"] for n in range(remote_module.MAX_WAITING)]
    status, body = phone.json("POST", "/api/ask", {"text": "하나 더", "key": KEY})
    assert status == 429 and "job" not in body and (remote_module.Sessions._print(phone.cookie.split("=")[1]), KEY) not in server.keys
    assert other.json("POST", "/api/ask", {"text": "다른 기기"})[0] == 200  # 기기마다 따로 센다
    assert phone.json("POST", "/api/cancel", {"job": jobs[-1]})[0] == 200  # 하나 취소하면 자리가 난다
    assert phone.json("POST", "/api/ask", {"text": "하나 더", "key": KEY})[0] == 200


def test_disconnecting_cancels_what_has_not_started_and_refuses_open_questions(server, gate, monkeypatch):
    monkeypatch.setattr(remote_module, "CONFIRM_WAIT", 30)
    phone, other = signed_in(server), signed_in(server)
    gate.open.set()
    asking = phone.json("POST", "/api/ask", {"text": "확인하고 지워 줘", "key": KEY})[1]["job"]
    assert wait_for(lambda: state_of(phone, asking)["status"] == "confirm")
    waiting = phone.json("POST", "/api/ask", {"text": "다음 일"})[1]["job"]
    theirs = other.json("POST", "/api/ask", {"text": "다른 기기의 일"})[1]["job"]
    seen = state_of(phone, asking)["version"]

    polled = []
    poll = threading.Thread(target=lambda: polled.append(phone.json("GET", f"/api/job?id={asking}&seen={seen}")[0]))
    poll.start()
    time.sleep(0.1)
    started = time.time()
    response, _ = phone.request("POST", "/api/logout", {})
    assert response.status == 200 and "Max-Age=0" in response.getheader("Set-Cookie")
    poll.join(5)
    assert polled == [401] and time.time() - started < 5  # 기다리던 화면은 바로 로그인이 끝난 것을 안다

    jobs = dict(server.jobs)
    assert wait_for(lambda: jobs[asking].status == "done")
    assert jobs[asking].reply == "지우지 않았습니다."  # 열려 있던 질문은 아니요로 닫혔다
    assert jobs[waiting].stage == "cancelled" and jobs[waiting].reply
    assert other.finish(theirs)["reply"] == "끝."  # 다른 기기의 일은 그대로 한다
    assert gate.heard == ["확인하고 지워 줘", "다른 기기의 일"]
    assert not any(owner == jobs[asking].owner for owner, _ in server.keys)
    assert other.json("GET", "/api/me")[1]["signed_in"] is True

    # 연결을 해제한 기기가 맡긴 일은 그 뒤의 질문도 묻지 않고 아니요로 친다.
    job = remote_module.Job("owner")
    job.begin()
    job.release()
    begun = time.time()
    assert job.confirm("지울까요?") is False and time.time() - begun < 1 and job.status == "working"


def test_disconnecting_every_device(server, gate):
    phone, other, third = signed_in(server), signed_in(server), signed_in(server)
    gate.open.clear()
    running = other.json("POST", "/api/ask", {"text": "하는 중"})[1]["job"]
    assert gate.started.wait(5)
    waiting = third.json("POST", "/api/ask", {"text": "기다리는 중"})[1]["job"]
    assert phone.json("POST", "/api/logout", {"all": "true"})[0] == 200  # 참이 아니면 이 기기만
    assert other.json("GET", "/api/me")[1]["signed_in"] is True
    phone = signed_in(server)
    assert phone.json("POST", "/api/logout", {"all": True})[0] == 200
    for device in (phone, other, third):
        assert device.json("GET", "/api/me")[1] == {"signed_in": False, "name": "루온"}
        assert device.json("GET", "/api/works")[0] == 401
    assert json.loads(server.sessions.path.read_text(encoding="utf-8")) == {}
    assert server.jobs[waiting].stage == "cancelled" and server.keys == {}
    gate.open.set()
    assert wait_for(lambda: server.jobs[running].status == "done")
    assert gate.heard == ["하는 중"]
    assert signed_in(server).json("GET", "/api/me")[1]["signed_in"] is True  # 비밀번호로 다시 들어올 수 있다
    assert Phone(server.port).json("POST", "/api/logout", {"all": True})[0] == 401  # 로그인하지 않으면 아무도 내보낼 수 없다


def test_install_files_are_only_for_signed_in_phones(server):
    stranger = Phone(server.port)
    paths = ["/manifest.webmanifest", *remote_module.ICONS]
    for path in paths:
        response, raw = stranger.request("GET", path)
        assert response.status == 401 and b"PNG" not in raw, path
    phone = signed_in(server)
    response, raw = phone.request("GET", "/manifest.webmanifest")
    manifest = json.loads(raw)
    assert response.status == 200 and response.getheader("Content-Type").startswith("application/manifest+json")
    assert manifest["name"] == manifest["short_name"] == "루온" and manifest["display"] == "standalone"
    assert manifest["start_url"] == manifest["scope"] == "/" and manifest["lang"] == "ko"
    assert {icon["sizes"] for icon in manifest["icons"]} == {"192x192", "512x512"}
    assert [icon["purpose"] for icon in manifest["icons"]] == ["any", "any", "maskable"]
    for icon in manifest["icons"]:
        response, raw = phone.request("GET", icon["src"])
        width, height = int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")
        assert response.status == 200 and response.getheader("Content-Type") == "image/png" and raw[:8] == b"\x89PNG\r\n\x1a\n"
        assert f"{width}x{height}" == icon["sizes"] and response.getheader("X-Content-Type-Options") == "nosniff"
        assert response.getheader("Cache-Control") == "no-store"
    for path in ("/icon-1.png", "/icon-192.png/..", "/manifest.json", "/assistant/web/icon-192.png", "/app.html"):
        assert phone.request("GET", path)[0].status == 404, path

    # 화면은 로그인한 뒤에만 설치 설명서를 잇는다. 로그인 전의 화면에는 그 주소를 적어 두지 않는다.
    page = stranger.request("GET", "/")[1].decode()
    assert '<link rel="manifest"' not in page and 'manifest.crossOrigin = "use-credentials"' in page


def test_switchboard_skips_the_brain_when_the_turn_was_cancelled(ctx):
    board = Switchboard(ctx, Local())
    heard = []
    board.brain = type("Brain", (), {"ask": lambda self, text, log=True: heard.append(text) or "네."})()
    ctx.produced = ["앞의 것"]
    assert board.ask_remote("하지 마", lambda q: True, lambda n: None, begin=lambda: False) == ("", [])
    assert heard == [] and ctx.origin == "local" and ctx.produced == ["앞의 것"] and not board.lock.locked()
    assert board.ask_remote("해 줘", lambda q: True, lambda n: None, begin=lambda: True)[0] == "네." and len(heard) == 1
    assert board.ask_remote("해 줘", lambda q: True, lambda n: None)[0] == "네." and len(heard) == 2  # 예전 방식도 그대로


def test_a_desk_without_the_turn_hook_still_works(ctx, monkeypatch):
    monkeypatch.delenv("LUON_REMOTE_PASSWORD", raising=False)

    class OldDesk:
        def __init__(self):
            self.heard = []

        def ask_remote(self, text, confirm, on_tool):
            self.heard.append(text)
            return "네.", []

    old = OldDesk()
    remote = remote_module.Remote(old, ctx.config, str, port=0)
    assert remote.gated is False
    job, result = remote.submit("안녕", "token", KEY)
    assert result == "new" and wait_for(lambda: job.status == "done") and job.reply == "네." and job.stage == "done"
    assert remote.submit("안녕", "token", KEY) == (job, "same") and old.heard == ["안녕"]
    remote.server.server_close()
