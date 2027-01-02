"""집 안 기기 조종 스킬(스마트싱스). "TV 꺼줘", "거실 불 켜줘", "취침 모드" 같은 말에 쓴다.

실제 조종은 스마트싱스에 연결된 기기에만 된다. .env의 SMARTTHINGS_TOKEN이 있어야 동작한다.
"""

import functools
import os

from assistant import smartthings
from assistant.skills import skill


def _guarded(func):
    """스마트싱스 오류는 쉬운 말 그대로 사용자에게 들려준다(오류로 처리하지 않는다)."""

    @functools.wraps(func)
    def wrapper(ctx, **kwargs):
        try:
            return func(ctx, **kwargs)
        except smartthings.SmartThingsError as exc:
            return str(exc)

    return wrapper

# 동작 이름 -> 보낼 명령. 한 동작에 여러 후보가 있으면 기기가 가진 첫 기능을 쓴다.
# (기능 이름, 명령, 인자) — 인자가 "amount"면 숫자를 넣고, 목록이면 그대로, None이면 없음.
ACTIONS = {
    "on": [("switch", "on", None)],
    "off": [("switch", "off", None)],
    "mute": [("audioMute", "setMute", ["muted"])],
    "unmute": [("audioMute", "setMute", ["unmuted"])],
    "open": [("doorControl", "open", []), ("windowShade", "open", [])],
    "close": [("doorControl", "close", []), ("windowShade", "close", [])],
    "lock": [("lock", "lock", [])],
    "set_level": [("switchLevel", "setLevel", "amount")],
    "set_volume": [("audioVolume", "setVolume", "amount")],
    "set_temperature": [
        ("thermostatCoolingSetpoint", "setCoolingSetpoint", "amount"),
        ("thermostatHeatingSetpoint", "setHeatingSetpoint", "amount"),
    ],
}
PERCENT_ACTIONS = {"set_level", "set_volume"}


def _reply(action: str, label: str, amount) -> str:
    return {
        "on": f"{label}을(를) 켰습니다.",
        "off": f"{label}을(를) 껐습니다.",
        "mute": f"{label}을(를) 음소거했습니다.",
        "unmute": f"{label}의 음소거를 해제했습니다.",
        "open": f"{label}을(를) 열었습니다.",
        "close": f"{label}을(를) 닫았습니다.",
        "lock": f"{label}을(를) 잠갔습니다.",
        "set_level": f"{label}의 밝기를 {amount}으로 맞췄습니다.",
        "set_volume": f"{label}의 소리를 {amount}으로 맞췄습니다.",
        "set_temperature": f"{label}의 온도를 {amount}도로 맞췄습니다.",
    }[action]


def _client(ctx):
    token = os.environ.get("SMARTTHINGS_TOKEN", "").strip()
    if not token:
        raise smartthings.SmartThingsError(
            "아직 스마트싱스가 연결되지 않았습니다. .env 파일에 SMARTTHINGS_TOKEN을 넣어 주세요."
        )
    transport = getattr(ctx, "smartthings_transport", None)  # 검사에서 가짜를 끼워 넣기 위함
    return smartthings.SmartThings(token, transport)


# 사람들이 흔히 다르게 부르는 말을 기기 이름과 맞추기 위해 같은 꼴로 바꾼다.
_SYNONYMS = [("텔레비전", "tv"), ("티비", "tv"), ("에어콘", "에어컨")]


def _norm(text: str) -> str:
    joined = "".join(str(text).lower().split())
    for word, canonical in _SYNONYMS:
        joined = joined.replace(word, canonical)
    return joined


def _match(query: str, devices: list[dict]):
    """말한 이름에 가장 잘 맞는 기기 하나를 찾는다. 하나로 못 좁히면 (None, 후보 목록)."""
    q = _norm(query)
    if not q:
        return None, devices
    exact = [d for d in devices if _norm(d["label"]) == q]
    if exact:
        return exact[0], []
    part = [d for d in devices if _norm(d["label"]) in q or q in _norm(d["label"])]
    if len(part) == 1:
        return part[0], []
    return None, part


def _not_found(query: str, candidates: list[dict], devices: list[dict]) -> str:
    names = [d["label"] for d in (candidates or devices) if d["label"]]
    shown = ", ".join(names[:12]) if names else "없음"
    if candidates:
        return f"'{query}'에 맞는 기기가 여럿입니다: {shown}. 어느 것인지 더 정확히 말씀해 주세요."
    return f"'{query}'에 해당하는 기기를 찾지 못했습니다. 조종할 수 있는 기기: {shown}."


