"""OpenAI 방식 API를 쓰는 두뇌: GPT와 Gemini.

Gemini는 OpenAI와 같은 형식으로 부를 수 있는 주소를 제공하므로 같은 코드로 둘 다 다룬다.
"""

from __future__ import annotations

import json

from .brain import MAX_STEPS, BaseBrain
from .skills import tool_definitions


class OpenAIStyleBrain(BaseBrain):
    def __init__(self, *args, label: str = "GPT", **kwargs):
        super().__init__(*args, **kwargs)
        self.label = label

    def _build_tools(self) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool["description"],
                    "parameters": tool["input_schema"],
                },
            }
            for tool in tool_definitions()
        ]

    def _create(self):
        return self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": self.system}, *self.messages],
            tools=self.tools,
        )

    def _run_turn(self) -> str | None:
        for _ in range(MAX_STEPS):
            choice = self._create().choices[0]
            message = choice.message

            if choice.finish_reason == "content_filter":
                return None

            if message.tool_calls:
                # 받은 메시지를 통째로 돌려보낸다. Gemini는 여기에 딸려 온 서명이 빠지면 다음 요청을 거부한다.
                self.messages.append(message.model_dump(exclude_none=True))
                images = []
                for call in message.tool_calls:
                    content, extra_images = self._run_tool(call)
                    self.messages.append(
                        {"role": "tool", "tool_call_id": call.id, "content": content}
                    )
                    images.extend(extra_images)
                if images:
                    # 이 형식에서는 도구 결과에 그림을 넣을 수 없어, 바로 뒤에 따로 붙여 보여 준다.
                    self.messages.append({"role": "user", "content": images})
                continue

            text = (message.content or "").strip() or "죄송합니다, 답을 만들지 못했습니다."
            self.messages.append({"role": "assistant", "content": text})
            return text

        fallback = "생각보다 일이 길어져서 여기서 멈췄습니다. 다시 말씀해 주시겠어요?"
        self.messages.append({"role": "assistant", "content": fallback})
        return fallback

    def _run_tool(self, call) -> tuple[str, list[dict]]:
        """스킬을 실행하고 (글로 된 결과, 함께 보여 줄 그림 목록)을 돌려준다."""
        try:
            args = json.loads(call.function.arguments or "{}")
        except json.JSONDecodeError:
            return "입력을 읽지 못했습니다. 올바른 JSON으로 다시 시도하세요.", []
        result, _ = self._call_skill(call.function.name, args)
        if isinstance(result, str):
            return result, []

        texts, images = [], []
        for block in result:
            if block.get("type") == "text":
                texts.append(block["text"])
            elif block.get("type") == "image":
                source = block["source"]
                url = f"data:{source['media_type']};base64,{source['data']}"
                images.append({"type": "image_url", "image_url": {"url": url}})
        if images:
            texts.append("그림은 바로 다음 메시지에 있습니다.")
        return "\n".join(texts) or "완료했습니다.", images
