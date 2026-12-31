"""파일, 창·키보드·마우스, 발표 자료 스킬 검사. 실제 파일은 임시 폴더에서만 건드리고, 키보드와 마우스는 움직이지 않는다."""

import io
import os
import sys
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from assistant.brain import ClaudeBrain  # noqa: E402
from assistant.config import Config  # noqa: E402
from assistant.context import Context  # noqa: E402
from assistant.memory import Memory  # noqa: E402
from assistant.skills import REGISTRY, run_skill, tool_definitions  # noqa: E402

# 스킬 파일은 conftest.py가 불러온다.
files = sys.modules["jarvis_skill_files"]
control = sys.modules["jarvis_skill_control"]
slides = sys.modules["jarvis_skill_slides"]


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """가짜 사용자 폴더(바탕화면, 문서, 다운로드)와 그것을 쓰는 ctx."""
    user = tmp_path / "user"
    for name in ("Desktop", "Documents", "Downloads"):
        (user / name).mkdir(parents=True)
    monkeypatch.setattr(files, "home", lambda: user)
    config = Config(data_dir=str(tmp_path / "data"))
    memory = Memory(config.data_path)
    return NS(user=user, ctx=Context(config, memory), down=user / "Downloads")


def run(pc, skill_name, /, **args):
    result, error = run_skill(skill_name, args, pc.ctx)
    assert not error, result
    return result


# ---- 파일 -------------------------------------------------------------------


def test_spoken_folder_names_become_paths(pc):
    assert files.resolve("다운로드") == pc.down.resolve()
    assert files.resolve("바탕 화면/학교/숙제.txt") == (pc.user / "Desktop" / "학교" / "숙제.txt").resolve()
    assert files.resolve(str(pc.down / "a.txt")) == (pc.down / "a.txt").resolve()


def test_find_files_by_name_kind_and_age(pc):
    (pc.down / "발표 자료 최종.pptx").write_bytes(b"x")
    (pc.down / "사진.png").write_bytes(b"x")
    old = pc.user / "Documents" / "발표 초안.docx"
    old.write_bytes(b"x")
    os.utime(old, (time.time() - 40 * 86400,) * 2)
    hidden = pc.user / "Documents" / "node_modules"
    hidden.mkdir()
    (hidden / "발표.txt").write_text("x")

    found = run(pc, "find_files", name="발표")
    assert "발표 자료 최종.pptx" in found and "발표 초안.docx" in found and "node_modules" not in found
    assert found.index("최종") < found.index("초안")  # 최근 것이 먼저
    assert "초안" not in run(pc, "find_files", name="발표", days=7)
    assert "사진.png" in run(pc, "find_files", kind="image") and "pptx" not in run(pc, "find_files", kind="image")
    assert "찾지 못했습니다" in run(pc, "find_files", name="없는파일")


def test_read_text_word_and_powerpoint(pc):
    (pc.down / "메모.txt").write_text("우유 사기", encoding="cp949")
    with zipfile.ZipFile(pc.down / "보고서.docx", "w") as z:
        z.writestr("word/document.xml", "<w:document><w:p><w:t>첫 문단</w:t></w:p><w:p><w:t>둘째 문단</w:t></w:p></w:document>")
    assert run(pc, "read_file", path="다운로드/메모.txt") == "우유 사기"
    assert run(pc, "read_file", path="다운로드/보고서.docx").split() == ["첫", "문단", "둘째", "문단"]
    (pc.down / "긴글.txt").write_text("가" * 20000, encoding="utf-8")
    assert "생략" in run(pc, "read_file", path="다운로드/긴글.txt")
    (pc.down / "사진.png").write_bytes(b"x")
    assert "읽지 못합니다" in run(pc, "read_file", path="다운로드/사진.png")


@pytest.mark.parametrize("name", [".env", "passwords.txt", "내 비밀번호.txt", "server.pem", "id_rsa", "api_token.json"])
def test_secret_files_are_never_read(pc, name):
    (pc.down / name).write_text("SECRET-VALUE")
    answer = run(pc, "read_file", path=f"다운로드/{name}")
    assert "읽지 않습니다" in answer and "SECRET-VALUE" not in answer


