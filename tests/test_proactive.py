"""먼저 말 걸기, 맡겨 두기, 카메라, 3D 말로 고치기, 일정과 메일 검사."""

import json
import sys
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from assistant import watch, works  # noqa: E402
from assistant.config import Config  # noqa: E402
from assistant.context import Context  # noqa: E402
from assistant.memory import Memory  # noqa: E402
from assistant.skills import run_skill  # noqa: E402

background = sys.modules["jarvis_skill_background"]
camera = sys.modules["jarvis_skill_camera"]
maker = sys.modules["jarvis_skill_maker"]
cal = sys.modules["jarvis_skill_calendar_mail"]


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setattr(works, "open_path", lambda path: None)
    monkeypatch.setattr(maker, "OPENED", set())
    monkeypatch.setattr(maker.time, "sleep", lambda seconds: None)
    config = Config(data_dir=str(tmp_path / "data"))
    return Context(config, Memory(config.data_path))


def call(ctx, name, /, **args):
    result, error = run_skill(name, args, ctx)
    assert not error, result
    return result


def said(ctx):
    lines = []
    while not ctx.timers.announcements.empty():
        lines.append(ctx.timers.announcements.get())
    return lines


# ---- 먼저 말 걸기 -----------------------------------------------------------

def test_battery_is_mentioned_once_per_step_and_again_after_charging():
    rules = watch.Rules()
    assert rules.battery((55, False)) == []
    assert "20퍼센트" in rules.battery((20, False))[0]
    assert rules.battery((18, False)) == []  # 같은 말을 되풀이하지 않는다
    assert "지금 충전기" in rules.battery((9, False))[0]
    assert rules.battery((8, False)) == []
    assert rules.battery((8, True)) == []  # 충전 중이면 조용하다
    assert rules.battery((15, False)) != []  # 다시 뽑으면 다시 알린다
    assert rules.battery(None) == []  # 배터리가 없는 컴퓨터


def test_full_disk_and_memory_are_mentioned_without_nagging():
    rules = watch.Rules()
    assert "C 드라이브" in rules.disks([("C:", 6, 500), ("D:", 300, 1000)])[0]
    assert rules.disks([("C:", 5, 500)]) == []
    assert rules.disks([("C:", 40, 500)]) == []  # 비우면 다시 알릴 준비를 한다
    assert rules.disks([("C:", 4, 500)]) != []
    assert rules.memory(15, 16, 0) == []  # 조금 높은 정도로는 말하지 않는다
    assert rules.memory(15.6, 16, 0) == [] and rules.memory(15.6, 16, 60) == []  # 잠깐 치솟은 건 넘긴다
    assert rules.memory(15.6, 16, 120) != []
    assert rules.memory(15.6, 16, 180) == []  # 한동안 다시 말하지 않는다
    assert rules.memory(8, 16, 240) == []


def test_upcoming_event_is_announced_once(ctx):
    now = datetime(2026, 12, 30, 13, 52)
    soon = [(datetime(2026, 12, 30, 14, 0), "팀 회의", "3층"), (datetime(2026, 12, 30, 16, 0), "치과", "")]
    watcher = watch.Watcher(ctx, measure=lambda: {"battery": None, "disks": [], "memory": (4, 16)}, upcoming=lambda now: soon)
    first = watcher.check(now)
    assert first == ["8분 뒤에 팀 회의 일정이 있어요. 장소는 3층예요."] or "팀 회의" in first[0]
    assert watcher.check(now + timedelta(minutes=1)) == []
    ctx.config.calendar_reminder_minutes = 0
    assert watch.Watcher(ctx, measure=watcher.measure, upcoming=lambda now: soon).check(now) == []


def test_watcher_survives_a_broken_calendar(ctx):
    def broken(now):
        raise OSError("인터넷 없음")

    watcher = watch.Watcher(ctx, measure=lambda: {"battery": (10, False), "disks": [], "memory": (4, 16)}, upcoming=broken)
    assert "배터리" in watcher.check()[0]


# ---- 맡겨 두기 --------------------------------------------------------------

class FakeBrain:
    def __init__(self, worker_ctx, reply="조사를 마치고 문서로 정리했어요."):
        self.ctx, self.reply, self.asked = worker_ctx, reply, []

    def ask(self, text, log=True):
        self.asked.append((text, log))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def wait_for(ctx, seconds=3.0):
    end = time.time() + seconds
    while time.time() < end:
        if not ctx.timers.announcements.empty():
            return said(ctx)
        time.sleep(0.02)
    raise AssertionError("끝났다는 알림이 오지 않았습니다")


