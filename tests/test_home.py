"""집 안 기기 조종(스마트싱스) 검사. 실제 계정·인터넷 없이 가짜 응답으로 돈다."""

import json
import sys
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from assistant import skills as registry  # noqa: E402
from assistant import smartthings  # noqa: E402
from assistant.config import Config  # noqa: E402
from assistant.context import Context  # noqa: E402
from assistant.memory import Memory  # noqa: E402


def device(device_id, label, *capabilities):
    return {
        "deviceId": device_id,
        "label": label,
        "components": [{"id": "main", "capabilities": [{"id": c} for c in capabilities]}],
    }


class FakeTransport:
    """스마트싱스 서버인 척한다. 보낸 명령과 실행한 장면을 기록해 둔다."""

    def __init__(self, devices=(), scenes=()):
        self.devices = list(devices)
        self.scenes = list(scenes)
        self.commands = []  # (기기 번호, 본문)
        self.executed = []  # 실행한 장면 번호

    def __call__(self, method, url, headers, body):
        assert headers["Authorization"].startswith("Bearer ")
        path = url.split("/v1", 1)[1]
        if method == "GET" and path == "/devices":
            return 200, json.dumps({"items": self.devices})
        if method == "GET" and path == "/scenes":
            items = [{"sceneId": s["id"], "sceneName": s["name"]} for s in self.scenes]
            return 200, json.dumps({"items": items})
        if method == "POST" and path.endswith("/commands"):
            device_id = urllib.parse.unquote(path[len("/devices/"):-len("/commands")])
            self.commands.append((device_id, body))
            return 200, ""
        if method == "POST" and path.startswith("/scenes/") and path.endswith("/execute"):
            self.executed.append(urllib.parse.unquote(path[len("/scenes/"):-len("/execute")]))
            return 200, ""
        return 404, "{}"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """토큰이 있고, 가짜 서버가 붙은 ctx를 돌려준다. transport는 테스트가 바꿔 끼운다."""
    monkeypatch.setenv("SMARTTHINGS_TOKEN", "test-token")
    ctx = Context(Config(data_dir=str(tmp_path)), Memory(tmp_path))

    def use(transport):
        ctx.smartthings_transport = transport
        return ctx

    return use


def run(ctx, skill_name, /, **args):
    result, is_error = registry.run_skill(skill_name, args, ctx)
    assert not is_error, result
    return result


def test_list_devices_shows_devices_and_scenes(home):
    ctx = home(FakeTransport(
        devices=[device("1", "거실 TV", "switch"), device("2", "안방 조명", "switch", "switchLevel")],
        scenes=[{"id": "s1", "name": "취침 모드"}],
    ))
    text = run(ctx, "list_devices")
    assert "거실 TV" in text and "안방 조명" in text and "취침 모드" in text


def test_turn_off_sends_switch_off_to_matched_device(home):
    fake = FakeTransport(devices=[device("tv", "거실 TV", "switch"), device("fan", "선풍기", "switch")])
    ctx = home(fake)
    reply = run(ctx, "control_device", device="거실 티비", action="off")
    assert "껐습니다" in reply
    assert len(fake.commands) == 1
    device_id, body = fake.commands[0]
    assert device_id == "tv"
    command = body["commands"][0]
    assert (command["capability"], command["command"]) == ("switch", "off")


def test_set_level_clamps_to_0_100(home):
    fake = FakeTransport(devices=[device("l", "조명", "switch", "switchLevel")])
    ctx = home(fake)
    run(ctx, "control_device", device="조명", action="set_level", amount=250)
    assert fake.commands[0][1]["commands"][0]["arguments"] == [100]


def test_set_temperature_is_not_clamped(home):
    fake = FakeTransport(devices=[device("ac", "에어컨", "switch", "thermostatCoolingSetpoint")])
    ctx = home(fake)
    reply = run(ctx, "control_device", device="에어컨", action="set_temperature", amount=24)
    assert fake.commands[0][1]["commands"][0]["arguments"] == [24]
    assert "24도" in reply