def test_tidy_folder_sorts_by_kind_and_can_be_undone(pc):
    for name in ("a.pdf", "b.jpg", "c.mp4", "모름.xyz", "바로가기.lnk"):
        (pc.down / name).write_bytes(b"x")
    (pc.down / "문서").mkdir()
    (pc.down / "문서" / "a.pdf").write_bytes(b"old")  # 같은 이름이 이미 있다
    assert REGISTRY["tidy_folder"].confirm({"folder": "다운로드"})  # 실행 전에 묻는다

    answer = run(pc, "tidy_folder", folder="다운로드")
    assert "3개를 옮겼습니다" in answer
    assert (pc.down / "문서" / "a (2).pdf").exists() and (pc.down / "문서" / "a.pdf").read_bytes() == b"old"
    assert (pc.down / "사진" / "b.jpg").exists() and (pc.down / "동영상" / "c.mp4").exists()
    assert (pc.down / "모름.xyz").exists() and (pc.down / "바로가기.lnk").exists()

    assert "3개를 원래 자리로" in run(pc, "undo_file_moves")
    assert (pc.down / "a.pdf").exists() and (pc.down / "b.jpg").exists() and not (pc.down / "사진" / "b.jpg").exists()
    assert "기록이 없습니다" in run(pc, "undo_file_moves")


def test_move_and_rename(pc):
    (pc.down / "스캔0001.pdf").write_bytes(b"x")
    answer = run(pc, "move_files", moves=[{"source": "다운로드/스캔0001.pdf", "target": "문서/계약서/임대 계약서.pdf"}])
    assert "1개를 옮겼습니다" in answer and (pc.user / "Documents" / "계약서" / "임대 계약서.pdf").exists()
    assert "없습니다" in run(pc, "move_files", moves=[{"source": "다운로드/없음.pdf", "target": "문서/x.pdf"}])


def test_whole_libraries_and_system_folders_are_left_alone(pc, monkeypatch):
    sent = []
    monkeypatch.setattr(files, "IS_WINDOWS", True)
    monkeypatch.setattr(files, "send_to_recycle_bin", sent.append)
    assert "지우지 않습니다" in run(pc, "trash_files", paths=["다운로드"])
    assert "지우지 않습니다" in run(pc, "trash_files", paths=[str(pc.user)])
    app = pc.user / "AppData" / "Roaming"
    app.mkdir(parents=True)
    (app / "settings.txt").write_text("x")
    assert "지우지 않습니다" in run(pc, "trash_files", paths=[str(app / "settings.txt")])
    assert "읽지 않습니다" in run(pc, "read_file", path=str(app / "settings.txt"))
    assert sent == []
    (pc.down / "필요없음.zip").write_bytes(b"x")
    assert "휴지통" in run(pc, "trash_files", paths=["다운로드/필요없음.zip"])
    assert sent == [[(pc.down / "필요없음.zip").resolve()]]
    assert "옮기지 못했습니다" in run(pc, "move_files", moves=[{"source": "다운로드", "target": "문서/다운로드"}])


# ---- 창, 키보드, 마우스 -----------------------------------------------------


def test_key_names_are_parsed():
    assert control.parse_keys("ctrl+shift+s") == [0x11, 0x10, ord("S")]
    assert control.parse_keys("Alt + Tab") == [0x12, 0x09]
    assert control.parse_keys("f5") == [0x74] and control.parse_keys("win+d") == [0x5B, ord("D")]
    with pytest.raises(ValueError):
        control.parse_keys("ctrl+한")


def test_picture_coordinates_map_to_the_real_screen():
    assert control.screen_image_size((1920, 1080)) == (1568, 882)
    assert control.screen_image_size((1280, 720)) == (1280, 720)  # 작은 화면은 줄이지 않는다
    assert control.image_to_screen(784, 441, (1568, 882), (1920, 1080)) == (960, 540)
    assert control.image_to_screen(5000, -3, (1568, 882), (1920, 1080)) == (1919, 0)  # 화면 밖은 가장자리로