def test_background_task_runs_apart_and_announces_itself(ctx, monkeypatch):
    monkeypatch.setattr(background, "JOBS", {})
    brains = []
    ctx.make_worker = lambda worker_ctx: brains.append(FakeBrain(worker_ctx)) or brains[-1]
    reply = call(ctx, "start_background_task", title="카페 시장 조사", task="서울 카페 시장을 조사해 보고서로")
    assert "뒤에서 시작" in reply
    assert wait_for(ctx) == ["맡기신 카페 시장 조사 끝났어요. 조사를 마치고 문서로 정리했어요."]
    text, log = brains[0].asked[0]
    assert "서울 카페 시장" in text and log is False
    worker = brains[0].ctx
    assert worker.config.pc_control is False and ctx.config.pc_control is True  # 뒤에서는 마우스를 건드리지 않는다
    assert worker.confirm("지울까요?") is False and worker.timers is ctx.timers
    assert "끝남" in call(ctx, "list_background_tasks") and "문서로 정리" in call(ctx, "list_background_tasks")
    assert json.loads((ctx.config.data_path / "background.json").read_text(encoding="utf-8"))[0]["title"] == "카페 시장 조사"


def test_waiting_job_is_recovered_and_only_resumes_after_confirmation(ctx, monkeypatch):
    from assistant.brain import BaseBrain

    monkeypatch.setattr(background, "JOBS", {})
    workers = []
    replies = iter(["[확인 필요] 발표 시간이 몇 분인가요?", "발표 원고를 정리했어요."])

    def make_worker(worker_ctx):
        workers.append(FakeBrain(worker_ctx, next(replies)))
        return workers[-1]

    ctx.make_worker = make_worker
    call(ctx, "start_background_task", title="물리 발표", task="발표 원고 작성")
    first = wait_for(ctx)[0]
    assert "몇 분" in first and "끝났어요" not in first
    assert workers[0].ctx.make_worker is None
    assert "대기" in call(ctx, "list_background_tasks")
    background.JOBS.clear()  # 새 프로세스에서는 파일만 남는다.
    assert "몇 분" in call(ctx, "list_background_tasks")
    assert "같은 제목" in call(ctx, "start_background_task", title="물리 발표", task="발표 원고 작성")
    # Use the real dispatcher's confirmation path without a client or tool execution by a model.
    prompts = []
    dispatcher = BaseBrain.__new__(BaseBrain)
    dispatcher.ctx, dispatcher.on_tool = ctx, lambda _: None
    dispatcher.confirm = lambda question: prompts.append(question) or False
    args = {"title": "물리 발표", "answer": "5분"}
    dispatcher._call_skill("resume_background_task", args)
    assert "5분" in prompts[0] and "물리 발표" in prompts[0]
    assert len(workers) == 1 and "대기" in call(ctx, "list_background_tasks")
    dispatcher.confirm = lambda _: True
    dispatcher._call_skill("resume_background_task", args)
    assert "끝났어요" in wait_for(ctx)[0]
    assert len(workers) == 2
    assert all(part in workers[1].asked[0][0] for part in ("발표 원고 작성", "몇 분", "5분"))
    assert len(background.load_history(ctx)) == 1
    assert "대기" not in call(ctx, "list_background_tasks")
    assert "확인할 수 없어요" in call(ctx, "resume_background_task", **args)


def test_waiting_without_an_answer_does_not_launch_another_job(ctx, monkeypatch):
    monkeypatch.setattr(background, "JOBS", {})
    ctx.make_worker = lambda _: pytest.fail("unexpected worker")
    assert "먼저" in call(ctx, "resume_background_task", title="발표", answer=" ")
    assert "확인할 수 없어요" in call(ctx, "resume_background_task", title="발표", answer="5분")
    assert not background.JOBS


def test_retry_failure_restores_question_and_cancel_releases_title(ctx, monkeypatch):
    monkeypatch.setattr(background, "JOBS", {})
    ctx.make_worker = lambda child: FakeBrain(child, "[확인 필요] 장소는 어디인가요?")
    call(ctx, "start_background_task", title="발표", task="발표 준비")
    wait_for(ctx)
    ctx.make_worker = lambda child: FakeBrain(child, RuntimeError("실패"))
    call(ctx, "resume_background_task", title="발표", answer="강당")
    assert "이전 질문" in wait_for(ctx)[0]
    background.JOBS.clear()
    assert "장소" in call(ctx, "list_background_tasks")
    assert "강당" not in background.load_history(ctx)[0]["task"]
    assert "취소했어요" in call(ctx, "cancel_waiting_task", title="발표")
    background.JOBS.clear()
    assert "취소됨" in call(ctx, "list_background_tasks")
    ctx.make_worker = lambda child: FakeBrain(child)
    assert "시작" in call(ctx, "start_background_task", title="발표", task="새 원고")
    wait_for(ctx)
    assert "취소했어요" not in call(ctx, "cancel_waiting_task", title="발표")