def test_set_level_without_amount_asks_for_a_number(home):
    fake = FakeTransport(devices=[device("l", "조명", "switch", "switchLevel")])
    ctx = home(fake)
    reply = run(ctx, "control_device", device="조명", action="set_level")
    assert "숫자" in reply and not fake.commands


def test_unsupported_action_is_reported(home):
    fake = FakeTransport(devices=[device("tv", "거실 TV", "switch")])
    ctx = home(fake)
    reply = run(ctx, "control_device", device="거실 TV", action="set_temperature", amount=24)
    assert "지원하지 않습니다" in reply and not fake.commands


def test_unknown_device_lists_what_is_available(home):
    fake = FakeTransport(devices=[device("tv", "거실 TV", "switch")])
    ctx = home(fake)
    reply = run(ctx, "control_device", device="냉장고", action="off")
    assert "찾지 못했습니다" in reply and "거실 TV" in reply and not fake.commands


def test_ambiguous_device_asks_to_be_specific(home):
    fake = FakeTransport(devices=[device("1", "거실 조명", "switch"), device("2", "안방 조명", "switch")])
    ctx = home(fake)
    reply = run(ctx, "control_device", device="조명", action="on")
    assert "여럿" in reply and not fake.commands


def test_unlock_door_needs_confirmation_and_unlocks(home):
    fake = FakeTransport(devices=[device("lock", "현관문", "lock")])
    ctx = home(fake)
    entry = registry.REGISTRY["unlock_door"]
    assert entry.confirm is not None
    assert "현관문" in entry.confirm({"device": "현관문"})
    reply = run(ctx, "unlock_door", device="현관문")
    assert "풀었습니다" in reply
    assert fake.commands[0][1]["commands"][0]["command"] == "unlock"


def test_unlock_door_refuses_non_lock(home):
    fake = FakeTransport(devices=[device("tv", "거실 TV", "switch")])
    ctx = home(fake)
    reply = run(ctx, "unlock_door", device="거실 TV")
    assert "잠금장치가 아닙니다" in reply and not fake.commands


def test_run_home_scene_executes_the_right_scene(home):
    fake = FakeTransport(scenes=[{"id": "s1", "name": "취침 모드"}, {"id": "s2", "name": "외출 모드"}])
    ctx = home(fake)
    reply = run(ctx, "run_home_scene", name="외출 모드")
    assert "실행했습니다" in reply and fake.executed == ["s2"]


def test_run_home_scene_lists_when_not_found(home):
    fake = FakeTransport(scenes=[{"id": "s1", "name": "취침 모드"}])
    ctx = home(fake)
    reply = run(ctx, "run_home_scene", name="영화 모드")
    assert "찾지 못했습니다" in reply and "취침 모드" in reply and not fake.executed


def test_missing_token_tells_user_to_set_it(tmp_path, monkeypatch):
    monkeypatch.delenv("SMARTTHINGS_TOKEN", raising=False)
    ctx = Context(Config(data_dir=str(tmp_path)), Memory(tmp_path))
    reply, is_error = registry.run_skill("control_device", {"device": "TV", "action": "off"}, ctx)
    assert not is_error
    assert "연결되지 않았습니다" in reply and "SMARTTHINGS_TOKEN" in reply


def test_expired_token_gives_a_clear_message(home):
    def expired(method, url, headers, body):
        return 401, json.dumps({"error": {"message": "Unauthorized"}})

    ctx = home(expired)
    reply, is_error = registry.run_skill("control_device", {"device": "TV", "action": "off"}, ctx)
    assert not is_error
    assert "만료" in reply


def test_plan_required_is_explained(home):
    def needs_plan(method, url, headers, body):
        return 403, json.dumps({"error": {"message": "An active API plan is required"}})

    ctx = home(needs_plan)
    reply, is_error = registry.run_skill("list_devices", {}, ctx)
    assert not is_error
    assert "유료 플랜" in reply


def test_commands_carry_the_bearer_token(home):
    fake = FakeTransport(devices=[device("tv", "거실 TV", "switch")])
    client = smartthings.SmartThings("abc123", fake)
    client.send("tv", "switch", "on")
    assert fake.commands == [("tv", {"commands": [
        {"component": "main", "capability": "switch", "command": "on", "arguments": []}
    ]})]
