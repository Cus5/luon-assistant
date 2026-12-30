"""날씨 스킬. 가입이나 키가 필요 없는 Open-Meteo 서비스를 쓴다."""

import json
import urllib.parse
import urllib.request

from assistant.skills import skill

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# WMO 날씨 코드를 우리말로.
WEATHER_CODES = {
    0: "맑음", 1: "대체로 맑음", 2: "구름 조금", 3: "흐림",
    45: "안개", 48: "서리 안개",
    51: "약한 이슬비", 53: "이슬비", 55: "강한 이슬비",
    56: "어는 이슬비", 57: "강한 어는 이슬비",
    61: "약한 비", 63: "비", 65: "강한 비",
    66: "어는 비", 67: "강한 어는 비",
    71: "약한 눈", 73: "눈", 75: "강한 눈", 77: "싸락눈",
    80: "약한 소나기", 81: "소나기", 82: "강한 소나기",
    85: "약한 눈 소나기", 86: "강한 눈 소나기",
    95: "뇌우", 96: "우박을 동반한 뇌우", 99: "강한 우박을 동반한 뇌우",
}


def _get_json(url: str, params: dict) -> dict:
    full = url + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(full, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def describe(code) -> str:
    return WEATHER_CODES.get(code, f"날씨 코드 {code}")


@skill(
    "get_weather",
    "어느 도시의 지금 날씨와 사흘 치 예보를 가져온다.",
    {"city": {"type": "string", "description": "도시 이름. 비워 두면 사용자의 기본 지역."}},
)
def get_weather(ctx, city=""):
    city = (city or ctx.config.city).strip()
    places = _get_json(GEOCODE_URL, {"name": city, "count": 1, "language": "ko"}).get("results")
    if not places:
        return f"'{city}'라는 곳을 찾지 못했습니다."
    place = places[0]
    data = _get_json(
        FORECAST_URL,
        {
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "auto",
            "forecast_days": 3,
        },
    )
    now = data["current"]
    lines = [
        f"{place.get('name', city)} 지금: {describe(now['weather_code'])}, "
        f"기온 {now['temperature_2m']}도, 체감 {now['apparent_temperature']}도, "
        f"습도 {now['relative_humidity_2m']}퍼센트, 바람 시속 {now['wind_speed_10m']}킬로미터"
    ]
    daily = data["daily"]
    for i, day in enumerate(daily["time"]):
        lines.append(
            f"{day}: {describe(daily['weather_code'][i])}, "
            f"최저 {daily['temperature_2m_min'][i]}도, 최고 {daily['temperature_2m_max'][i]}도, "
            f"비 올 확률 {daily['precipitation_probability_max'][i]}퍼센트"
        )
    return "\n".join(lines)