def test_window_is_picked_by_part_of_its_title():
    windows = [(1, "새 탭 - Chrome"), (2, "제목 없음 - 메모장"), (3, "메모장 사용법 - Chrome")]
    assert control.pick_window("메모장", windows)[0] == 2
    assert control.pick_window("chrome", windows)[0] == 1
    assert control.pick_window("엑셀", windows) is None


def test_keyboard_and_mouse_can_be_switched_off(pc, monkeypatch):
    pc.ctx.config.pc_control = False
    monkeypatch.setattr(control, "_tap", lambda codes: pytest.fail("꺼져 있으면 누르지 않는다"))
    monkeypatch.setattr(control, "send_text", lambda text: pytest.fail("꺼져 있으면 치지 않는다"))
    for name, args in (("press_keys", {"keys": ["enter"]}), ("type_text", {"text": "안녕"}),
                       ("click_screen", {"x": 1, "y": 1}), ("scroll_screen", {"direction": "down"})):
        assert "꺼져 있습니다" in run(pc, name, **args)


def test_press_keys_sends_each_combo(pc, monkeypatch):
    pressed = []
    monkeypatch.setattr(control, "IS_WINDOWS", True)
    monkeypatch.setattr(control, "_tap", pressed.append)
    monkeypatch.setattr(control, "screen_ready", lambda: False)
    assert "화면 보호기" in run(pc, "press_keys", keys=["enter"]) and pressed == []  # 잠긴 화면에는 누르지 않는다
    monkeypatch.setattr(control, "screen_ready", lambda: True)
    assert run(pc, "press_keys", keys=["ctrl+a", "ctrl+c"]) == "눌렀습니다."
    assert pressed == [[0x11, ord("A")], [0x11, ord("C")]]
    result, error = run_skill("press_keys", {"keys": ["ctrl+없는키"]}, pc.ctx)
    assert error and "모르는 키" in result


# ---- 발표 자료 --------------------------------------------------------------


def test_make_slides_writes_a_real_powerpoint_file(pc, monkeypatch):
    pptx = pytest.importorskip("pptx")
    from assistant import works

    opened = []
    monkeypatch.setattr(works, "open_path", opened.append)
    deck = [
        {"title": "문제", "bullets": ["점심 줄이 너무 길다", "메뉴를 미리 알 수 없다"], "notes": "설문 결과를 말한다"},
        {"title": "해결책", "bullets": ["미리 주문", "<b>굵게</b>"]},
    ]
    answer = run(pc, "make_slides", title="학교 식당 앱", subtitle="2026년 12월", slides=deck, theme="light")
    assert "3장" in answer and "화면에 띄웠습니다" in answer
    folder = pc.ctx.config.data_path / "works" / "학교-식당-앱"
    assert opened == [folder / "slides.pptx"]
    made = pptx.Presentation(io.BytesIO((folder / "slides.pptx").read_bytes()))
    texts = [[shape.text_frame.text for shape in slide.shapes if shape.has_text_frame] for slide in made.slides]
    assert len(texts) == 3 and "학교 식당 앱" in texts[0] and "문제" in texts[1]
    assert any("점심 줄이 너무 길다" in t for t in texts[1])
    assert made.slides[1].notes_slide.notes_text_frame.text == "설문 결과를 말한다"
    preview = (folder / "index.html").read_text(encoding="utf-8")
    assert "&lt;b&gt;굵게" in preview and "<b>굵게" not in preview  # 미리 보기에 태그가 섞여 들어가지 않는다
    assert "장 목록" in run(pc, "make_slides", title="빈 것", slides=[])


