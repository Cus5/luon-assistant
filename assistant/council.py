"""여러 AI를 다루는 곳: 어떤 AI를 쓸 수 있는지 찾고, 주 두뇌를 고르고, 회의를 연다."""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from pathlib import Path

from .brain import ClaudeBrain, claude_create
from .brain_openai import OpenAIStyleBrain
from .config import Config
from .skills import skill

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

# 이름: (화면에 보일 이름, 키를 찾을 환경 변수들). 순서가 주 두뇌를 고르는 우선순위다.
PROVIDERS = {
    "claude": ("Claude", ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")),
    "gpt": ("GPT", ("OPENAI_API_KEY",)),
    "gemini": ("Gemini", ("GEMINI_API_KEY", "GOOGLE_API_KEY")),
}

MEMBER_PROMPT = """\
당신은 여러 AI가 함께 답을 찾는 회의의 위원입니다. 이 회의에서 당신이 맡은 관점은 "{role}"입니다.
아래 질문에 대해 그 관점에서 당신의 결론과 핵심 근거를 한국어로 다섯 문장 안팎으로 말하세요.
다른 위원들의 답과 함께 비교되어 최종 결론으로 정리되므로, 인사나 서론 없이 바로 본론을 말합니다.
확신이 없는 부분은 확신이 없다고 밝히세요."""


@dataclass
class Member:
    key: str
    label: str
    model: str
    client: object


def _has_claude_login() -> bool:
    """키 대신 `ant auth login`으로 로그인해 둔 경우."""
    if os.environ.get("ANTHROPIC_PROFILE", "").strip():
        return True
    folder = Path.home() / ".config" / "anthropic"
    return folder.is_dir() and any(folder.iterdir())


def available_providers() -> list[str]:
    """키가 들어 있는 AI 이름을 우선순위대로 돌려준다."""
    found = [
        name for name, (_, variables) in PROVIDERS.items()
        if any(os.environ.get(v, "").strip() for v in variables)
    ]
    if "claude" not in found and _has_claude_login():
        found.insert(0, "claude")
    return found


AI_TIMEOUT = 240.0


def make_client(provider: str):
    if provider == "claude":
        import anthropic

        # 답이 다 만들어져야 돌아오므로, 긴 글이나 설계도를 쓰는 데 걸리는 시간만큼 기다린다. 다시 해 보기는 한 번만.
        return anthropic.Anthropic(timeout=AI_TIMEOUT, max_retries=1)
    import openai

    if provider == "gpt":
        return openai.OpenAI(timeout=AI_TIMEOUT, max_retries=1)
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    return openai.OpenAI(api_key=key, base_url=GEMINI_BASE_URL, timeout=AI_TIMEOUT, max_retries=1)


def make_members(config: Config, providers: list[str]) -> list[Member]:
    return [
        Member(name, PROVIDERS[name][0], config.models[name], make_client(name))
        for name in providers
    ]


def pick_main(config: Config, providers: list[str]) -> str:
    if config.main_brain != "auto":
        if config.main_brain not in PROVIDERS:
            raise ValueError(f"main_brain은 auto, claude, gpt, gemini 중 하나여야 합니다: {config.main_brain}")
        if config.main_brain not in providers:
            raise ValueError(f"main_brain으로 고른 {config.main_brain}의 키가 .env에 없습니다.")
        return config.main_brain
    return providers[0]


def make_brain(member: Member, config: Config, memory, ctx, confirm, on_tool):
    if member.key == "claude":
        return ClaudeBrain(member.client, config, memory, ctx, confirm, on_tool, model=member.model)
    return OpenAIStyleBrain(
        member.client, config, memory, ctx, confirm, on_tool, model=member.model, label=member.label
    )


def ask_member(member: Member, config: Config, question: str) -> str:
    """위원 한 명에게 질문 하나를 던지고 답을 글로 받는다."""
    system = MEMBER_PROMPT.format(role=config.roles.get(member.key, "자유로운 조언자"))
    if member.key == "claude":
        response = claude_create(
            member.client,
            config,
            model=member.model,
            system=system,
            messages=[{"role": "user", "content": question}],
        )
        if response.stop_reason == "refusal":
            return "(답하지 않음)"
        text = "".join(b.text for b in response.content if b.type == "text")
    else:
        response = member.client.chat.completions.create(
            model=member.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": question},
            ],
        )
        text = response.choices[0].message.content or ""
    return text.strip() or "(빈 답)"


class Council:
    def __init__(self, members: list[Member], config: Config):
        self.members = members
        self.config = config

    def consult(self, question: str) -> str:
        """모든 위원에게 동시에 묻고, 받은 답을 이름표를 붙여 한데 모은다."""
        pool = ThreadPoolExecutor(max_workers=len(self.members))
        futures = [
            (member, pool.submit(ask_member, member, self.config, question))
            for member in self.members
        ]
        sections, answered = [], 0
        deadline = time.monotonic() + self.config.council_timeout
        for member, future in futures:
            try:
                answer = future.result(timeout=max(0.0, deadline - time.monotonic()))
                answered += 1
            except FutureTimeout:
                answer = "(시간 안에 답하지 못함)"
            except Exception as exc:
                answer = f"(오류로 답하지 못함: {type(exc).__name__})"
            role = self.config.roles.get(member.key, "")
            sections.append(f"[{member.label} — {role}]\n{answer}")
        pool.shutdown(wait=False, cancel_futures=True)
        if answered == 0:
            raise RuntimeError("회의에 참여한 AI가 모두 답하지 못했습니다.")
        return "\n\n".join(sections)


def register_council_skill(council: Council) -> None:
    names = ", ".join(member.label for member in council.members)

    @skill(
        "consult_council",
        f"여러 AI({names})에게 같은 질문을 동시에 던져 각자의 의견을 받아 온다. 10초쯤 걸린다. "
        "위원들은 지금까지의 대화를 전혀 모르므로, 질문 안에 필요한 배경과 조건을 빠짐없이 담아야 한다.",
        {"question": {"type": "string", "description": "배경 설명을 포함한, 그 자체로 이해되는 질문"}},
        ["question"],
    )
    def consult_council(ctx, question):
        return council.consult(question)