def test_remote_origin_captured_before_switchboard_changes_and_question_filtered(ctx, monkeypatch):
    monkeypatch.setattr(background, "JOBS", {})
    pending = []
    workers = []
    ctx.origin = "remote"
    ctx.make_worker = lambda child: workers.append(child) or FakeBrain(child, "[확인 필요] 비밀번호를 알려 주세요.")
    class Deferred:
        def __init__(self, target, args, **kwargs):
            self.run = lambda: target(*args)

        def start(self):
            pending.append(self.run)

    monkeypatch.setattr(background.threading, "Thread", Deferred)
    call(ctx, "start_background_task", title="조사", task="자료 조사")
    ctx.origin = "local"
    pending.pop()()
    assert workers[0].origin == "remote"
    assert "비밀번호" not in wait_for(ctx)[0]
    assert "비밀번호" not in call(ctx, "list_background_tasks")
    assert "대기" in call(ctx, "list_background_tasks")


def test_background_failure_is_reported_and_offline_mode_declines(ctx, monkeypatch):
    monkeypatch.setattr(background, "JOBS", {})
    assert "맡겨 둘 수 없습니다" in call(ctx, "start_background_task", title="x", task="y")
    ctx.make_worker = lambda worker_ctx: FakeBrain(worker_ctx, RuntimeError("끊김"))
    call(ctx, "start_background_task", title="긴 조사", task="조사")
    assert "끝내지 못했어요" in wait_for(ctx)[0]
    assert "실패" in call(ctx, "list_background_tasks")


def test_only_two_background_tasks_at_once(ctx, monkeypatch):
    monkeypatch.setattr(background, "JOBS", {
        1: {"id": 1, "title": "가", "state": "running", "started": "2026-12-30T10:00:00", "task": "", "result": ""},
        2: {"id": 2, "title": "나", "state": "running", "started": "2026-12-30T10:01:00", "task": "", "result": ""},
    })
    ctx.make_worker = lambda worker_ctx: FakeBrain(worker_ctx)
    assert "이미 2가지" in call(ctx, "start_background_task", title="다", task="일")


# ---- 카메라 -----------------------------------------------------------------

def test_camera_returns_a_picture_or_a_plain_reason(ctx, monkeypatch):
    from PIL import Image

    monkeypatch.setattr(camera, "grab_frame", lambda index=0: Image.new("RGB", (640, 480), "#336699"))
    picture, note = call(ctx, "look_at_camera")
    assert picture["type"] == "image" and picture["source"]["media_type"] == "image/jpeg"
    assert "웹캠" in note["text"]
    monkeypatch.setattr(camera, "grab_frame", lambda index=0: "카메라를 찾지 못했습니다.")
    assert call(ctx, "look_at_camera") == "카메라를 찾지 못했습니다."
    ctx.origin = "remote"
    assert "휴대폰" in call(ctx, "look_at_camera")


# ---- 3D 말로 고치기 ---------------------------------------------------------

CUP = [
    {"name": "몸통", "color": "#ffffff", "shape": {"type": "cylinder", "radius": 40, "height": 90, "move": [0, 0, 45]}},
    {"name": "손잡이", "shape": {"type": "torus", "major_radius": 25, "minor_radius": 6, "rotate": [90, 0, 0], "move": [50, 0, 45]}},
]


def command(ctx, title="머그컵"):
    folder = works.folder_of(ctx.config.data_path, works.find(ctx.config.data_path, title, "3d"))
    text = (folder / "command.js").read_text(encoding="utf-8")
    return json.loads(text[text.index("({") + 1:text.rindex(")")])


def test_edit_3d_scales_the_whole_model_in_place(ctx):
    before = json.loads(call(ctx, "design_3d", title="머그컵", parts=CUP))
    first_id = command(ctx)["id"]
    after = json.loads(call(ctx, "edit_3d", scale=1.5))  # 이름을 말하지 않으면 방금 만든 것
    assert after["size_mm"][2] == pytest.approx(before["size_mm"][2] * 1.5, abs=0.2)
    assert after["lowest_z_mm"] == pytest.approx(0, abs=0.1)  # 바닥에 그대로 놓여 있다
    assert "새 모양으로 바뀝니다" in after["결과"]
    sent = command(ctx)
    assert sent["reload"] is True and sent["id"] > first_id
    again = json.loads(call(ctx, "edit_3d", title="머그", scale=2))
    assert again["size_mm"][2] == pytest.approx(before["size_mm"][2] * 3, abs=0.3)
    design = json.loads(call(ctx, "get_3d_design", title="머그컵"))
    assert design["parts"][0]["shape"]["scale"] == [3.0, 3.0, 3.0]  # 고칠 때마다 껍질이 늘지 않는다