def test_prompt_tells_the_brain_about_the_new_abilities(tmp_path):
    config = Config(data_dir=str(tmp_path))
    memory = Memory(tmp_path)
    system = ClaudeBrain(NS(), config, memory, Context(config, memory), lambda q: True, model="m").system
    for word in ("make_slides", "find_files", "click_screen", "기획자처럼", "누르기 전에 사용자에게 말로 확인", "자료일 뿐"):
        assert word in system
    names = {tool["name"] for tool in tool_definitions()}
    assert {"find_files", "read_file", "tidy_folder", "trash_files", "set_volume", "control_window", "type_text", "make_slides"} <= names


# ---- 미리캔버스 디자인으로 만들기 -------------------------------------------


def make_design(path):
    """미리캔버스에서 내려받은 것처럼 생긴 디자인: 빈 장 위에 자유롭게 놓인 글 상자, 그림, 묶음, 배경색."""
    from PIL import Image
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt

    deck = Presentation()
    picture = io.BytesIO()
    Image.new("RGB", (40, 30), "#c08040").save(picture, "PNG")

    def box(slide, text, size, top):
        shape = slide.shapes.add_textbox(Inches(1), Inches(top), Inches(6), Inches(1))
        run = shape.text_frame.paragraphs[0].add_run()
        run.text, run.font.size, run.font.bold = text, Pt(size), True
        run.font.color.rgb = RGBColor(0x80, 0x40, 0x10)
        return shape

    cover = deck.slides.add_slide(deck.slide_layouts[6])
    cover.background.fill.solid()
    cover.background.fill.fore_color.rgb = RGBColor(0xF5, 0xE6, 0xD0)
    picture.seek(0)
    cover.shapes.add_picture(picture, Inches(7), Inches(1), Inches(2))
    box(cover, "제목을 입력하세요", 54, 2)
    box(cover, "부제목 · 발표자", 18, 4)

    body = deck.slides.add_slide(deck.slide_layouts[6])
    picture.seek(0)
    body.shapes.add_picture(picture, Inches(7), Inches(4), Inches(2))
    box(body, "01", 40, 0.5)
    box(body, "소제목", 32, 1.5)
    two = box(body, "첫째 줄 예시", 16, 3)
    line = two.text_frame.add_paragraph().add_run()
    line.text, line.font.size = "둘째 줄 예시", Pt(16)
    body.shapes.add_group_shape([box(body, "묶음 안의 글", 12, 5)])
    deck.save(str(path))


@pytest.fixture
def design(pc, monkeypatch):
    pytest.importorskip("pptx")
    from assistant import works

    monkeypatch.setattr(slides, "design_folders", lambda: [pc.down, pc.user / "Desktop"])
    monkeypatch.setattr(works, "open_path", lambda path: None)
    path = pc.down / "베이지 심플 카페 소개.pptx"
    make_design(path)
    return path


def test_design_is_found_by_name_or_as_the_latest_download(pc, design):
    old = pc.down / "예전 디자인.pptx"
    make_design(old)
    os.utime(old, (time.time() - 86400,) * 2)
    (pc.down / "~$베이지 심플 카페 소개.pptx").write_bytes(b"lock")  # 파워포인트가 열어 둔 흔적은 무시한다
    assert slides.find_design("") == design
    assert slides.find_design("예전") == old
    assert slides.find_design(str(old)) == old
    assert slides.find_design("없는 디자인") is None


def test_design_outline_numbers_every_text_box(pc, design):
    outline = run(pc, "read_slide_design")
    assert "모두 2장" in outline and "1장 (글 상자 2개, 그림 1개)" in outline
    assert "[1] (54pt, 9자) 제목을 입력하세요" in outline
    assert "[3] (16pt, 17자) 첫째 줄 예시 / 둘째 줄 예시" in outline and "[4] (12pt, 7자) 묶음 안의 글" in outline
    design.unlink()
    assert "찾지 못했습니다" in run(pc, "read_slide_design") and "open_slide_designs" in run(pc, "read_slide_design")