@skill(
    "list_devices",
    "스마트싱스에 연결된, 조종할 수 있는 집 안 기기와 미리 만들어 둔 모드(장면)의 목록을 가져온다. "
    "어떤 기기를 조종할 수 있는지, 또는 기기 이름이 확실하지 않을 때 먼저 확인한다.",
)
@_guarded
def list_devices(ctx):
    client = _client(ctx)
    devices = [d["label"] for d in client.devices() if d["label"]]
    scenes = [s["name"] for s in client.scenes() if s["name"]]
    if not devices and not scenes:
        return "조종할 수 있는 기기가 없습니다. 스마트싱스 앱에 기기가 등록돼 있는지 확인해 주세요."
    parts = []
    if devices:
        parts.append("기기: " + ", ".join(devices))
    if scenes:
        parts.append("모드: " + ", ".join(scenes))
    return "\n".join(parts)


@skill(
    "control_device",
    "스마트싱스에 연결된 집 안 기기 하나를 조종한다. TV·조명·선풍기·에어컨·플러그 등을 켜고 끄거나, "
    "밝기·소리·온도를 맞추거나, 블라인드를 여닫는다. 기기 이름이 확실하지 않으면 먼저 list_devices로 확인한다. "
    "세탁기처럼 '돌려 줘' 하고 동작을 시작하는 가전은 기기마다 방식이 달라 전원만 켜질 수 있으니, "
    "그런 일은 사용자가 스마트싱스 앱에서 모드를 만들어 두고 run_home_scene으로 실행하도록 권한다. "
    "문 잠금을 푸는 일은 이 스킬이 아니라 unlock_door로만 한다.",
    {
        "device": {"type": "string", "description": "조종할 기기 이름. 예: '거실 TV', '안방 조명'"},
        "action": {
            "type": "string",
            "enum": ["on", "off", "mute", "unmute", "open", "close", "lock",
                     "set_level", "set_volume", "set_temperature"],
            "description": "on/off는 켜고 끄기, mute/unmute는 음소거, open/close는 여닫기(블라인드 등), "
            "lock은 잠그기, set_level은 밝기(0~100), set_volume은 소리(0~100), set_temperature는 온도(도)",
        },
        "amount": {"type": "integer", "description": "set_level·set_volume·set_temperature일 때의 값"},
    },
    ["device", "action"],
)
@_guarded
def control_device(ctx, device, action, amount=None):
    client = _client(ctx)
    devices = client.devices()
    dev, candidates = _match(device, devices)
    if dev is None:
        return _not_found(device, candidates, devices)
    for capability, command, arg in ACTIONS[action]:
        if capability not in dev["capabilities"]:
            continue
        if arg == "amount":
            if amount is None:
                return "얼마로 맞출지 숫자를 함께 알려 주세요."
            value = int(amount)
            if action in PERCENT_ACTIONS:
                value = max(0, min(100, value))
            arguments = [value]
        else:
            arguments = list(arg) if arg else []
        if capability == "doorControl" and command == "open" and not ctx.confirm(f"{dev['label']} 문을 열까요?"):
            return "열지 않았습니다."  # 차고 문이나 대문은 도어락 풀기와 같은 무게로 다룬다
        client.send(dev["id"], capability, command, arguments)
        return _reply(action, dev["label"], amount)
    return f"'{dev['label']}'은(는) 그 동작을 지원하지 않습니다."


@skill(
    "unlock_door",
    "스마트싱스에 연결된 스마트 도어록의 잠금을 푼다. 안전을 위해 실행 전에 사용자에게 한 번 더 확인한다.",
    {"device": {"type": "string", "description": "잠금을 풀 도어록 이름. 예: '현관문'"}},
    ["device"],
    confirm=lambda args: f"'{args.get('device', '')}' 잠금을 풀까요?",
)
@_guarded
def unlock_door(ctx, device):
    client = _client(ctx)
    devices = client.devices()
    dev, candidates = _match(device, devices)
    if dev is None:
        return _not_found(device, candidates, devices)
    if "lock" not in dev["capabilities"]:
        return f"'{dev['label']}'은(는) 잠금장치가 아닙니다."
    client.send(dev["id"], "lock", "unlock", [])
    return f"{dev['label']} 잠금을 풀었습니다."


@skill(
    "run_home_scene",
    "스마트싱스 앱에서 미리 만들어 둔 모드(장면)를 실행한다. 예: '취침 모드', '외출 모드'. "
    "여러 기기를 한 번에 바꾸거나, 세탁기 돌리기처럼 가전의 동작을 시작하는 데 쓴다.",
    {"name": {"type": "string", "description": "실행할 모드 이름"}},
    ["name"],
)
@_guarded
def run_home_scene(ctx, name):
    client = _client(ctx)
    scenes = client.scenes()
    q = _norm(name)
    match = [s for s in scenes if _norm(s["name"]) == q]
    if not match:
        match = [s for s in scenes if q and (_norm(s["name"]) in q or q in _norm(s["name"]))]
    if len(match) != 1:
        names = ", ".join(s["name"] for s in scenes if s["name"]) or "없음"
        return f"'{name}' 모드를 찾지 못했습니다. 만들어 둔 모드: {names}."
    client.run_scene(match[0]["id"])
    return f"{match[0]['name']}을(를) 실행했습니다."
