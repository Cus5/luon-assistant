"""화면을 그리는 데 드는 일을 줄인 부분: 가려진 창은 움직이는 그림을 그리지 않고, 그림 모양은 그대로다."""

import numpy as np

from ui import seen
from ui.orb import Orb


class Widget:
    def winfo_rootx(self):
        return 100

    def winfo_rooty(self):
        return 50


def test_window_counts_as_visible_when_any_checked_point_is_its_own():
    asked = []

    def owner_at(x, y):
        asked.append((x, y))
        return "mine" if (x, y) == (130, 90) else "browser"

    assert seen.visible(Widget(), [(10, 10), (30, 40)], own=lambda w: "mine", owner_at=owner_at) is True
    assert asked == [(110, 60), (130, 90)]                       # 창 안의 좌표를 화면 좌표로 바꿔 묻는다
    assert seen.visible(Widget(), [(10, 10), (50, 50)], own=lambda w: "mine", owner_at=lambda x, y: "browser") is False
    assert seen.visible(Widget(), [(10, 10)], own=lambda w: "mine", owner_at=lambda x, y: None) is False


def test_unknown_visibility_never_stops_the_picture():
    def broken(*_):
        raise OSError("no window system")

    assert seen.visible(Widget(), [(1, 1)], own=broken, owner_at=broken) is True
    assert seen.visible(Widget(), [(1, 1)], own=lambda w: "mine", owner_at=broken) is True


def test_orb_frame_keeps_its_size_and_changes_with_time_and_voice():
    for size in (50, 88, 280):
        orb = Orb(size)
        quiet, later, loud, thinking = orb.render(1.0), orb.render(1.6), orb.render(1.0, .8), orb.render(1.0, 0, 1.0)
        assert quiet.size == (size, size) and quiet.mode == "RGB"
        first = np.asarray(quiet, dtype="i")
        assert first.max() > 150 and first[0, 0].max() < 40          # 가운데는 밝고 모서리는 어둡다
        for other in (later, loud, thinking):
            assert np.abs(first - np.asarray(other, dtype="i")).mean() > .5
        assert np.array_equal(first, np.asarray(orb.render(1.0), dtype="i"))      # 같은 때는 같은 그림


def test_usage_page_lists_only_abilities_that_exist():
    import pathlib

    from assistant.skills import REGISTRY, load_skills
    from ui.stage import ABILITIES, guide_rows

    load_skills(pathlib.Path(__file__).resolve().parent.parent / "skills")
    needed = ["show_products", "get_calendar", "check_mail", "add_calendar_event", "tidy_folder", "find_files", "undo_file_moves",
              "design_3d", "write_report", "make_slides", "look_at_screen", "look_at_camera", "open_website", "set_volume",
              "set_brightness", "set_timer", "control_device", "open_connection_setup", "start_background_task"]
    assert [name for name in needed if name not in REGISTRY] == []          # 안내에 적은 일은 모두 실제 능력이 있다
    online, offline = guide_rows("루온", False, "단축키"), guide_rows("루온", True, "단축키")
    assert online[0][0] == "말로 시킬 수 있는 일" and offline[0][0].startswith("AI를 연결하면")
    assert "“루온”" in online[0][1] and "{name}" not in online[0][1] and online[-1] == ("단축키", "단축키")
    assert len(online) == 3 and "{" not in ABILITIES.replace("{name}", "")