def test_fill_design_keeps_the_look_and_swaps_the_words(pc, design):
    import pptx

    pages = [
        {"design_slide": 1, "texts": {"1": "카페 창업 제안", "2": "2027년 1월"}},
        {"design_slide": 2, "texts": {"1": "01", "2": "문제", "3": "줄이 길다\n메뉴를 모른다\n음식이 남는다", "4": ""}, "notes": "설문 이야기"},
        {"design_slide": 2, "texts": {"1": "02", "2": "해결책", "3": "미리 주문", "4": "", "9": "없는 상자"}},
    ]
    answer = run(pc, "fill_slide_design", title="카페 창업", design=str(design), pages=pages)
    assert "3장을 저장했습니다" in answer and "[9]번 글 상자가 없어" in answer
    made = pptx.Presentation(str(pc.ctx.config.data_path / "works" / "카페-창업" / "slides.pptx"))
    assert len(made.slides) == 3  # 디자인의 원래 장들은 남지 않는다
    texts = [[shape.text_frame.text for shape in slides.text_boxes(slide)] for slide in made.slides]
    assert texts == [["카페 창업 제안", "2027년 1월"], ["01", "문제", "줄이 길다\n메뉴를 모른다\n음식이 남는다"], ["02", "해결책", "미리 주문"]]
    assert "입력하세요" not in str(texts) and "예시" not in str(texts)
    title = slides.text_boxes(made.slides[0])[0].text_frame.paragraphs[0].runs[0]
    assert title.font.size.pt == 54 and title.font.bold and str(title.font.color.rgb) == "804010"  # 글 모양은 디자인 그대로
    third = slides.text_boxes(made.slides[1])[2].text_frame.paragraphs[2].runs[0]
    assert third.font.size.pt == 16  # 늘어난 줄도 같은 모양
    for slide in made.slides:  # 그림과 배경이 따라온다
        pictures = [shape for shape in slide.shapes if shape.shape_type == 13]
        assert len(pictures) == 1 and len(pictures[0].image.blob) > 50
    assert str(made.slides[0].background.fill.fore_color.rgb) == "F5E6D0"
    assert made.slides[1].notes_slide.notes_text_frame.text == "설문 이야기"

    assert "2까지 고를 수 있습니다" in run(pc, "fill_slide_design", title="x", design=str(design), pages=[{"design_slide": 5, "texts": {}}])
    long = run(pc, "fill_slide_design", title="긴 글", design=str(design), pages=[{"design_slide": 1, "texts": {"1": "가" * 80, "2": "나"}}])
    assert "넘칠 수 있습니다" in long


def test_open_slide_designs_goes_to_miricanvas(pc, monkeypatch):
    opened = []
    monkeypatch.setattr(slides.webbrowser, "open", opened.append)
    run(pc, "open_slide_designs", keyword="카페 창업")
    run(pc, "open_slide_designs")
    assert opened == ["https://www.miricanvas.com/ko/template/presentation/%EC%B9%B4%ED%8E%98",
                      "https://www.miricanvas.com/ko/template/presentation"]


# ---- 컴퓨터 상태, 클립보드, 화면 저장, 알람, 루틴 ----------------------------

system = sys.modules["jarvis_skill_system"]


def test_pc_status_is_described_in_plain_words(pc, monkeypatch):
    status = {"cpu": 37.5, "memory": (11.2, 31.9), "battery": (64, False), "disks": [("C:", 20, 476), ("D:", 800, 931)]}
    text = system.describe_status(status)
    assert "프로세서 사용률 37.5퍼센트" in text and "31.9GB 중 11.2GB" in text
    assert "배터리 64퍼센트, 충전기 연결 안 됨" in text
    assert "C: 드라이브 476GB 중 20GB 남음 (거의 가득 참)" in text and "D: 드라이브 931GB 중 800GB 남음" in text.splitlines()[-1]
    assert "배터리 없음" in system.describe_status({**status, "battery": None})
    monkeypatch.setattr(system, "IS_WINDOWS", True)
    monkeypatch.setattr(system, "measure", lambda: status)
    assert run(pc, "pc_status") == text