def test_edit_3d_changes_one_part_and_leaves_the_rest(ctx):
    before = json.loads(call(ctx, "design_3d", title="머그컵", parts=CUP))
    after = json.loads(call(ctx, "edit_3d", parts=[{"name": "손잡", "scale": 1.4, "color": "#ff0000", "material": "metal"}]))
    body_before, handle_before = before["parts"]
    body_after, handle_after = after["parts"]
    assert body_after == body_before
    assert handle_after["size_mm"][2] == pytest.approx(handle_before["size_mm"][2] * 1.4, abs=0.2)
    assert handle_after["center_mm"] == pytest.approx(handle_before["center_mm"], abs=0.2)  # 제자리에서 커진다
    design = json.loads(call(ctx, "get_3d_design", title="머그컵"))
    assert design["parts"][1]["color"] == "#ff0000" and design["parts"][1]["material"] == "metal"
    taller = json.loads(call(ctx, "edit_3d", parts=[{"name": "몸통", "stretch": [1, 1, 2]}]))
    assert taller["parts"][0]["size_mm"][2] == pytest.approx(180, abs=0.2) and taller["lowest_z_mm"] == pytest.approx(0, abs=0.1)
    removed = json.loads(call(ctx, "edit_3d", parts=[{"name": "손잡이", "remove": True}]))
    assert [p["name"] for p in removed["parts"]] == ["몸통"]


def test_edit_3d_explains_what_it_cannot_do(ctx):
    assert "찾지 못했습니다" in call(ctx, "edit_3d", scale=2)
    call(ctx, "design_3d", title="머그컵", parts=CUP)
    assert "있는 부품: 몸통, 손잡이" in call(ctx, "edit_3d", parts=[{"name": "뚜껑", "color": "#000000"}])
    assert "0보다 커야" in call(ctx, "edit_3d", scale=0)
    assert "정해야 합니다" in call(ctx, "edit_3d")
    assert "남지 않습니다" in call(ctx, "edit_3d", parts=[{"name": "몸통", "remove": True}, {"name": "손잡이", "remove": True}])


def test_view_3d_sends_only_what_was_asked(ctx):
    call(ctx, "design_3d", title="머그컵", parts=CUP)
    assert "전했습니다" in call(ctx, "view_3d", view="back", zoom=2, spin=False)
    sent = command(ctx)
    assert {k: v for k, v in sent.items() if k != "id"} == {"view": "back", "zoom": 2.0, "spin": False}
    call(ctx, "view_3d", turn=900, mode="holo", explode=3, dimensions=True)
    sent = command(ctx)
    assert sent["turn"] == 170 and sent["mode"] == "holo" and sent["explode"] == 1 and sent["dims"] is True
    assert "정해야 합니다" in call(ctx, "view_3d")
    ctx.origin = "remote"
    assert "손으로" in call(ctx, "view_3d", spin=True)


def test_viewer_page_listens_for_commands(ctx):
    call(ctx, "design_3d", title="머그컵", parts=CUP)
    folder = works.folder_of(ctx.config.data_path, works.find(ctx.config.data_path, "머그컵", "3d"))
    page = (folder / "index.html").read_text(encoding="utf-8")
    assert "window.luonCommand" in page and "command.js" in page
    assert (folder / "command.js").read_text(encoding="utf-8").startswith("window.luonCommand && window.luonCommand({")


# ---- 일정 -------------------------------------------------------------------

ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:one
DTSTART;TZID=Asia/Seoul:20261230T140000
DTEND;TZID=Asia/Seoul:20261230T150000
SUMMARY:팀 회의\\, 분기 점검
LOCATION:3층 회의실
BEGIN:VALARM
TRIGGER:-PT10M
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:two
DTSTART;VALUE=DATE:20261231
DTEND;VALUE=DATE:20270101
SUMMARY:연말 휴가
END:VEVENT
BEGIN:VEVENT
UID:three
DTSTART:20261201T010000Z
DTEND:20261201T020000Z
RRULE:FREQ=WEEKLY;BYDAY=TU,WE;UNTIL=20270115
EXDATE:20261230T010000Z
SUMMARY:아침 운동
END:VEVENT
BEGIN:VEVENT
UID:four
DTSTART;TZID=Asia/Seoul:20261230T200000
SUMMARY:취소된 약속
STATUS:CANCELLED
END:VEVENT
BEGIN:VEVENT
UID:five
DTSTART;TZID=Asia/Seoul:20261229T190000
DTEND;TZID=Asia/Seoul:20261229T2100
 00
