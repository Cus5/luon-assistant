"""인터넷, 마이크, 스피커 없이 돌릴 수 있는 검사들. 실제 AI 대신 가짜 응답을 쓴다."""

import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from assistant import council as council_module  # noqa: E402
from assistant import skills as skills_module  # noqa: E402
from assistant.brain import ClaudeBrain  # noqa: E402
from assistant.brain_openai import OpenAIStyleBrain  # noqa: E402
from assistant.config import Config, load_config, load_env  # noqa: E402
from assistant.context import Context, Timers  # noqa: E402
from assistant.ears import FRAME_SAMPLES, UtteranceDetector, split_wake_word  # noqa: E402
from assistant.memory import Memory  # noqa: E402
from assistant.voice import clean_for_speech  # noqa: E402
from main import is_yes, squash  # noqa: E402

skills_module.load_skills(ROOT / "skills")
pc = sys.modules["jarvis_skill_pc"]
weather = sys.modules["jarvis_skill_weather"]


@pytest.fixture
def env(tmp_path):
    config = Config(data_dir=str(tmp_path))
    memory = Memory(tmp_path)
    return config, memory, Context(config, memory)


# ---- 가짜 AI ---------------------------------------------------------------


def text_block(text):
    return NS(type="text", text=text)


def tool_block(name, args, block_id="tu_1"):
    return NS(type="tool_use", name=name, input=args, id=block_id)


