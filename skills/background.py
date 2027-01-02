"""오래 걸리는 일을 뒤에 맡겨 두는 스킬. 끝나면 루온이 먼저 알려 준다."""

from __future__ import annotations

import copy
import dataclasses
import itertools
import json
import re
import threading
from datetime import datetime

from assistant.skills import skill

MAX_RUNNING = 2
KEEP = 30  # 기록으로 남겨 두는 개수
QUESTION = "[확인 필요]"
PRIVATE_QUESTION = re.compile(r"비밀\s*번호|암호|인증\s*번호|비공개\s*주소|토큰|api.?key|API\s*키|password|secret|token|https?://|@|sk-[\w-]{8,}", re.I)

WORKER_NOTE = (
    "(사용자가 한 말이 아니라 프로그램이 보내는 알림입니다) 아래는 사용자가 뒤에서 해 두라고 맡긴 일입니다. "
    "시작하기 전에 목표와 필수 정보를 점검하세요. 비용, 공개 범위, 대상, 핵심 조건이 불분명하면 추측하지 마세요. "
    f"그 결정이 필요한 작업은 멈추고 최종 답변에 {QUESTION} 다음으로 사용자가 답할 질문 하나만 적으세요. "
    "비밀번호나 비공개 주소를 묻지 마세요. "
    "키보드·마우스 조작과 확인이 필요한 일(지우기, 보내기, 결제)은 할 수 없습니다. "
    "완료했다면 결과물은 문서나 발표 자료, 파일로 남기고, 마지막 답은 끝났을 때 소리 내어 읽어 줄 두세 문장으로 하세요. "
    "무엇을 만들었고 핵심이 무엇인지.\n\n맡긴 일: "
)

_ids = itertools.count(1)
_lock = threading.Lock()
JOBS: dict[int, dict] = {}


def _path(ctx):
    return ctx.config.data_path / "background.json"


def _jobs(ctx, *, for_save=False):
    """호출하는 쪽이 _lock을 잡는다. 다시 시작한 작업은 저장된 이전 상태보다 우선한다."""
    # Keep the last saved question until the resumed task has a result.
    now = [job for job in JOBS.values() if not for_save or job["state"] != "running"]
    seen = {(job["title"], job["started"]) for job in now}
    rows = now + [job for job in load_history(ctx) if (job["title"], job["started"]) not in seen]
    rows.sort(key=lambda job: job["started"], reverse=True)
    return rows


def _save(ctx) -> None:
    """다른 작업의 저장과 엇갈리지 않게 한 번에 바꾼다."""
    rows = _jobs(ctx, for_save=True)
    rows.sort(key=lambda j: (j["state"] == "waiting", j["started"]), reverse=True)
    saved = [{k: v for k, v in job.items() if k != "id"} for job in rows[:KEEP]]
    path = _path(ctx)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(path)


def load_history(ctx) -> list[dict]:
    try:
        rows = json.loads(_path(ctx).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)
            and all(isinstance(row.get(key), str) for key in ("title", "started", "state", "result"))
            and (row["state"] != "waiting" or isinstance(row.get("task"), str))]


def worker_context(ctx):
    """뒤에서 일할 때 쓰는 ctx. 타이머와 기억은 같이 쓰고, 키보드·마우스 조작은 꺼 둔다."""
    worker = copy.copy(ctx)
    worker.config = dataclasses.replace(ctx.config, pc_control=False)
    worker.make_worker = None
    worker.produced = []
    worker.confirm = lambda question: False
    return worker


def _launch(ctx, job, previous=None):
    # Capture the requester before the switchboard restores its local context.
    snapshot = copy.copy(ctx)
    threading.Thread(target=_work, args=(snapshot, job, previous), name=f"luon-job-{job['id']}", daemon=True).start()


def _work(ctx, job: dict, previous=None) -> None:
    restore = False
    try:
        brain = ctx.make_worker(worker_context(ctx))
        result = brain.ask(WORKER_NOTE + job["task"], log=False).strip()
        if result.startswith(QUESTION):
            state = "waiting"
            result = result.removeprefix(QUESTION).strip() or "필요한 조건을 더 알려 주실래요?"
            if len(result) > 180 or PRIVATE_QUESTION.search(result):
                result = "민감한 정보 없이 작업에 필요한 조건을 다시 알려 주실래요?"
            line = f"‘{job['title']}’ 작업을 잠시 멈췄어요. {result}"
        else:
            state = "done"
            line = f"맡기신 {job['title']} 끝났어요. {result}"
    except Exception as exc:  # noqa: BLE001 - 무엇이 잘못돼도 사용자에게는 알려야 한다
        state, result = "failed", type(exc).__name__
        line = f"맡기신 ‘{job['title']}’ 작업은 끝내지 못했어요. 다시 시켜 주시면 한 번 더 해 볼게요."
        if previous:
            restore = True
            state, result = "waiting", previous["result"]
            line = f"‘{job['title']}’ 작업을 이어가지 못했어요. 이전 질문을 남겨 뒀어요."
    with _lock:
        if restore:
            job["task"] = previous["task"]
        job.update(state=state, result=result)
        if state != "waiting":
            job["finished"] = datetime.now().isoformat(timespec="seconds")
        try:
            _save(ctx)
        except OSError:
            line += " 작업 기록은 저장하지 못했어요."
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
    title = str(title).strip() or "맡긴 일"
    with _lock:
        if any(j["title"] == title and j["state"] in {"waiting", "running"} for j in _jobs(ctx)):
            return "같은 제목으로 진행 중이거나 답변을 기다리는 일이 있어요. 작업 목록을 확인해 주세요."
        running = [job for job in JOBS.values() if job["state"] == "running"]
        if len(running) >= MAX_RUNNING:
            names = ", ".join(job["title"] for job in running)
            return f"이미 {len(running)}가지 일을 하고 있습니다({names}). 하나가 끝난 뒤에 맡겨 주세요."
        job = {
            "id": next(_ids),
            "title": title,
            "task": str(task),
            "state": "running",
            "started": datetime.now().isoformat(timespec="microseconds"),
            "result": "",
        }
        JOBS[job["id"]] = job
    _launch(ctx, job)
    if ctx.origin != "local":  # 끝났다는 말은 컴퓨터 스피커로만 나간다
        return (f"'{job['title']}' 작업을 뒤에서 시작했습니다. 끝나도 휴대폰으로는 먼저 알리지 못하니, "
                "나중에 '맡긴 일 어떻게 됐어?'라고 물어봐 달라고 한 문장으로 전하세요.")
    return f"'{job['title']}' 작업을 뒤에서 시작했습니다. 끝나면 먼저 알려 드린다고 한 문장으로 전하고 대화를 이어 가세요."