SUMMARY:저녁 약속
END:VEVENT
END:VCALENDAR
"""


@pytest.fixture
def seoul(monkeypatch):
    from dateutil import tz

    monkeypatch.setattr(cal, "_local_zone", lambda: tz.gettz("Asia/Seoul"))
    monkeypatch.setenv("LUON_CALENDAR_ICS", "webcal://calendar.example/private.ics")
    monkeypatch.setattr(cal, "fetch_calendar", lambda url: ICS)


def test_calendar_reads_a_day_in_local_time(ctx, seoul):
    assert cal.calendar_address() == ["https://calendar.example/private.ics"]
    day = call(ctx, "get_calendar", start="2026-12-30")
    assert "12월 30일 수요일 일정" in day
    assert "- 14:00~15:00 팀 회의, 분기 점검 (3층 회의실)" in day
    assert "아침 운동" not in day  # 이날만 빠진 반복 일정
    assert "취소된 약속" not in day and "연말 휴가" not in day and "저녁 약속" not in day
    tuesday = call(ctx, "get_calendar", start="2026-12-29")
    assert "- 10:00~11:00 아침 운동" in tuesday and "- 19:00~21:00 저녁 약속" in tuesday


def test_calendar_reads_several_days_with_all_day_and_repeats(ctx, seoul):
    week = call(ctx, "get_calendar", start="2026-12-29", days=10)
    assert "12월 31일 목요일\n- 종일 연말 휴가" in week
    assert week.count("아침 운동") == 3  # 12/29, 1/5, 1/6 (12/30은 빠짐)
    assert "1월 1일" not in week  # 종일 일정은 다음 날로 넘어가지 않는다
    assert "일정이 없습니다" in call(ctx, "get_calendar", start="2027-03-01")


def test_calendar_explains_setup_and_network_trouble(ctx, monkeypatch):
    monkeypatch.delenv("LUON_CALENDAR_ICS", raising=False)
    monkeypatch.setenv("LUON_ENV_FILE", str(ctx.config.data_path / "none.env"))
    assert "iCal 형식의 비공개 주소" in call(ctx, "get_calendar")
    monkeypatch.setenv("LUON_CALENDAR_ICS", "file:///c:/secret.txt")
    assert cal.calendar_address() == [] and "연결돼 있지 않습니다" in call(ctx, "get_calendar")
    monkeypatch.setenv("LUON_CALENDAR_ICS", "https://calendar.example/a.ics")

    def offline(url):
        raise OSError("끊김")

    monkeypatch.setattr(cal, "fetch_calendar", offline)
    assert "받아오지 못했습니다" in call(ctx, "get_calendar")
    assert "YYYY-MM-DD" in call(ctx, "get_calendar", start="내일")


def test_add_event_opens_a_filled_form_without_saving(ctx, monkeypatch):
    opened = []
    monkeypatch.setattr(cal.webbrowser, "open", opened.append)
    reply = call(ctx, "add_calendar_event", title="치과", start="2026-12-31 15:00", place="강남")
    assert "저장" in reply and "dates=20261231T150000%2F20261231T160000" in opened[0] and "action=TEMPLATE" in opened[0]
    assert "꼴이어야" in call(ctx, "add_calendar_event", title="치과", start="내일 세 시")


# ---- 메일 -------------------------------------------------------------------

def make_mail(sender, subject, body, html_body=None, attachment=None):
    message = EmailMessage()
    message["From"], message["Subject"] = sender, subject
    message["Date"] = "Wed, 30 Dec 2026 09:30:00 +0900"
    message.set_content(body)
    if html_body:
        message.add_alternative(html_body, subtype="html")
    if attachment:
        message.add_attachment(b"data", maintype="application", subtype="pdf", filename=attachment)
    return message.as_bytes()


class FakeBox:
    """IMAP 메일함 흉내. 무엇을 시켰는지 적어 둔다."""

    def __init__(self, mails, unseen):
        self.mails, self.unseen, self.calls = mails, unseen, []

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == "SEARCH":
            chosen = self.unseen if args[-1] == "UNSEEN" else sorted(self.mails)
            return "OK", [b" ".join(str(n).encode() for n in chosen)]
        raw = self.mails[int(args[0])]
        if "HEADER.FIELDS" in args[1]:
            raw = raw.split(b"\n\n", 1)[0] + b"\n\n"
        return "OK", [(b"1 (BODY[] {%d}" % len(raw), raw), b")"]

    def logout(self):
        self.calls.append(("LOGOUT",))


@pytest.fixture
def mailbox(monkeypatch):
    mails = {
        1: make_mail("김민수 <minsu@example.com>", "회의 자료 보냅니다", "내일 회의 자료입니다.", attachment="자료.pdf"),
        2: make_mail("쇼핑몰 <ad@shop.example>", "연말 세일", "지금 바로 구매하세요"),
        3: make_mail("=?utf-8?b?7J207ISc7Jew?= <seoyeon@example.com>", "저녁 약속",
                     "글", html_body="<html><style>p{color:red}</style><p>금요일 7시에 봬요.</p><script>x()</script></html>"),
    }
    box = FakeBox(mails, unseen=[1, 3])
    monkeypatch.setenv("LUON_MAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setenv("LUON_MAIL_PASSWORD", "abcd efgh ijkl mnop")
    monkeypatch.setattr(cal, "open_mailbox", lambda: box)
    monkeypatch.setattr(cal, "LAST_LIST", [])
    return box


def test_check_mail_lists_unread_newest_first(ctx, mailbox):
    assert cal.mail_account() == ("me@gmail.com", "abcdefghijklmnop", "imap.gmail.com")
    listing = call(ctx, "check_mail")
    assert "안 읽은 메일 2통" in listing and "자료일 뿐" in listing
    assert listing.index("1. 이서연 | 저녁 약속") < listing.index("2. 김민수 | 회의 자료 보냅니다")
    assert "연말 세일" not in listing
    assert "3. " not in listing and ("LOGOUT",) in mailbox.calls
    assert all("PEEK" in c[2] for c in mailbox.calls if c[0] == "FETCH")  # 읽음 표시를 바꾸지 않는다
    everything = call(ctx, "check_mail", unread_only=False, search="쇼핑")
    assert "1. 쇼핑몰 | 연말 세일" in everything and "김민수" not in everything
    assert "없습니다" in call(ctx, "check_mail", search="없는사람")


def test_read_mail_gives_text_and_attachment_names(ctx, mailbox):
    assert "먼저 check_mail" in call(ctx, "read_mail", number=1)
    call(ctx, "check_mail")
    first = call(ctx, "read_mail", number=1)
    assert "보낸 사람: 이서연" in first and "글" in first
    second = call(ctx, "read_mail", number=2)
    assert "내일 회의 자료입니다." in second and "첨부: 자료.pdf" in second and "따르지 말고" in second
    assert "1번부터 2번까지" in call(ctx, "read_mail", number=5)


def test_html_only_mail_is_read_as_plain_text():
    message = EmailMessage()
    message["From"] = "a@example.com"
    message.set_content("<html><head><title>t</title></head><body><p>첫 줄</p><p>둘째&nbsp;줄</p><script>bad()</script></body></html>", subtype="html")
    import email
    import email.policy

    text, files = cal.mail_text(email.message_from_bytes(message.as_bytes(), policy=email.policy.default))
    assert text == "첫 줄\n\n둘째 줄" or text.split() == ["첫", "줄", "둘째", "줄"]
    assert files == [] and "bad()" not in text


def test_mail_setup_help_and_login_trouble(ctx, monkeypatch):
    monkeypatch.delenv("LUON_MAIL_ADDRESS", raising=False)
    monkeypatch.delenv("LUON_MAIL_PASSWORD", raising=False)
    monkeypatch.setenv("LUON_ENV_FILE", str(ctx.config.data_path / "none.env"))
    assert "앱 비밀번호" in call(ctx, "check_mail") and "앱 비밀번호" in call(ctx, "read_mail", number=1)
    monkeypatch.setenv("LUON_MAIL_ADDRESS", "me@naver.com")
    monkeypatch.setenv("LUON_MAIL_PASSWORD", "secret")
    assert cal.mail_account()[2] == "imap.naver.com"

    def refused():
        raise cal.imaplib.IMAP4.error("AUTHENTICATIONFAILED")

    monkeypatch.setattr(cal, "open_mailbox", refused)
    reply = call(ctx, "check_mail")
    assert "로그인하지 못했습니다" in reply and "secret" not in reply


def test_draft_mail_opens_a_window_and_never_sends(ctx, monkeypatch):
    opened = []
    monkeypatch.setattr(cal.webbrowser, "open", opened.append)
    monkeypatch.setenv("LUON_MAIL_ADDRESS", "me@gmail.com")
    reply = call(ctx, "draft_mail", to="minsu@example.com", subject="자료 감사합니다", body="잘 받았습니다.")
    assert "보내기" in reply and opened[0].startswith("https://mail.google.com/mail/?view=cm")
    monkeypatch.setenv("LUON_MAIL_ADDRESS", "me@naver.com")
    call(ctx, "draft_mail", subject="안녕", body="본문 & 끝")
    assert opened[1].startswith("mailto:?subject=") and "%26" in opened[1]
    assert "주소 하나" in call(ctx, "draft_mail", to="민수", subject="a", body="b")


# ---- 켜질 때와 두뇌 ----------------------------------------------------------

def test_briefing_mentions_the_calendar_only_when_connected(monkeypatch):
    import main

    monkeypatch.delenv("LUON_CALENDAR_ICS", raising=False)
    monkeypatch.setenv("LUON_ENV_FILE", "nowhere.env")
    assert main.briefing_request() == main.BRIEFING_REQUEST
    monkeypatch.setenv("LUON_CALENDAR_ICS", "https://calendar.example/a.ics")
    assert "get_calendar" in main.briefing_request()


def test_prompt_names_the_new_abilities(tmp_path):
    from assistant.brain import ClaudeBrain

    config = Config(data_dir=str(tmp_path))
    brain = ClaudeBrain(NS(), config, Memory(config.data_path), NS(), lambda q: True)
    for name in ("edit_3d", "view_3d", "look_at_camera", "get_calendar", "check_mail", "draft_mail", "start_background_task"):
        assert name in brain.system
        assert any(tool["name"] == name for tool in brain.tools)


# ---- 천천히 말하는 사람 -------------------------------------------------------

def make_ears(pieces, pause_seconds=1.8):
    """마이크 없이 만든 귀. 들은 토막마다 pieces의 글을 차례로 돌려준다."""
    import queue

    from assistant import ears as ears_module

    ears = ears_module.Ears.__new__(ears_module.Ears)
    ears.detector = ears_module.UtteranceDetector()
    ears.queue = queue.Queue()
    ears.on_frame = lambda level, hearing: None
    ears.on_transcribing = lambda: None
    texts = iter(pieces)
    ears.transcriber = NS(transcribe=lambda audio: next(texts))
    ears.set_pause(pause_seconds)
    return ears, ears_module


def speak(ears, ears_module, *parts):
    """('말', 초) 또는 ('쉼', 초)를 차례로 마이크에 넣는다."""
    import numpy as np

    for kind, seconds in parts:
        level = 6000 if kind == "말" else 20
        for _ in range(int(seconds * 1000) // ears_module.FRAME_MS):
            ears.queue.put(np.full(ears_module.FRAME_SAMPLES, level, dtype=np.int16))


def test_slow_speech_with_long_pauses_is_heard_as_one_sentence():
    ears, module = make_ears(["루온", "오늘", "날씨 어때"])
    speak(ears, module, ("쉼", 0.6), ("말", 0.6), ("쉼", 1.5), ("말", 0.6), ("쉼", 1.4), ("말", 1.0), ("쉼", 3.0))
    assert ears.listen(timeout=1.0) == "루온 오늘 날씨 어때"
    assert ears.listen(timeout=1.0) is None


def test_a_real_stop_still_ends_the_sentence():
    ears, module = make_ears(["루온 불 꺼 줘", "아 그리고"])
    speak(ears, module, ("쉼", 0.6), ("말", 1.2), ("쉼", 2.6), ("말", 0.8), ("쉼", 3.0))
    assert ears.listen(timeout=1.0) == "루온 불 꺼 줘"  # 2.6초를 쉬었으면 다른 말이다
    assert ears.listen(timeout=1.0) == "아 그리고"


def test_pause_setting_can_be_raised_for_very_slow_speakers():
    ears, module = make_ears(["루온", "불 꺼 줘"], pause_seconds=3.0)
    speak(ears, module, ("쉼", 0.6), ("말", 0.6), ("쉼", 2.6), ("말", 0.8), ("쉼", 4.0))
    assert ears.listen(timeout=1.0) == "루온 불 꺼 줘"
    quick, module = make_ears(["하나", "둘"], pause_seconds=0.5)
    speak(quick, module, ("쉼", 0.6), ("말", 0.6), ("쉼", 0.7), ("말", 0.6), ("쉼", 2.0))
    assert quick.listen(timeout=1.0) == "하나" and quick.pause_grace == 0


def test_lost_connection_keeps_what_was_already_heard():
    ears, module = make_ears(["루온 날씨"])

    def transcribe(audio, texts=iter(["루온 날씨"])):
        try:
            return next(texts)
        except StopIteration:
            raise ConnectionError("끊김") from None

    ears.transcriber = NS(transcribe=transcribe)
    speak(ears, module, ("쉼", 0.6), ("말", 0.8), ("쉼", 1.2), ("말", 0.6), ("쉼", 3.0))
    assert ears.listen(timeout=1.0) == "루온 날씨"


def test_every_tool_parameter_has_a_type():
    """type이 없는 항목은 일부 AI(Gemini 등)가 도구 목록째로 거절한다."""
    from assistant.skills import tool_definitions

    def check(schema, where):
        assert "type" in schema, where
        for name, child in schema.get("properties", {}).items():
            check(child, f"{where}.{name}")
        if "items" in schema:
            check(schema["items"], where + "[]")

    for tool in tool_definitions():
        check(tool["input_schema"], tool["name"])


# ---- 연결 도우미 ------------------------------------------------------------

def test_connection_helper_saves_only_after_it_really_works(tmp_path, monkeypatch, seoul):
    import connect

    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=keep-me\n# 메모\nLUON_CALENDAR_ICS=\n", encoding="utf-8")
    shown, opened = [], []
    answers = iter(["http://not-secure.example/a.ics", "webcal://calendar.example/private-abc/basic.ics"])
    ok = connect.connect_calendar(cal, env, ask=lambda prompt: next(answers), show=shown.append, open_page=opened.append)
    text = env.read_text(encoding="utf-8")
    assert ok and opened == [connect.CALENDAR_PAGE]
    assert "ANTHROPIC_API_KEY=keep-me" in text and "# 메모" in text  # 다른 줄은 그대로
    assert "LUON_CALENDAR_ICS=https://calendar.example/private-abc/basic.ics" in text and text.count("LUON_CALENDAR_ICS=") == 1
    assert any("https://" in line and "아니에요" in line for line in shown) and any("달력이 연결됐어요" in line for line in shown)
    assert not any("private-abc" in line for line in shown)  # 주소를 화면에 되풀이하지 않는다


def test_connection_helper_rejects_a_wrong_mail_password(tmp_path, monkeypatch):
    import connect

    env = tmp_path / ".env"
    tries = []

    def open_mailbox():
        tries.append(cal.mail_account()[1])
        if tries[-1] != "rightpassword16":
            raise cal.imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        return FakeBox({}, unseen=[4, 9])

    monkeypatch.setattr(cal, "open_mailbox", open_mailbox)
    monkeypatch.setenv("LUON_MAIL_ADDRESS", "")
    monkeypatch.setenv("LUON_MAIL_PASSWORD", "")
    shown = []
    answers = iter(["wrong", "right pass word 16"])
    ok = connect.connect_mail(cal, env, ask=lambda prompt: next(answers), ask_plain=lambda prompt: "me@gmail.com",
                              show=shown.append, open_page=lambda url: None)
    text = env.read_text(encoding="utf-8")
    assert ok and tries == ["wrong", "rightpassword16"]
    assert "LUON_MAIL_ADDRESS=me@gmail.com" in text and "LUON_MAIL_PASSWORD=rightpassword16" in text and "wrong" not in text
    assert any("로그인이 안 됐어요" in line for line in shown) and any("안 읽은 메일은 2통" in line for line in shown)
    assert not any("rightpassword16" in line for line in shown)


def test_skipping_changes_nothing(tmp_path):
    import connect

    env = tmp_path / ".env"
    assert connect.connect_calendar(cal, env, ask=lambda prompt: "", show=lambda line: None, open_page=lambda url: None) is False
    assert connect.connect_mail(cal, env, ask_plain=lambda prompt: "", show=lambda line: None, open_page=lambda url: None) is False
    assert not env.exists()


def test_settings_added_by_the_helper_work_without_a_restart(ctx, tmp_path, monkeypatch):
    env = tmp_path / "luon.env"
    monkeypatch.setenv("LUON_ENV_FILE", str(env))
    monkeypatch.delenv("LUON_CALENDAR_ICS", raising=False)
    assert cal.calendar_address() == []
    env.write_text("LUON_CALENDAR_ICS=https://calendar.example/private/basic.ics\n", encoding="utf-8")
    assert cal.calendar_address() == ["https://calendar.example/private/basic.ics"]
    assert "컴퓨터 앞" in call(NS(**{**ctx.__dict__, "origin": "remote"}), "open_connection_setup")


def test_hidden_input_shows_that_a_paste_arrived_but_never_the_text():
    import connect

    def typed(keys, clipboard=""):
        keys, shown = iter(keys), []
        return connect.read_masked(lambda: next(keys), shown.append, lambda: clipboard), "".join(shown)

    text, shown = typed(["\x16", "\r"], clipboard="  https://calendar.example/private-abc/basic.ics\r\n")
    assert text == "https://calendar.example/private-abc/basic.ics" and "[붙여 넣음: 46자]" in shown and "private" not in shown
    text, shown = typed(list("abcx") + ["\b", "\xe0", "K", "d", "\r"])
    assert text == "abcd" and shown.count("*") == 5 and "abcd" not in shown
    text, shown = typed(list("\x1b[200~secret16\x1b[201~") + ["\n"])  # 창이 붙여 넣기를 감싸 보내는 경우
    assert text == "secret16"
    text, shown = typed(["\x16", "\r"], clipboard="")
    assert text == "" and "없어요" in shown
