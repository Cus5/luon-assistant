"""교환대: 두뇌는 하나인데 말을 거는 곳은 여럿(컴퓨터의 마이크, 휴대폰)이라, 한 번에 한 곳씩 차례로 잇는다."""

from __future__ import annotations

import threading

REMOTE_NOTE = "(휴대폰으로 보낸 말입니다. 사용자는 지금 컴퓨터 화면을 볼 수 없습니다) "


class Switchboard:
    def __init__(self, ctx, local):
        self.ctx = ctx
        self.local = local  # 컴퓨터 앞의 대화 창구 (Console 또는 VoiceChat)
        self.brain = None  # 두뇌는 이 교환대의 confirm/on_tool을 받아 만들어진 뒤에 꽂힌다.
        self.lock = threading.Lock()
        self._confirm = local.confirm
        self._on_tool = local.on_tool
        ctx.confirm = self.confirm

    # 두뇌와 스킬은 늘 이 둘을 부른다. 지금 말을 건 쪽으로 알아서 이어진다.
    def confirm(self, question: str) -> bool:
        return self._confirm(question)

    def on_tool(self, name: str) -> None:
        self._on_tool(name)

    def ask(self, text: str, log: bool = True) -> str:
        """컴퓨터 앞에서 한 말."""
        with self.lock:
            self.ctx.produced = []
            return self.brain.ask(text, log=log)

    def ask_remote(self, text: str, confirm, on_tool, begin=None) -> tuple[str, list[str]]:
        """휴대폰에서 보낸 말. 답과, 그 말을 처리하며 만든 작업물들을 돌려준다.

        begin은 차례가 왔을 때 한 번 부른다. 기다리는 동안 휴대폰에서 취소했으면 False를 돌려주고, 그러면 두뇌에 넘기지 않는다.
        """
        with self.lock:
            if begin is not None and not begin():
                return "", []
            self.ctx.origin, self.ctx.produced = "remote", []
            self._confirm, self._on_tool = confirm, on_tool
            try:
                reply = self.brain.ask(REMOTE_NOTE + text)
                return reply, list(dict.fromkeys(self.ctx.produced))
            finally:
                self.ctx.origin = "local"
                self._confirm, self._on_tool = self.local.confirm, self.local.on_tool