STATES = {"running": "하는 중", "waiting": "답변 대기", "done": "끝남", "failed": "실패", "cancelled": "취소됨"}


@skill(
    "cancel_waiting_task",
    "사용자가 답변 대기 중인 작업을 그만두라고 했을 때만 취소한다. 실행 중인 일에는 사용하지 않는다.",
    {"title": {"type": "string", "description": "답변 대기 중인 작업 제목"}},
    ["title"],
    confirm=lambda args: f"답변을 기다리는 ‘{args.get('title', '')}’ 작업을 취소할까요?",
)
def cancel_waiting_task(ctx, title):
    if ctx.make_worker is None:
        return "지금 방식에서는 대기 중인 작업을 취소할 수 없어요."
    with _lock:
        matches = [j for j in _jobs(ctx) if j["state"] == "waiting" and j["title"] == title]
        if len(matches) != 1:
            return "해당 제목으로 답변을 기다리는 작업을 하나로 확인할 수 없어요."
        job = matches[0]
        if "id" not in job:
            job["id"] = next(_ids)
            JOBS[job["id"]] = job
        old = job.copy()
        job.update(state="cancelled", result="", finished=datetime.now().isoformat(timespec="seconds"))
        try:
            _save(ctx)
        except OSError:
            JOBS[job["id"]] = old
            return "저장하지 못해서 작업을 대기 상태로 유지했어요."
    return f"‘{title}’ 작업을 취소했어요."


@skill(
    "resume_background_task",
    "사용자가 대기 중인 질문에 답하고 계속해 달라고 했을 때만 그 작업을 이어간다. 제목은 목록과 똑같이 적는다.",
    {
        "title": {"type": "string", "description": "답변 대기 중인 작업 제목"},
        "answer": {"type": "string", "description": "사용자가 직접 답한 내용"},
    },
    ["title", "answer"],
    confirm=lambda args: f"‘{args.get('title', '')}’ 작업을 이 답으로 이어갈까요?\n{args.get('answer', '')}",
)
def resume_background_task(ctx, title, answer):
    if ctx.make_worker is None:
        return "지금 방식에서는 뒤에 맡긴 일을 이어갈 수 없습니다."
    if not isinstance(answer, str) or not answer.strip():
        return "사용자의 답을 먼저 확인해 주세요."
    with _lock:
        matches = [j for j in _jobs(ctx) if j["state"] == "waiting" and j["title"] == title]
        if len(matches) != 1:
            return "답변 대기 중인 작업을 하나로 확인할 수 없어요. 작업 목록을 확인해 주세요."
        if sum(j["state"] == "running" for j in JOBS.values()) >= MAX_RUNNING:
            return "진행 중인 일이 하나 끝난 뒤에 이어 주세요."
        job = matches[0]
        if "id" not in job:
            job["id"] = next(_ids)
            JOBS[job["id"]] = job
        task = f"{job['task']}\n확인한 질문\n{job['result']}\n사용자의 답\n{answer.strip()}"
        if len(task) > 16000:
            return "대화가 길어졌어요. 필요한 조건만 요약해 새 제목으로 맡겨 주세요."
        previous = job.copy()
        job.update(task=task, state="running", result="")
    _launch(ctx, job, previous)
    return f"‘{title}’ 작업을 이어서 시작했어요."


@skill(
    "list_background_tasks",
    "뒤에 맡겨 둔 일들이 어떻게 되고 있는지, 끝난 일의 결과가 무엇이었는지 본다. "
    "'아까 시킨 거 어떻게 됐어?', '조사 결과 다시 말해 줘' 같은 말에 쓴다.",
)
def list_background_tasks(ctx):
    with _lock:
        rows = [job.copy() for job in _jobs(ctx)]
    if not rows:
        return "뒤에 맡겨 둔 일이 없습니다."
    rows.sort(key=lambda job: job["state"] != "waiting")
    lines = []
    for job in rows[:8]:
        line = f"- {job['title']} ({STATES.get(job['state'], job['state'])}, {job['started'][5:16].replace('T', ' ')} 시작)"
        if job["state"] != "running" and job.get("result"):
            line += f": {job['result']}"
        lines.append(line)
    return "\n".join(lines)
