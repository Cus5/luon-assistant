"""장기 기억: 사용자에 대해 알게 된 사실과 지난 대화를 파일에 남긴다.

프로그램을 껐다 켜도 남아 있어서, 쓸수록 비서가 사용자를 더 잘 알게 된다.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path


class Memory:
    def __init__(self, data_dir: Path):
        self.facts_path = data_dir / "memory.json"
        self.history_path = data_dir / "history.jsonl"
        self.facts: list[dict] = []
        if self.facts_path.exists():
            try:
                facts = json.loads(self.facts_path.read_text(encoding="utf-8-sig"))
                if not isinstance(facts, list):
                    raise ValueError("목록이 아님")
                # 손으로 고치다 글만 적은 줄도 받아 준다.
                facts = [item if isinstance(item, dict) else {"fact": str(item)} for item in facts]
                self.facts = [{**item, "date": str(item.get("date") or "날짜 모름")} for item in facts
                              if isinstance(item.get("fact"), str) and item["fact"].strip()]
            except (ValueError, OSError):  # 깨진 JSON, 다른 글자 방식으로 저장된 파일 모두 ValueError다
                # 깨진 파일은 덮어쓰지 않도록 옆에 보관하고 빈 기억으로 시작한다. 전에 보관한 것도 남긴다.
                kept = self.facts_path.with_suffix(".broken.json")
                if kept.exists():
                    kept = self.facts_path.with_name(f"memory.broken-{datetime.now():%Y%m%d-%H%M%S}.json")
                try:
                    self.facts_path.replace(kept)
                    print(f"  (기억 파일을 읽지 못해 {kept.name}으로 옮겨 두고 빈 기억으로 시작합니다.)")
                except OSError:
                    pass
                self.facts = []

    def _save(self) -> None:
        # 옆에 다 쓴 다음 바꿔치기한다. 쓰는 도중에 꺼져도 원래 파일이 깨지지 않는다.
        fresh = self.facts_path.with_name(self.facts_path.name + ".new")
        fresh.write_text(json.dumps(self.facts, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(fresh, self.facts_path)

    def remember(self, fact: str) -> bool:
        """새 사실을 저장한다. 이미 같은 내용이 있으면 False."""
        fact = fact.strip()
        if not fact or any(item["fact"] == fact for item in self.facts):
            return False
        self.facts.append({"fact": fact, "date": datetime.now().strftime("%Y-%m-%d")})
        self._save()
        return True

    def forget(self, keyword: str) -> list[str]:
        """keyword가 들어간 기억을 지우고, 지운 내용을 돌려준다."""
        keyword = keyword.strip().lower()
        if not keyword:
            return []
        removed = [item["fact"] for item in self.facts if keyword in item["fact"].lower()]
        if removed:
            self.facts = [item for item in self.facts if keyword not in item["fact"].lower()]
            self._save()
        return removed

    def as_text(self) -> str:
        if not self.facts:
            return "(아직 기억해 둔 것이 없음)"
        return "\n".join(f"- {item['fact']} ({item['date']})" for item in self.facts)

    def log_exchange(self, user: str, assistant: str) -> None:
        line = json.dumps(
            {"t": datetime.now().isoformat(timespec="seconds"), "user": user, "assistant": assistant},
            ensure_ascii=False,
        )
        with self.history_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def recent_exchanges(self, count: int) -> list[dict]:
        if count <= 0 or not self.history_path.exists():
            return []
        exchanges = []
        for line in self.history_path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if item.get("user") and item.get("assistant"):
                exchanges.append(item)
        return exchanges[-count:]