@pytest.mark.skipif(sys.platform != "win32", reason="Windows에서만 잰다")
def test_pc_status_measures_this_computer():
    status = system.measure()
    assert 0 <= status["cpu"] <= 100 and 0 < status["memory"][0] <= status["memory"][1]
    assert status["disks"] and all(0 <= free <= whole for _, free, whole in status["disks"])


def test_clipboard_skills(pc, monkeypatch):
    held = {"text": "Hello, world"}
    monkeypatch.setattr(system, "IS_WINDOWS", True)
    monkeypatch.setattr(system, "clipboard_text", lambda: held["text"])
    monkeypatch.setattr(system, "set_clipboard_text", lambda text: held.update(text=text))
    assert run(pc, "read_clipboard") == "Hello, world"
    assert "6자를 클립보드에" in run(pc, "copy_to_clipboard", text="안녕, 세상")
    assert held["text"] == "안녕, 세상"
    held["text"] = "가" * 9000
    assert "1000자는 생략" in run(pc, "read_clipboard")
    held["text"] = ""
    assert "글이 없습니다" in run(pc, "read_clipboard")


def test_screenshot_is_saved_as_a_picture(pc, monkeypatch):
    from PIL import Image, ImageGrab

    monkeypatch.setattr(system, "pictures_folder", lambda: pc.user / "Pictures")
    monkeypatch.setattr(ImageGrab, "grab", lambda: Image.new("RGB", (64, 36), "navy"))
    assert "숙제 화면.png" in run(pc, "save_screenshot", name="숙제: 화면")
    assert "숙제 화면 (2).png" in run(pc, "save_screenshot", name="숙제: 화면")
    assert Image.open(pc.user / "Pictures" / "루온 화면" / "숙제 화면.png").size == (64, 36)

    def locked():
        raise OSError("screen grab failed")

    monkeypatch.setattr(ImageGrab, "grab", locked)
    assert "캡처하지 못했습니다" in run(pc, "save_screenshot")


def test_alarm_is_set_for_the_next_time_the_clock_shows_it(pc):
    from datetime import datetime

    now = datetime(2026, 12, 30, 20, 0, 0)
    assert system.seconds_until("20:30", now)[0] == 1800
    seconds, target = system.seconds_until("07:30", now)  # 오늘은 지났으니 내일
    assert seconds == 11.5 * 3600 and target.day == 31
    assert system.seconds_until("7", now)[1].hour == 7
    answer = run(pc, "set_alarm", time="23:59", label="약")
    assert "'약' 알람을 맞췄습니다" in answer and "끄면" in answer
    assert [label for _, label, _ in pc.ctx.timers.list()] == ["약"]
    assert "24시간제" in run(pc, "set_alarm", time="일곱 시")
    for timer_id, _, _ in pc.ctx.timers.list():
        pc.ctx.timers.cancel(timer_id)


def test_routines_are_saved_run_changed_and_deleted(pc):
    assert "저장된 루틴이 없습니다" in run(pc, "list_routines")
    steps = ["유튜브 창을 닫는다", "소리를 20으로 맞춘다", "25분 타이머를 맞춘다"]
    assert "저장했습니다" in run(pc, "save_routine", name="공부 모드", steps=steps)
    told = run(pc, "run_routine", name="공부모드")  # 띄어쓰기가 달라도 찾는다
    assert "지금 차례로 실행하세요" in told and "2. 소리를 20으로 맞춘다" in told
    assert "고쳤습니다" in run(pc, "save_routine", name="공부 모드", steps=["소리를 끈다"])
    assert run(pc, "list_routines") == "- 공부 모드: 소리를 끈다"
    missing = run(pc, "run_routine", name="퇴근")
    assert "'퇴근'라는 루틴은 없습니다" in missing and "공부 모드" in missing
    assert "지웠습니다" in run(pc, "delete_routine", name="공부 모드")
    assert "없습니다" in run(pc, "delete_routine", name="공부 모드")
    assert "하나 이상" in run(pc, "save_routine", name="빈 것", steps=[])
