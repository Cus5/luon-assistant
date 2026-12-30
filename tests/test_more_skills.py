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
