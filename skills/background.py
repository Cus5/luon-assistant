"""오래 걸리는 일을 뒤에 맡겨 두는 스킬. 끝나면 루온이 먼저 알려 준다."""

from __future__ import annotations

import copy
import dataclasses
import itertools
import json
import threading
from datetime import datetime

from assistant.skills import skill

MAX_RUNNING = 2
KEEP = 30  # 기록으로 남겨 두는 개수

WORKER_NOTE = (
    "(사용자가 한 말이 아니라 프로그램이 보내는 알림입니다) 아래는 사용자가 뒤에서 해 두라고 맡긴 일입니다. "
    "사용자는 지금 다른 일을 하고 있어 물어볼 수 없으니, 되묻지 말고 가장 그럴듯한 쪽으로 정해 끝까지 해내세요. "
    "키보드·마우스 조작과 확인이 필요한 일(지우기, 보내기, 결제)은 할 수 없습니다. "
    "결과물은 문서나 발표 자료, 파일로 남기고, 마지막 답은 끝났을 때 소리 내어 읽어 줄 두세 문장으로 하세요: "
    "무엇을 만들었고 핵심이 무엇인지.\n\n맡긴 일: "
)

_ids = itertools.count(1)
_lock = threading.Lock()
JOBS: dict[int, dict] = {}


def _path(ctx):
    return ctx.config.data_path / "background.json"


def _save(ctx) -> None:
    """끝난 일의 결과를 파일에 남긴다(껐다 켜도 결과를 다시 볼 수 있게)."""
    with _lock:
        done = [job for job in JOBS.values() if job["state"] != "running"]
    old = load_history(ctx)
    seen = {(job["title"], job["started"]) for job in done}
    rows = done + [job for job in old if (job["title"], job["started"]) not in seen]
    rows.sort(key=lambda job: job["started"], reverse=True)
    public = [{k: v for k, v in job.items() if k != "id"} for job in rows[:KEEP]]
    _path(ctx).write_text(json.dumps(public, ensure_ascii=False, indent=1), encoding="utf-8")


def load_history(ctx) -> list[dict]:
    try:
        rows = json.loads(_path(ctx).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return rows if isinstance(rows, list) else []


def worker_context(ctx):
    """뒤에서 일할 때 쓰는 ctx. 타이머와 기억은 같이 쓰고, 키보드·마우스 조작은 꺼 둔다."""
    worker = copy.copy(ctx)
    worker.config = dataclasses.replace(ctx.config, pc_control=False)
    worker.origin = "local"
    worker.produced = []
    worker.confirm = lambda question: False
    return worker


def _work(ctx, job: dict) -> None:
    try:
        brain = ctx.make_worker(worker_context(ctx))
        job["result"] = brain.ask(WORKER_NOTE + job["task"], log=False)
        job["state"] = "done"
        line = f"맡기신 {job['title']} 끝났어요. {job['result']}"
    except Exception as exc:  # noqa: BLE001 - 무엇이 잘못돼도 사용자에게는 알려야 한다
        job["state"] = "failed"
        job["result"] = f"{type(exc).__name__}: {exc}"
        line = f"맡기신 {job['title']}은 끝내지 못했어요. 다시 시켜 주시면 한 번 더 해 볼게요."
    job["finished"] = datetime.now().isoformat(timespec="seconds")
    _save(ctx)
    ctx.timers.announcements.put(line)


@skill(
    "start_background_task",
    "오래 걸리는 일을 뒤에 맡겨 두고 바로 대화로 돌아온다. 끝나면 루온이 먼저 말로 알려 준다. "
    "긴 조사, 보고서나 발표 자료 만들기, 여러 파일을 읽고 정리하기처럼 몇 분씩 걸리는 일을 "
    "사용자가 '해 놓아', '맡길게', '끝나면 알려 줘'라고 할 때 쓴다. 바로 답할 수 있는 일에는 쓰지 않는다. "
    "뒤에서 일하는 쪽은 지금 대화를 모르니, task에 무엇을 어떤 결과물로 만들지 빠짐없이 적는다.",
    {
        "title": {"type": "string", "description": "끝났을 때 부를 짧은 이름 (예: 카페 시장 조사)"},
        "task": {"type": "string", "description": "할 일의 자세한 설명. 주제, 범위, 원하는 결과물(문서, 발표 자료 등)을 모두 적는다"},
    },
    ["title", "task"],
)
def start_background_task(ctx, title, task):
    if ctx.make_worker is None:
        return "지금 방식(오프라인)에서는 일을 뒤에 맡겨 둘 수 없습니다. 지금 바로 해 주세요."
    with _lock:
        running = [job for job in JOBS.values() if job["state"] == "running"]
        if len(running) >= MAX_RUNNING:
            names = ", ".join(job["title"] for job in running)
            return f"이미 {len(running)}가지 일을 하고 있습니다({names}). 하나가 끝난 뒤에 맡겨 주세요."
        job = {
            "id": next(_ids),
            "title": str(title).strip() or "맡긴 일",
            "task": str(task),
            "state": "running",
            "started": datetime.now().isoformat(timespec="seconds"),
            "result": "",
        }
        JOBS[job["id"]] = job
    threading.Thread(target=_work, args=(ctx, job), name=f"luon-job-{job['id']}", daemon=True).start()
    return f"'{job['title']}'을 뒤에서 시작했습니다. 끝나면 먼저 알려 드린다고 한 문장으로 전하고 대화를 이어 가세요."


STATES = {"running": "하는 중", "done": "끝남", "failed": "실패"}


@skill(
    "list_background_tasks",
    "뒤에 맡겨 둔 일들이 어떻게 되고 있는지, 끝난 일의 결과가 무엇이었는지 본다. "
    "'아까 시킨 거 어떻게 됐어?', '조사 결과 다시 말해 줘' 같은 말에 쓴다.",
)
def list_background_tasks(ctx):
    with _lock:
        now = list(JOBS.values())
    seen = {(job["title"], job["started"]) for job in now}
    rows = now + [job for job in load_history(ctx) if (job["title"], job["started"]) not in seen]
    if not rows:
        return "뒤에 맡겨 둔 일이 없습니다."
    rows.sort(key=lambda job: job["started"], reverse=True)
    lines = []
    for job in rows[:8]:
        line = f"- {job['title']} ({STATES.get(job['state'], job['state'])}, {job['started'][5:16].replace('T', ' ')} 시작)"
        if job["state"] != "running" and job.get("result"):
            line += f": {job['result']}"
        lines.append(line)
    return "\n".join(lines)
