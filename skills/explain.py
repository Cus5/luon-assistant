"""설명 화면 스킬: 무엇인지, 왜 그런지, 어떻게 하는지를 말로 길게 풀지 않고 보기 좋게 정리해 화면에 띄운다."""

from assistant import explain
from assistant.skills import skill

TEXT = {"type": "string"}


@skill(
    "show_explanation",
    "사용자가 무엇인지, 왜 그런지, 무엇이 다른지, 어떻게 하는지를 물었고 답이 두 문장을 넘을 때 쓴다. "
    "말로 길게 설명하는 대신 한 줄 답, 핵심 몇 가지, 숫자, 비교표, 헷갈리기 쉬운 점을 화면에 정리해 띄운다. "
    "하는 법을 물으면 kind를 howto로 하고 points에 순서를 적는다. 확실하지 않은 사실은 먼저 검색으로 확인하고, "
    "모르는 칸은 지어내지 말고 뺀다. 띄운 뒤 말로는 summary의 한두 문장만 전한다. "
    "시각, 날씨, 한두 문장으로 끝나는 답에는 쓰지 않는다. 오래 남길 긴 문서는 write_report를 쓴다.",
    {
        "kind": {"type": "string", "enum": ["explain", "howto"], "description": "explain: 무엇인지·왜·차이. howto: 하는 법, 순서"},
        "topic": {"type": "string", "description": "분류 한두 낱말. 예: 우주, 윈도우, 경제"},
        "question": {"type": "string", "description": "사용자가 물은 말을 짧게. 예: 블랙홀이 뭐야?"},
        "headline": {"type": "string", "description": "물음에 대한 한 줄 답. 25자 안팎의 쉬운 말. 예: 블랙홀은 빛도 빠져나오지 못하는 곳이에요"},
        "summary": {"type": "string", "description": "소리 내어 읽을 한두 문장. 기호 없이 쉬운 말로"},
        "points": {
            "type": "array",
            "description": "explain이면 핵심 세 가지 안팎(다섯 개까지), howto면 순서대로 일곱 단계까지",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "짧은 이름이나 그 단계에서 할 일. 예: 사건의 지평선 / 녹화할 창을 한 번 누르세요"},
                    "text": {"type": "string", "description": "한두 문장 설명"},
                    "strong": {"type": "string", "description": "text 안에서 밝게 보일 한 구절. text에 있는 글자 그대로"},
                    "keys": {"type": "array", "items": TEXT, "description": "howto에서 함께 누를 키. 예: Win, Alt, R"},
                },
                "required": ["title"],
            },
        },
        "points_title": {"type": "string", "description": "points 위에 적을 제목. 비우면 '핵심 세 가지'나 '순서대로'가 된다"},
        "numbers": {
            "type": "array",
            "description": "explain에서 크게 보여 줄 숫자 세 개까지. 확실한 것만",
            "items": {
                "type": "object",
                "properties": {
                    "value": {"type": "string", "description": "숫자. 예: 30만, 약 400만, 2019"},
                    "unit": {"type": "string", "description": "단위. 예: km/s, 배, 년"},
                    "text": {"type": "string", "description": "그 숫자가 무엇인지 한 문장"},
                },
                "required": ["value", "text"],
            },
        },
        "table": {
            "type": "object",
            "description": "explain에서 둘이나 셋을 견줄 때의 비교표",
            "properties": {
                "title": {"type": "string", "description": "표 제목. 예: 두 종류"},
                "columns": {"type": "array", "items": TEXT, "description": "견줄 대상 이름. 세 개까지"},
                "rows": {
                    "type": "array",
                    "description": "다섯 줄까지",
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {"type": "string", "description": "줄 이름. 예: 질량"},
                            "cells": {"type": "array", "items": TEXT, "description": "columns 순서대로 짧게"},
                        },
                        "required": ["label", "cells"],
                    },
                },
            },
            "required": ["columns", "rows"],
        },
        "notes_title": {"type": "string", "description": "notes 위에 적을 제목. 예: 자주 헷갈리는 것, 막힐 때"},
        "notes": {
            "type": "array",
            "description": "네 개까지. explain이면 label에 오해·사실·주의 같은 짧은 이름표를, howto면 label에 막히는 상황을 적는다",
            "items": {
                "type": "object",
                "properties": {"label": TEXT, "text": TEXT},
                "required": ["text"],
            },
        },
    },
    ["headline", "summary", "points"],
)
def show_explanation(ctx, headline="", summary="", points=None, kind="explain", topic="", question="", points_title="",
                     numbers=None, table=None, notes_title="", notes=None):
    item = explain.build(kind, headline, summary, points, topic, question, points_title, numbers, table, notes_title, notes)
    shown = item is not None and explain.BOARD.attached and getattr(ctx, "origin", "local") == "local"
    if shown:
        explain.BOARD.post("show", item)
    return explain.report(item, shown)