class FakeClaude:
    """미리 정해 둔 응답을 차례로 돌려주고, 받은 요청을 기록한다."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.messages = NS(create=self._create)
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def claude_reply(stop_reason, *blocks):
    return NS(stop_reason=stop_reason, content=list(blocks))


def make_claude(env, responses, confirm=lambda q: True, **config_changes):
    config, memory, ctx = env
    for key, value in config_changes.items():
        setattr(config, key, value)
    client = FakeClaude(responses)
    brain = ClaudeBrain(client, config, memory, ctx, confirm, model="claude-opus-5-6")
    return brain, client


# ---- Claude 두뇌 -----------------------------------------------------------


def test_claude_plain_answer_is_logged(env):
    brain, client = make_claude(env, [claude_reply("end_turn", text_block("안녕하세요."))])
    assert brain.ask("안녕") == "안녕하세요."
    request = client.requests[0]
    assert request["fallbacks"] == "default" and request["output_config"] == {"effort": "low"}
    assert request["messages"][0]["content"].endswith("] 안녕")
    assert any(t.get("type") == "web_search_20260318" for t in request["tools"])
    assert env[1].recent_exchanges(5)[0]["assistant"] == "안녕하세요."


def test_claude_runs_skill_then_answers(env):
    brain, client = make_claude(
        env,
        [
            claude_reply("tool_use", tool_block("remember", {"fact": "사용자는 재즈를 좋아한다"})),
            claude_reply("end_turn", text_block("기억해 두겠습니다.")),
        ],
    )
    assert brain.ask("나 재즈 좋아해") == "기억해 두겠습니다."
    assert env[1].facts[0]["fact"] == "사용자는 재즈를 좋아한다"
    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "tu_1"
    assert "is_error" not in result


def test_claude_reports_skill_errors_to_model(env):
    brain, client = make_claude(
        env,
        [
            claude_reply("tool_use", tool_block("no_such_skill", {})),
            claude_reply("end_turn", text_block("그건 못 했습니다.")),
        ],
    )
    brain.ask("이상한 거 해줘")
    assert client.requests[1]["messages"][-1]["content"][0]["is_error"] is True


def test_claude_confirm_denied_skips_dangerous_skill(env, monkeypatch):
    ran = []
    monkeypatch.setattr(pc.subprocess, "run", lambda *a, **k: ran.append(a))
    asked = []
    brain, client = make_claude(
        env,
        [
            claude_reply("tool_use", tool_block("power_off", {"mode": "shutdown"})),
            claude_reply("end_turn", text_block("취소했습니다.")),
        ],
        confirm=lambda q: asked.append(q) or False,
    )
    brain.ask("컴퓨터 꺼줘")
    assert asked == ["컴퓨터를 끌까요?"] and ran == []
    assert "허락하지 않아" in client.requests[1]["messages"][-1]["content"][0]["content"]


def test_claude_pause_turn_is_resumed(env):
    brain, client = make_claude(
        env,
        [
            claude_reply("pause_turn", NS(type="server_tool_use", id="s1", name="web_search", input={})),
            claude_reply("end_turn", text_block("찾았습니다.")),
        ],
    )
    assert brain.ask("검색해줘") == "찾았습니다."
    assert client.requests[1]["messages"][-1]["role"] == "assistant"


def test_claude_refusal_leaves_history_clean(env):
    brain, _ = make_claude(env, [claude_reply("refusal")])
    assert "도와드릴 수 없습니다" in brain.ask("나쁜 부탁")
    assert brain.messages == []


def test_claude_api_error_rolls_back_history(env):
    brain, _ = make_claude(
        env,
        [
            claude_reply("tool_use", tool_block("list_timers", {})),
            RuntimeError("연결 끊김"),
            claude_reply("end_turn", text_block("다시 됐습니다.")),
        ],
    )
    with pytest.raises(RuntimeError):
        brain.ask("타이머 알려줘")
    assert brain.messages == []
    assert brain.ask("다시") == "다시 됐습니다."


def test_claude_trim_drops_old_turns_and_thinking(env):
    responses = [
        claude_reply("end_turn", NS(type="thinking", thinking="", signature="x"), text_block(f"답{i}"))
        for i in range(5)
    ]
    brain, client = make_claude(env, responses, max_turns=4)
    for i in range(5):
        brain.ask(f"질문{i}")
    assert [m["role"] for m in brain.messages] == ["user", "assistant"] * 2
    assert brain.messages[0]["content"].endswith("질문3")
    for message in brain.messages:
        if not isinstance(message["content"], str):
            assert all(b.type != "thinking" for b in message["content"])
    # 실행 중에는 시스템 프롬프트와 도구 목록이 바뀌지 않아야 한다.
    assert all(r["system"] == client.requests[0]["system"] for r in client.requests)
    assert all(r["tools"] == client.requests[0]["tools"] for r in client.requests)


def test_past_conversation_is_recalled_on_restart(env):
    brain, _ = make_claude(env, [claude_reply("end_turn", text_block("네."))])
    brain.ask("내일 시험이야")
    env[1].remember("사용자는 고등학생이다")
    again, _ = make_claude(env, [])
    assert again.messages[0]["content"].endswith("내일 시험이야")
    assert again.messages[1] == {"role": "assistant", "content": "네."}
    assert "사용자는 고등학생이다" in again.system


# ---- GPT / Gemini 두뇌 ------------------------------------------------------


class FakeOpenAI:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


def openai_reply(content=None, tool_calls=None, finish="stop"):
    dumped = {"role": "assistant"}
    if content:
        dumped["content"] = content
    if tool_calls:
        dumped["tool_calls"] = [
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.function.name, "arguments": c.function.arguments},
                "extra_content": {"google": {"thought_signature": "sig"}},
            }
            for c in tool_calls
        ]
    message = NS(content=content, tool_calls=tool_calls, model_dump=lambda exclude_none=True: dumped)
    return NS(choices=[NS(message=message, finish_reason="tool_calls" if tool_calls else finish)])


def call(name, args, call_id="call_1"):
    return NS(id=call_id, function=NS(name=name, arguments=json.dumps(args, ensure_ascii=False)))


def make_openai(env, responses):
    config, memory, ctx = env
    client = FakeOpenAI(responses)
    brain = OpenAIStyleBrain(
        client, config, memory, ctx, lambda q: True, model="gemini-test", label="Gemini"
    )
    return brain, client


def test_openai_style_tool_round_trip_keeps_signature(env):
    brain, client = make_openai(
        env,
        [
            openai_reply(tool_calls=[call("add_note", {"text": "우유 사기"})]),
            openai_reply("적어 두었습니다."),
        ],
    )
    assert brain.ask("우유 사라고 적어줘") == "적어 두었습니다."
    assert "우유 사기" in (env[0].data_path / "notes.md").read_text(encoding="utf-8")
    sent = client.requests[1]["messages"]
    assert sent[0]["role"] == "system"
    assert sent[-2]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "sig"
    assert sent[-1] == {"role": "tool", "tool_call_id": "call_1", "content": "메모했습니다."}
    assert client.requests[0]["tools"][0]["type"] == "function"
    assert "인터넷 검색을 할 수 없습니다" in brain.system


def test_openai_style_screenshot_goes_in_following_message(env, monkeypatch):
    from PIL import Image

    picture = pc.encode_image(Image.new("RGB", (3000, 1000), "navy"))
    monkeypatch.setitem(
        skills_module.REGISTRY, "look_at_screen",
        skills_module.Skill("look_at_screen", "", {}, [], lambda ctx: [picture, {"type": "text", "text": "화면"}]),
    )
    brain, client = make_openai(
        env, [openai_reply(tool_calls=[call("look_at_screen", {})]), openai_reply("파란 화면입니다.")]
    )
    brain.ask("화면 봐줘")
    sent = client.requests[1]["messages"]
    assert sent[-2]["role"] == "tool" and "다음 메시지" in sent[-2]["content"]
    assert sent[-1]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_openai_style_bad_json_is_reported(env):
    bad = NS(id="c1", function=NS(name="add_note", arguments="{not json"))
    brain, client = make_openai(env, [openai_reply(tool_calls=[bad]), openai_reply("다시 할게요.")])
    brain.ask("적어줘")
    assert "읽지 못했습니다" in client.requests[1]["messages"][-1]["content"]


# ---- 회의 -------------------------------------------------------------------


def test_providers_follow_keys(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(council_module, "_has_claude_login", lambda: False)
    assert council_module.available_providers() == []
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    providers = council_module.available_providers()
    assert providers == ["claude", "gemini"]
    assert council_module.pick_main(Config(), providers) == "claude"
    assert council_module.pick_main(Config(main_brain="gemini"), providers) == "gemini"
    with pytest.raises(ValueError):
        council_module.pick_main(Config(main_brain="gpt"), providers)


def test_council_collects_every_opinion_and_survives_failures():
    config = Config(council_timeout=1.0)
    slow = NS(chat=NS(completions=NS(create=lambda **k: time.sleep(3))))

    def broken(**kwargs):
        raise RuntimeError("서버 오류")

    members = [
        council_module.Member("claude", "Claude", "c", FakeClaude([claude_reply("end_turn", text_block("A가 낫습니다."))])),
        council_module.Member("gpt", "GPT", "g", NS(chat=NS(completions=NS(create=broken)))),
        council_module.Member("gemini", "Gemini", "m", slow),
    ]
    started = time.monotonic()
    report = council_module.Council(members, config).consult("A와 B 중 무엇이 나을까?")
    assert time.monotonic() - started < 2.5
    assert "[Claude — " in report and "A가 낫습니다." in report
    assert "오류로 답하지 못함" in report and "시간 안에 답하지 못함" in report
    assert "신중한 검토자" in members[0].client.requests[0]["system"]


def test_council_fails_loudly_when_nobody_answers():
    def broken(**kwargs):
        raise RuntimeError("x")

    member = council_module.Member("gpt", "GPT", "g", NS(chat=NS(completions=NS(create=broken))))
    with pytest.raises(RuntimeError):
        council_module.Council([member], Config()).consult("질문")


def test_main_brain_is_told_about_council_only_when_it_exists(env):
    brain, _ = make_claude(env, [])
    assert "consult_council" not in brain.system
    member = council_module.Member("claude", "Claude", "c", FakeClaude([]))
    council_module.register_council_skill(council_module.Council([member, member], env[0]))
    try:
        brain, client = make_claude(env, [])
        assert "consult_council" in brain.system
        assert any(t.get("name") == "consult_council" for t in brain.tools)
    finally:
        del skills_module.REGISTRY["consult_council"]


# ---- 귀 ---------------------------------------------------------------------


def frames(seconds, loudness, rng):
    count = int(seconds * 1000 / 30)
    return [(rng.standard_normal(FRAME_SAMPLES) * loudness).astype(np.int16) for _ in range(count)]


def test_detector_cuts_one_utterance_and_ignores_clicks():
    rng = np.random.default_rng(0)
    detector = UtteranceDetector()
    stream = (
        frames(0.5, 30, rng)      # 조용함
        + frames(0.06, 5000, rng)  # 짧은 딸깍 소리
        + frames(1.2, 30, rng)
        + frames(1.0, 5000, rng)   # 말소리 1초
        + frames(1.2, 30, rng)
    )
    found = [audio for audio in (detector.feed(f) for f in stream) if audio is not None]
    assert len(found) == 1
    assert 1.0 <= len(found[0]) / 16000 <= 2.4


def test_detector_adapts_to_steady_noise():
    rng = np.random.default_rng(1)
    detector = UtteranceDetector()
    assert all(detector.feed(f) is None for f in frames(6, 600, rng))
    assert not detector.speaking
    # 소음 속에서도 그보다 훨씬 큰 말소리는 잡아낸다.
    stream = frames(1.0, 6000, rng) + frames(1.2, 600, rng)
    assert sum(detector.feed(f) is not None for f in stream) == 1


def test_detector_recovers_when_noise_starts_later():
    rng = np.random.default_rng(2)
    detector = UtteranceDetector(max_ms=3000)
    for f in frames(1, 30, rng):
        detector.feed(f)
    # 조용하다가 선풍기 같은 소음이 켜진 경우: 한 번은 말로 착각해도 그 뒤로는 소음으로 본다.
    results = [detector.feed(f) for f in frames(12, 800, rng)]
    assert sum(r is not None for r in results) == 1
    assert not detector.speaking


@pytest.mark.parametrize(
    "heard, expected",
    [
        ("루온 오늘 날씨 어때", (True, "오늘 날씨 어때")),
        ("루온아, 메모장 켜 줘.", (True, "메모장 켜 줘")),
        ("루온", (True, "")),
        ("루온아", (True, "")),
        ("오늘 날씨 어때 루온", (True, "오늘 날씨 어때")),
        ("그냥 혼잣말", (False, "그냥 혼잣말")),
    ],
)
def test_wake_word(heard, expected):
    assert split_wake_word(heard, Config().all_wake_words()) == expected


# ---- 스킬 -------------------------------------------------------------------


def test_memory_remember_forget_and_broken_file(tmp_path):
    memory = Memory(tmp_path)
    assert memory.remember("사용자는 커피를 좋아한다") and not memory.remember("사용자는 커피를 좋아한다")
    assert Memory(tmp_path).facts[0]["fact"] == "사용자는 커피를 좋아한다"
    assert memory.forget("커피") == ["사용자는 커피를 좋아한다"] and memory.facts == []
    (tmp_path / "memory.json").write_text("{깨짐", encoding="utf-8")
    assert Memory(tmp_path).facts == [] and (tmp_path / "memory.broken.json").exists()


def test_timer_announces_and_cancels():
    timers = Timers()
    kept = timers.add(0.05, "라면")
    dropped = timers.add(0.05, "빨래")
    assert timers.cancel(dropped) and len(timers.list()) == 1
    assert timers.announcements.get(timeout=2) == "라면 시간이 됐습니다."
    assert timers.announcements.empty() and not timers.cancel(kept)


def test_run_skill_validates_input(env):
    ctx = env[2]
    assert skills_module.run_skill("set_timer", {}, ctx) == ("필수 입력이 빠졌습니다: seconds", True)
    assert skills_module.run_skill("set_timer", {"seconds": 5, "x": 1}, ctx)[1] is True
    assert skills_module.run_skill("set_timer", {"seconds": -1}, ctx)[1] is True
    text, failed = skills_module.run_skill("set_timer", {"seconds": 60, "label": "차"}, ctx)
    assert not failed and "60초" in text


def test_find_shortcut_prefers_best_match(tmp_path):
    for name in ("KakaoTalk.lnk", "KakaoTalk Uninstall.lnk", "Kakao Map.lnk", "Chrome.lnk"):
        (tmp_path / name).touch()
    (tmp_path / "Games").mkdir()
    (tmp_path / "Games" / "Kakao Games Launcher.lnk").touch()
    assert pc.find_shortcut("kakaotalk", [tmp_path]).name == "KakaoTalk.lnk"
    assert pc.find_shortcut("kakao", [tmp_path]).name == "Kakao Map.lnk"
    assert pc.find_shortcut("없는프로그램", [tmp_path, tmp_path / "missing"]) is None


def test_urls_are_limited_to_web_pages():
    assert pc.normalize_url("naver.com") == "https://naver.com"
    assert pc.normalize_url("http://a.kr") == "http://a.kr"
    with pytest.raises(ValueError):
        pc.normalize_url("file:///C:/Windows")


def test_browser_search_builds_url(env, monkeypatch):
    opened = []
    monkeypatch.setattr(pc.webbrowser, "open", opened.append)
    skills_module.run_skill("search_in_browser", {"query": "아이언맨 OST", "site": "youtube"}, env[2])
    assert opened[0].startswith("https://www.youtube.com/results?search_query=%EC%95%84")


def test_screenshot_is_shrunk_for_the_api():
    from PIL import Image

    block = pc.encode_image(Image.new("RGBA", (3840, 2160), "white"))
    assert block["source"]["media_type"] == "image/jpeg"
    import base64
    import io

    assert max(Image.open(io.BytesIO(base64.b64decode(block["source"]["data"]))).size) == 1568


def test_weather_report(env, monkeypatch):
    def fake(url, params):
        if "geocoding" in url:
            assert params["name"] == "서울"
            return {"results": [{"name": "서울특별시", "latitude": 37.5, "longitude": 127.0}]}
        return {
            "current": {"temperature_2m": -2.1, "apparent_temperature": -6.0,
                        "relative_humidity_2m": 40, "weather_code": 71, "wind_speed_10m": 12.0},
            "daily": {"time": ["2026-12-30"], "weather_code": [3], "temperature_2m_max": [1.0],
                      "temperature_2m_min": [-5.0], "precipitation_probability_max": [20]},
        }

    monkeypatch.setattr(weather, "_get_json", fake)
    text, failed = skills_module.run_skill("get_weather", {}, env[2])
    assert not failed and "서울특별시 지금: 약한 눈, 기온 -2.1도" in text and "비 올 확률 20퍼센트" in text
    monkeypatch.setattr(weather, "_get_json", lambda url, params: {})
    assert "찾지 못했습니다" in skills_module.run_skill("get_weather", {"city": "없는곳"}, env[2])[0]


def test_tool_definitions_are_stable_and_well_formed():
    first, second = skills_module.tool_definitions(), skills_module.tool_definitions()
    assert first == second and [t["name"] for t in first] == sorted(t["name"] for t in first)
    for tool in first:
        assert set(tool["input_schema"]["required"]) <= set(tool["input_schema"]["properties"])


# ---- 그 밖 ------------------------------------------------------------------


def test_speech_text_is_cleaned():
    spoken = clean_for_speech("**좋아요!** 😀\n- 첫째\n- [여기](https://a.com) 참고 https://b.com/x")
    assert spoken == "좋아요! 첫째 여기 참고"


def test_yes_no_and_exit_words():
    assert is_yes("네, 해 주세요.") and is_yes("응 그래")
    assert not is_yes("아니 하지 마") and not is_yes("음... 글쎄")
    assert squash("잘 가!") == "잘가"


def test_config_and_env_files(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"name": "울트론", "models": {"gpt": "gpt-x"}, "모르는값": 1}), encoding="utf-8")
    config = load_config(path)
    assert config.name == "울트론" and config.models["gpt"] == "gpt-x"
    assert config.models["claude"] == "claude-opus-5-6"
    assert config.all_wake_words()[0] == "울트론"

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "원래값")
    env_file = tmp_path / ".env"
    env_file.write_text('# 주석\nOPENAI_API_KEY = "sk-test"\nGEMINI_API_KEY=새값\nANTHROPIC_API_KEY=\n', encoding="utf-8")
    load_env(env_file)
    import os

    assert os.environ["OPENAI_API_KEY"] == "sk-test" and os.environ["GEMINI_API_KEY"] == "원래값"
