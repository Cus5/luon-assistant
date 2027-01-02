"""전체 점검에서 찾은 문제들을 고친 부분의 검사. 실제 창·프로그램·네트워크·클립보드는 쓰지 않는다."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from assistant import remote as remote_module
from assistant import works
from assistant.config import Config
from assistant.context import Context, Timers
from assistant.memory import Memory
from assistant.skills import REGISTRY, run_skill

files = sys.modules["jarvis_skill_files"]
pc = sys.modules["jarvis_skill_pc"]
cal = sys.modules["jarvis_skill_calendar_mail"]
home = sys.modules["jarvis_skill_home"]
maker = sys.modules["jarvis_skill_maker"]


@pytest.fixture
def ctx(tmp_path):
    config = Config(data_dir=str(tmp_path / "data"))
    return Context(config, Memory(config.data_path))


def run(ctx, name, /, **args):
    result, error = run_skill(name, args, ctx)
    assert not error, result
    return result


# ---- AI가 쓴 코드는 묻지 않고 실행되지 않는다 -----------------------------------


def test_showing_a_saved_program_opens_its_folder_and_never_runs_it(ctx, monkeypatch):
    opened = []
    monkeypatch.setattr(works, "open_path", opened.append)
    run(ctx, "make_program", title="계산기", code="print(1 + 1)", summary="더하기")
    reply = run(ctx, "open_work", title="계산기")
    assert [p.name for p in opened] == ["계산기"] and opened[0].is_dir()        # main.py가 아니라 폴더
    assert "실행하지는 않았습니다" in reply and "run_program" in reply


def test_opening_a_runnable_file_asks_first(ctx, tmp_path, monkeypatch):
    opened, asked = [], []
    monkeypatch.setattr(works, "open_path", opened.append)
    script, note = tmp_path / "go.py", tmp_path / "메모.txt"
    script.write_text("print(1)", encoding="utf-8")
    note.write_text("안녕", encoding="utf-8")
    ctx.confirm = lambda question: asked.append(question) or False
    assert run(ctx, "open_file", path=str(script)) == "실행하지 않았습니다." and opened == []
    assert "go.py" in asked[0]
    run(ctx, "open_file", path=str(note))
    assert opened == [note.resolve()] and len(asked) == 1                       # 글 파일은 묻지 않는다
    ctx.confirm = lambda question: True
    run(ctx, "open_file", path=str(script))
    assert opened[-1] == script.resolve()


def test_open_app_asks_before_starting_a_script_path(ctx, monkeypatch):
    started, asked = [], []
    monkeypatch.setattr(pc, "_need_windows", lambda: None)
    monkeypatch.setattr(pc, "find_shortcut", lambda name, folders: None)
    monkeypatch.setattr(pc, "start_menu_folders", lambda: [])
    monkeypatch.setattr(pc.os, "startfile", started.append, raising=False)
    ctx.confirm = lambda question: asked.append(question) or False
    assert run(ctx, "open_app", name=r"C:\data\works\계산기\main.py") == "실행하지 않았습니다."
    assert run(ctx, "open_app", name="helper.bat") == "실행하지 않았습니다."
    assert started == [] and len(asked) == 2
    run(ctx, "open_app", name="chrome")
    assert started == ["chrome"] and len(asked) == 2                            # 프로그램 이름은 묻지 않는다


# ---- 파일 ---------------------------------------------------------------------


def test_trash_refuses_where_there_is_no_recycle_bin(ctx, tmp_path, monkeypatch):
    sent = []
    target = tmp_path / "a.txt"
    target.write_text("x", encoding="utf-8")
    monkeypatch.setattr(files, "IS_WINDOWS", True)
    monkeypatch.setattr(files, "send_to_recycle_bin", sent.append)
    monkeypatch.setattr(files, "is_protected", lambda path: False)
    ctx.confirm = lambda question: True
    monkeypatch.setattr(files, "has_recycle_bin", lambda path: False)
    reply = run(ctx, "trash_files", paths=[str(target)])
    assert sent == [] and "지우지 않았습니다" in reply and target.exists()
    monkeypatch.setattr(files, "has_recycle_bin", lambda path: True)
    run(ctx, "trash_files", paths=[str(target)])
    assert sent == [[target.resolve()]]


def test_confirm_questions_name_the_files():
    ask = REGISTRY["trash_files"].confirm
    assert ask({"paths": [r"C:\자료\보고서.docx"]}) == "'보고서.docx' 휴지통으로 보낼까요?"
    assert ask({"paths": ["a.txt", "b.txt"]}) == "'a.txt'과 'b.txt' 휴지통으로 보낼까요?"
    assert ask({"paths": ["a.txt", "b.txt", "c.txt"]}) == "'a.txt' 등 3개 휴지통으로 보낼까요?"
    assert "'사진.jpg'" in REGISTRY["move_files"].confirm({"moves": [{"source": "다운로드/사진.jpg", "target": "사진/사진.jpg"}]})
    assert REGISTRY["move_files"].confirm({}) and REGISTRY["trash_files"].confirm({})      # 빈 입력에도 죽지 않는다


def test_spoken_folder_names_find_the_korean_onedrive_folders(tmp_path, monkeypatch):
    user = tmp_path / "user"
    (user / "OneDrive" / "바탕 화면").mkdir(parents=True)
    (user / "OneDrive" / "문서").mkdir()
    (user / "Downloads").mkdir()
    monkeypatch.setattr(files, "home", lambda: user)
    assert files.resolve("바탕화면") == (user / "OneDrive" / "바탕 화면").resolve()
    assert files.resolve("문서/보고서.docx") == (user / "OneDrive" / "문서" / "보고서.docx").resolve()
    assert files.resolve("다운로드") == (user / "Downloads").resolve()


def test_failed_moves_give_a_reason_a_person_can_follow():
    assert files.why(PermissionError("옮기면 안 되는 폴더")) == "옮기면 안 되는 폴더"
    assert "쓰는 중" in files.why(PermissionError(13, "denied")) and files.why(FileNotFoundError()) == "파일이 없음"


# ---- 작업물 -------------------------------------------------------------------


def test_same_title_of_another_kind_keeps_both_works(ctx):
    data = ctx.config.data_path
    report = works.save(data, "의자", "report", {"index.html": "보고서"}, "index.html")
    page = works.save(data, "의자", "webpage", {"index.html": "웹페이지"}, "index.html")
    again = works.save(data, "의자", "report", {"index.html": "고친 보고서"}, "index.html")
    assert report["slug"] == again["slug"] == "의자" and page["slug"] == "의자-2"
    assert (works.works_dir(data) / "의자" / "index.html").read_text(encoding="utf-8") == "고친 보고서"
    assert (works.works_dir(data) / "의자-2" / "index.html").read_text(encoding="utf-8") == "웹페이지"
    assert {m["kind"] for m in works.all_works(data)} == {"report", "webpage"}
    assert works.find(data, "의자", "webpage")["slug"] == "의자-2" and works.find(data, "의자")["kind"] == "report"  # 최근 것


def test_phone_card_for_slides_offers_the_preview_and_the_file(ctx):
    data = ctx.config.data_path
    meta = works.save(data, "발표", "slides", {"slides.pptx": b"PK", "index.html": "<p>미리 보기</p>"}, "slides.pptx")
    bare = works.save(data, "틀 채운 발표", "slides", {"slides.pptx": b"PK"}, "slides.pptx")
    describe = remote_module.Remote.describe_work
    gate = NS(data_dir=data)
    card = describe(gate, meta)
    assert card["url"].endswith("/index.html") and [f["name"] for f in card["files"]] == ["파워포인트 파일"]
    assert describe(gate, bare)["url"].endswith("/slides.pptx") and len(describe(gate, bare)["files"]) == 1


def test_diagram_drops_tags_that_lead_away_from_the_page(ctx, monkeypatch):
    monkeypatch.setattr(works, "open_path", lambda path: None)
    svg = '<svg viewBox="0 0 1 1"><circle r="1"/></svg><meta http-equiv="refresh" content="0;url=https://x.example"><svg><rect/></svg>'
    run(ctx, "draw_diagram", title="그림", svg=svg)
    page = (works.works_dir(ctx.config.data_path) / "그림" / "index.html").read_text(encoding="utf-8")
    assert "x.example" not in page and "<circle" in page and "<rect" in page


# ---- 달력과 메일 ----------------------------------------------------------------


def test_quoted_time_zone_does_not_lose_the_calendar():
    feed = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT", "SUMMARY:회의", 'DTSTART;TZID="Korea Standard Time":20270105T150000', "END:VEVENT",
        "BEGIN:VEVENT", "SUMMARY:점심", 'DTSTART;TZID="(UTC+09:00) Seoul":20270106T120000', "END:VEVENT",
        "BEGIN:VEVENT", "SUMMARY:보통", "DTSTART:20270107T090000Z", "END:VEVENT",
        "END:VCALENDAR",
    ])
    events = cal.parse_events(feed)
    assert [e["title"] for e in events] == ["회의", "점심", "보통"]
    assert (events[0]["start"].hour, events[1]["start"].hour) == (15, 12)
    assert cal._split_line('DTSTART;TZID="(UTC+09:00) Seoul":20270106T120000') == ('DTSTART;TZID="(UTC+09:00) Seoul"', "20270106T120000")
    assert cal._split_line("NO COLON HERE") is None


def test_long_mail_body_goes_to_the_clipboard_instead_of_being_lost():
    shown, copied = [], []
    full, short = "https://mail.example/?" + "가" * 400 * 9, "https://mail.example/?su=x"
    assert cal.open_compose(full, short, "긴 본문", show=shown.append, copy=lambda text: copied.append(text) or True) == "copied"
    assert shown == [short] and copied == ["긴 본문"]
    assert cal.open_compose("https://mail.example/?b=1", short, "짧은 본문", show=shown.append, copy=copied.append) == "opened"
    assert copied == ["긴 본문"]
    assert cal.open_compose("https://mail.example/?b=1", short, "본문", show=lambda url: False, copy=lambda text: True) == "failed"
    assert cal.open_compose(full, short, "본문", show=lambda url: True, copy=lambda text: False) == "bare"


def test_draft_mail_tells_about_the_copied_body(ctx, monkeypatch):
    opened, copied = [], []
    monkeypatch.setattr(cal.webbrowser, "open", opened.append)
    monkeypatch.setattr(cal, "copy_text", lambda text: copied.append(text) or True)
    monkeypatch.setenv("LUON_MAIL_ADDRESS", "me@gmail.com")
    body = "안녕하세요. " * 80
    reply = run(ctx, "draft_mail", subject="인사", body=body)
    assert "Ctrl+V" in reply and copied == [body] and len(opened[0]) < cal.URL_LIMIT and "body=" not in opened[0]


def test_mail_with_unknown_server_says_what_is_missing(monkeypatch):
    monkeypatch.setenv("LUON_MAIL_ADDRESS", "me@school.example")
    monkeypatch.setenv("LUON_MAIL_PASSWORD", "app-password")
    monkeypatch.delenv("LUON_MAIL_HOST", raising=False)
    assert cal.mail_account() is None and "LUON_MAIL_HOST" in cal.mail_trouble() and "school.example" not in cal.mail_trouble()
    monkeypatch.delenv("LUON_MAIL_PASSWORD")
    assert cal.mail_trouble() == cal.MAIL_HELP


# ---- 타이머 --------------------------------------------------------------------


def test_timer_rings_by_the_wall_clock_even_after_the_pc_slept():
    now = [1000.0]
    timers = Timers(clock=lambda: now[0])
    timers.TICK = .02
    first = timers.add(3600, "빨래")
    timers.add(7200, "약")
    assert [(label, round(left)) for _, label, left in timers.list()] == [("빨래", 3600), ("약", 7200)]
    now[0] += 5400                                      # 잠들었다 깨어나 시계만 한 시간 반 지나 있다
    assert timers.announcements.get(timeout=2) == "빨래 시간이 됐습니다."
    assert [label for _, label, _ in timers.list()] == ["약"] and timers.cancel(first) is False
    assert timers.cancel(2) is True and timers.list() == []
    now[0] += 7200
    assert timers.announcements.empty()


def test_real_short_timer_still_fires():
    timers = Timers()
    timers.add(.05, "차")
    assert timers.announcements.get(timeout=2) == "차 시간이 됐습니다."
    timers.add(.05, "또")                               # 지켜보던 일이 쉬었다가 다시 시작된다
    assert timers.announcements.get(timeout=2) == "또 시간이 됐습니다."


# ---- 컴퓨터 끄기와 집 안 문 -------------------------------------------------------


def test_power_off_codes_become_plain_sentences(ctx, monkeypatch):
    code = [1116]
    monkeypatch.setattr(pc, "_need_windows", lambda: None)
    monkeypatch.setattr(pc.subprocess, "run", lambda *a, **k: NS(returncode=code[0]))
    assert run(ctx, "cancel_power_off") == "예약된 끄기가 없습니다."
    code[0] = 0
    assert run(ctx, "cancel_power_off") == "취소했습니다."
    ctx.confirm = lambda question: True
    code[0] = 1190
    assert "이미" in pc.power_off(ctx, "shutdown")
    code[0] = 0
    assert "30초" in pc.power_off(ctx, "shutdown")


def test_opening_a_garage_door_asks_first(tmp_path, monkeypatch):
    test_home = pytest.importorskip("test_home")
    monkeypatch.setenv("SMARTTHINGS_TOKEN", "test-token")
    ctx = Context(Config(data_dir=str(tmp_path)), Memory(tmp_path))
    fake = test_home.FakeTransport([test_home.device("d1", "차고", "doorControl"), test_home.device("d2", "블라인드", "windowShade")])
    ctx.smartthings_transport = fake
    asked = []
    ctx.confirm = lambda question: asked.append(question) or False
    assert run(ctx, "control_device", device="차고", action="open") == "열지 않았습니다." and fake.commands == []
    run(ctx, "control_device", device="차고", action="close")
    run(ctx, "control_device", device="블라인드", action="open")
    assert len(asked) == 1 and "차고" in asked[0] and [d for d, _ in fake.commands] == ["d1", "d2"]
    ctx.confirm = lambda question: True
    run(ctx, "control_device", device="차고", action="open")
    assert fake.commands[-1][0] == "d1" and "open" in json.dumps(fake.commands[-1][1])


# ---- 두뇌와 대화 ----------------------------------------------------------------


def test_only_a_clear_yes_counts_as_yes():
    from main import is_yes

    for yes in ("네", "네, 해 주세요.", "응 그래", "예", "좋아요", "그래 진행해", "해줘", "부탁해요", "OK", "그럼요"):
        assert is_yes(yes), yes
    for no in ("잘 모르겠네", "필요 없겠네요", "지금은 안 되겠네", "그래도 안 하는 게 좋겠어", "나중에 해줘", "예전 그대로 둬",
               "응답 없음", "아니 하지 마", "음... 글쎄", "네가 알아서 하지 말고", "어떻게 해?", "", "오늘 날씨 좋네요", "잠깐만", "네?", "어?", "어 글쎄"):
        assert not is_yes(no), no


def test_stop_talking_phrase_no_longer_quits_the_program():
    import main

    assert main.squash("이제 그만") not in main.EXIT_WORDS and main.squash("종료해 줘") in main.EXIT_WORDS


def test_offline_reader_leaves_requests_and_questions_to_the_ai():
    from local_tools import text_tool

    for text in ("할 일 알려줘", "목표 보여줘", "메모 지워줘", "기억 지워줘", "방금 말한 거 메모해줘", "7시 30분 알림 맞춰줘",
                 "할 일 뭐 남았지", "할 일 목록 보여줘", "메모 목록 보여줘", "목표 삭제해줘", "아까 말한 거 기억해줘",
                 "내일 아침 7시 30분 알림", "오후 3시 10분 타이머"):
        assert text_tool(text) is None, text
    assert text_tool("할 일 영어 단어 20개 외우기") == ("todo", {"text": "영어 단어 20개 외우기"})
    assert text_tool("메모 실험 준비물 챙기기") == ("add_note", {"text": "실험 준비물 챙기기"})
    assert text_tool("메모 내일 동생한테 사진 보여줘") == ("add_note", {"text": "내일 동생한테 사진 보여줘"})
    assert text_tool("우유 사기 메모해줘") == ("add_note", {"text": "우유 사기"})
    assert text_tool("25분 타이머") == ("set_timer", {"seconds": 1500, "label": "타이머"})
    assert text_tool("라면 3분 타이머 맞춰줘") == ("set_timer", {"seconds": 180, "label": "라면"})
    assert text_tool("메모 검색 실험") == ("read_notes", {"term": "실험"})


def test_reply_cut_off_while_calling_a_tool_leaves_a_usable_history(ctx):
    from assistant.brain import ClaudeBrain

    block = lambda **fields: NS(**fields)  # noqa: E731
    cut = NS(stop_reason="max_tokens", content=[block(type="text", text="네, 만들어 보겠습니다."),
                                                 block(type="tool_use", id="t1", name="make_webpage", input={})])
    fine = NS(stop_reason="end_turn", content=[block(type="text", text="안녕하세요.")])
    answers = [cut, fine]
    sent = []

    def create(**request):
        sent.append(json.loads(json.dumps(request["messages"], default=lambda o: vars(o))))
        return answers.pop(0)

    brain = ClaudeBrain(NS(messages=NS(create=create)), ctx.config, ctx.memory, ctx, lambda question: False, model="m")
    first = brain.ask("웹페이지 만들어 줘")
    assert "끊겼습니다" in first and "만들어 보겠습니다" in first
    assert brain.ask("안녕") == "안녕하세요."
    text = json.dumps(sent[-1], ensure_ascii=False)
    assert "tool_use" not in text and "끊겼습니다" in text            # 짝 없는 도구 호출이 기록에 남지 않는다


def test_skill_results_that_are_not_text_become_text(ctx):
    from assistant.skills import skill

    @skill("__test_number", "검사용")
    def number(ctx):
        return {"환율": 1432.5, "때": Path("a")}

    @skill("__test_picture", "검사용")
    def picture(ctx):
        return [{"type": "text", "text": "그림"}]

    try:
        result, error = run_skill("__test_number", {}, ctx)
        assert not error and isinstance(result, str) and json.loads(result)["환율"] == 1432.5
        assert run_skill("__test_picture", {}, ctx)[0] == [{"type": "text", "text": "그림"}]
    finally:
        REGISTRY.pop("__test_number"), REGISTRY.pop("__test_picture")


def test_voice_that_cannot_start_playing_falls_back_to_the_built_in_voice(monkeypatch):
    from assistant import voice as voice_module

    spoken, events = [], []
    speaker = voice_module.Voice.__new__(voice_module.Voice)
    speaker.playing, speaker._stop = voice_module.threading.Event(), voice_module.threading.Event()

    def broken_player(path, stop=None, started=None):
        raise OSError("MCI 오류")

    def fine_player(path, stop=None, started=None):
        started()
        events.append(speaker.playing.is_set())

    monkeypatch.setattr(voice_module, "_speak_offline", lambda text, stop: spoken.append(text))
    monkeypatch.setattr(voice_module.Voice, "_say_edge", lambda self, text: voice_module._play_mp3("x.mp3", self._stop, self.playing.set))
    monkeypatch.setattr(voice_module, "_play_mp3", broken_player)
    speaker._say_fallback("안녕하세요")
    assert spoken == ["안녕하세요"]                                   # 소리가 나기 전에 실패하면 내장 음성이 대신한다
    speaker.playing.clear()
    monkeypatch.setattr(voice_module, "_play_mp3", fine_player)
    speaker._say_fallback("또 안녕하세요")
    assert spoken == ["안녕하세요"] and events == [True]


def test_memory_file_survives_odd_saves(tmp_path):
    path = tmp_path / "memory.json"
    path.write_text('[{"fact": "커피를 좋아한다", "date": "2027-01-01"}]', encoding="utf-8-sig")      # 메모장이 붙이는 표식
    assert [f["fact"] for f in Memory(tmp_path).facts] == ["커피를 좋아한다"] and not list(tmp_path.glob("memory.broken*"))
    path.write_text('["글만 적은 줄"]', encoding="utf-8")
    memory = Memory(tmp_path)
    assert "글만 적은 줄" in memory.as_text()
    path.write_bytes("[{\"fact\": \"한글\"}]".encode("cp949"))
    assert Memory(tmp_path).facts == [] and (tmp_path / "memory.broken.json").exists()
    path.write_text("{깨짐", encoding="utf-8")
    assert Memory(tmp_path).facts == [] and len(list(tmp_path.glob("memory.broken*"))) == 2      # 전에 보관한 것을 덮어쓰지 않는다
    memory = Memory(tmp_path)
    assert memory.remember("새 기억") and json.loads(path.read_text(encoding="utf-8"))[0]["fact"] == "새 기억"
    assert not (tmp_path / "memory.json.new").exists()


def test_settings_file_mistakes_get_a_plain_message(tmp_path):
    from assistant.config import load_config

    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    local = tmp_path / "config.local.json"
    local.write_text('{"wake_words": "루온", "follow_up_seconds": "10"}', encoding="utf-8")
    config = load_config(tmp_path / "config.json")
    assert config.wake_words == ["루온"] and config.follow_up_seconds == 10
    local.write_text('{"name": "루온",}', encoding="utf-8")
    with pytest.raises(ValueError, match="config.local.json"):
        load_config(tmp_path / "config.json")
    local.write_text('{"follow_up_seconds": "열"}', encoding="utf-8")
    with pytest.raises(ValueError, match="숫자"):
        load_config(tmp_path / "config.json")


def test_slow_answer_is_not_reported_as_no_internet():
    import anthropic

    import main

    if not hasattr(anthropic, "APITimeoutError"):
        pytest.skip("검사용 가짜 anthropic에는 시간 초과 오류가 없다")
    slow = anthropic.APITimeoutError.__new__(anthropic.APITimeoutError)          # 만들 때 필요한 요청 객체 없이 종류만 본다
    offline = anthropic.APIConnectionError.__new__(anthropic.APIConnectionError)
    assert "오래 걸려" in main.describe_error(slow) and "인터넷" in main.describe_error(offline)


# ---- 화면 ---------------------------------------------------------------------


def test_headline_does_not_break_at_a_list_number():
    from ui.stage import split_answer

    head, rest = split_answer("오늘 할 일은 1. 우유 사기 2. 빨래 돌리기 3. 숙제 4. 운동 네 가지예요. 하나씩 해 봐요.")
    assert head.endswith("네 가지예요.") and rest == "하나씩 해 봐요."
    assert split_answer("내일은 비가 올 것 같아요. 우산을 챙기세요. 기온은 어제보다 2.5도 낮고 바람도 조금 세게 불 거예요.")[0] == "내일은 비가 올 것 같아요."


def test_desk_leaves_spoken_calendar_requests_to_the_ai(tmp_path):
    from ui.desk import Desk

    desk = Desk(tmp_path)
    config = Config(data_dir=str(tmp_path))
    assert desk.command("일정 등록 3시에 치과", lambda q: False, config, False) is None
    assert desk.command("일정 등록 15일 오후 2시 병원", lambda q: False, config, False) is None


class _Voice:
    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


def _session(tmp_path):
    from ui.session import Session

    session = Session(Config(data_dir=str(tmp_path)), mic=False, sound=True, local=True)
    return session


def test_clicking_the_answer_stops_the_question_being_read(tmp_path, monkeypatch):
    import ui.session as session_module

    session = _session(tmp_path)
    session.voice = _Voice()
    checks = []

    def fake_speak(voice, text, ears, should_stop=None, **more):
        checks.append(should_stop())
        session.decide(True)              # 읽는 도중에 '실행'을 눌렀다
        checks.append(should_stop())

    monkeypatch.setattr(session_module, "speak", fake_speak)
    assert session._confirm("컴퓨터를 끌까요?") is True and checks == [False, True]
    session.state = "confirm"
    assert session.hush() is True         # Esc로도 읽기를 멈출 수 있다


def test_failed_session_refuses_input_instead_of_swallowing_it(tmp_path):
    session = _session(tmp_path)
    session.brain = object()
    session.state = "failed"
    assert session.submit("안녕") is False and session.requests.empty()
    session.state = "keyboard"
    assert session.submit("안녕") is True


def test_particles_follow_the_last_sound():
    from local_brain import josa

    assert [josa(w, "을", "를") for w in ("숙제", "운동", "빨래 돌리기", "report")] == ["를", "을", "를", "을"]
    assert [josa(w, "으로", "로") for w in ("아침 준비", "공부 장소", "서울", "집")] == ["로", "로", "로", "으로"]
    assert josa("루온", "이에요", "예요") == "이에요" and josa("루나", "이에요", "예요") == "예요"


def test_voice_tells_the_screen_when_it_falls_back(monkeypatch):
    from assistant import voice as voice_module

    monkeypatch.setattr(voice_module, "IS_WINDOWS", True)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    notices = []
    speaker = voice_module.Voice(engine="gemini")
    speaker.on_notice = notices.append
    quota = type("Quota", (Exception,), {"code": 429})

    def no_gemini(self, text):
        raise quota("한도")

    monkeypatch.setattr(voice_module.Voice, "_say_gemini", no_gemini)
    monkeypatch.setattr(voice_module.Voice, "_say_edge", lambda self, text: None)
    speaker.say("안녕하세요")
    speaker.say("또 안녕하세요")                       # 쉬는 동안에는 Gemini를 다시 부르지 않고, 알림도 되풀이하지 않는다
    assert notices == ["Gemini 음성 사용 한도 · 기본 음성으로 전환합니다."]
