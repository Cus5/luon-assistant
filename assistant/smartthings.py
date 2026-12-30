"""스마트싱스(SmartThings)로 집 안 기기를 조종한다.

토큰 하나로 기기 목록을 받아 오고, 기기에 명령(켜기/끄기 등)을 보낸다.
토큰은 .env의 SMARTTHINGS_TOKEN에 둔다. 실제 호출은 사용자의 컴퓨터에서 일어난다.
(이 세션의 네트워크에서는 api.smartthings.com을 막으므로, 검사는 가짜 응답으로 돈다.)

알아 둘 점:
- 2024년 12월 30일 이후 만든 개인 토큰(PAT)은 24시간 뒤 만료된다. 만료되면 401이 오고,
  사용자에게 새 토큰이 필요하다고 알린다. 계속 쓰려면 로그인 설정(OAuth)으로 바꿔야 한다.
- 2026년 10월부터 API에 유료 플랜이 필요할 수 있다. 그럴 땐 402나 'plan' 오류가 오므로 그대로 안내한다.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://api.smartthings.com/v1"
TIMEOUT = 15


class SmartThingsError(Exception):
    """사용자에게 그대로 들려줄 수 있는, 쉬운 말로 된 오류."""


def _default_transport(method: str, url: str, headers: dict, body: dict | None):
    """실제 HTTP 호출. (method, url, headers, body) -> (상태 코드, 본문 문자열)"""
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except urllib.error.URLError as exc:
        raise SmartThingsError(
            "스마트싱스에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요."
        ) from exc


class SmartThings:
    def __init__(self, token: str, transport=None):
        self.token = token
        self.transport = transport

    def _call(self, method: str, path: str, body: dict | None = None):
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        transport = self.transport or _default_transport
        status, text = transport(method, BASE + path, headers, body)
        if status in (200, 201, 202, 204):
            return json.loads(text) if text.strip() else {}
        if status in (401, 403) and "plan" in text.lower():
            raise SmartThingsError(
                "스마트싱스 API에 유료 플랜이 필요한 것 같습니다. "
                "스마트싱스 개발자 페이지에서 요금제를 확인해 주세요."
            )
        if status == 401:
            raise SmartThingsError(
                "스마트싱스 연결이 만료됐거나 토큰이 올바르지 않습니다. 새 토큰이 필요합니다."
            )
        if status == 402:
            raise SmartThingsError(
                "스마트싱스 API에 유료 플랜이 필요한 것 같습니다. "
                "스마트싱스 개발자 페이지에서 요금제를 확인해 주세요."
            )
        raise SmartThingsError(f"스마트싱스 요청이 실패했습니다 (코드 {status}). {_message(text)}".strip())

    def devices(self) -> list[dict]:
        items = self._call("GET", "/devices").get("items", [])
        return [_device(item) for item in items]

    def send(self, device_id: str, capability: str, command: str,
             arguments: list | None = None, component: str = "main") -> None:
        body = {"commands": [{
            "component": component,
            "capability": capability,
            "command": command,
            "arguments": arguments or [],
        }]}
        self._call("POST", f"/devices/{urllib.parse.quote(device_id)}/commands", body)

    def scenes(self) -> list[dict]:
        items = self._call("GET", "/scenes").get("items", [])
        return [{"id": s.get("sceneId"), "name": s.get("sceneName") or ""} for s in items]

    def run_scene(self, scene_id: str) -> None:
        self._call("POST", f"/scenes/{urllib.parse.quote(scene_id)}/execute", {})


def _message(text: str) -> str:
    try:
        return json.loads(text).get("error", {}).get("message", "")
    except Exception:
        return ""


def _device(raw: dict) -> dict:
    """기기 하나에서 필요한 것만 추린다: 번호, 보이는 이름, 가진 기능들."""
    capabilities: set[str] = set()
    for component in raw.get("components", []):
        for cap in component.get("capabilities", []):
            if cap.get("id"):
                capabilities.add(cap["id"])
    return {
        "id": raw.get("deviceId", ""),
        "label": raw.get("label") or raw.get("name") or "",
        "capabilities": capabilities,
    }
