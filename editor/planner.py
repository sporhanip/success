"""Claude로 받아쓰기를 읽고 (1) 지울 군말 (2) 설명 그래픽(아이콘/카드)이 필요한 순간을 고릅니다."""
from __future__ import annotations

from . import ai
from .cutter import FILLERS, heuristic_fillers, norm
from .utils import log

PLAN_VERSION = 2

SYSTEM = """당신은 한국어 유튜브 영상의 보조 편집자입니다. 받아쓰기 단어 목록([번호]단어@시작초)을 받습니다.

할 일 1 - fillers: 지워도 뜻과 문장 흐름이 그대로인 군말의 번호.
- 대상: "어", "음", "으", "엄", "흠" 같은 망설임 소리, 그리고 머뭇거릴 때만 나오는 "그", "저", "뭐"(바로 뒤에서 말을 다시 시작하는 경우).
- 뜻이 있는 단어는 절대 넣지 마세요. 예: "그 사람"의 "그", "저 이거"에서 지시하는 "저", 대답인 "네", 감탄 "아 그렇구나"의 "아".
- 확실하지 않으면 넣지 마세요. 이해를 해치지 않는 것이 가장 중요합니다.

할 일 2 - scenes: 시청자 이해를 돕는 설명 그래픽을 넣을 순간. 두 종류(kind)가 있습니다.
- "icon": 특정 앱/서비스/브랜드(예: 유튜브, 챗GPT, 텔레그램), 사물(돈, 시계, 폴더), 짧은 개념(경고, 체크)을
  말하는 순간. 화면 모서리에 투명 배경 스티커 하나가 2~4초 떠오릅니다. 말한 단어 1~3개 구간을 고르세요.
  대략 15~40초마다 1개, 같은 대상을 반복하지 마세요.
- "card": 과정/순서, 비교, 구조, 원인과 결과, 숫자/비율처럼 그림 한 장이 있어야 이해되는 설명.
  화면 가운데 카드로 4~7초 떠오릅니다. 화자가 그 내용을 설명하는 구간(3~8초)을 고르세요.
  대략 40~90초마다 1개. 억지로 넣지 마세요.
- 두 종류가 시간상 겹치지 않게 하세요. 마땅한 곳이 없으면 빈 배열.
- concept: 한국어로 짧게 무엇을 보여 주는지.
- visual: 그릴 내용을 영어로 구체적으로. icon이면 오브젝트 하나(브랜드면 어떤 로고 모양인지),
  card면 등장 요소, 배치, 화살표, 비유. 글자 없이도 이해되게 설계.
- labels: card에 넣을 한국어 라벨 0~3개(각 6글자 이하). icon은 항상 빈 배열."""

SCHEMA = {
    "type": "object",
    "properties": {
        "fillers": {"type": "array", "items": {"type": "integer"}},
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["icon", "card"]},
                    "start_word": {"type": "integer"},
                    "end_word": {"type": "integer"},
                    "concept": {"type": "string"},
                    "visual": {"type": "string"},
                    "labels": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["kind", "start_word", "end_word", "concept", "visual", "labels"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["fillers", "scenes"],
    "additionalProperties": False,
}


def make_plan(words: list[dict], use_ai: bool) -> dict:
    base = {"version": PLAN_VERSION}
    if not words:
        return {**base, "fillers": [], "scenes": [], "source": "empty"}
    if not use_ai:
        return {**base, "fillers": heuristic_fillers(words), "scenes": [], "source": "heuristic"}

    listing = " ".join(f"[{w['i']}]{w['w']}@{w['s']:.1f}" for w in words)
    log(f"Claude에게 군말/설명 그래픽 위치 분석 요청 (단어 {len(words)}개)")
    plan = ai.ask_json(SYSTEM, f"받아쓰기:\n{listing}", SCHEMA, effort="high", max_tokens=32000)

    n = len(words)
    allowed = FILLERS | {"그", "저", "뭐", "그거", "막"}
    fillers = [i for i in sorted({i for i in plan["fillers"] if 0 <= i < n}) if norm(words[i]["w"]) in allowed]

    scenes = []
    for sc in plan["scenes"]:
        a, b = sc["start_word"], sc["end_word"]
        if 0 <= a <= b < n:
            sc["labels"] = [] if sc["kind"] == "icon" else [l[:8] for l in sc["labels"][:3]]
            sc["position"] = "top-right" if sc["kind"] == "icon" else "center"
            sc["enabled"] = True
            scenes.append(sc)
    return {**base, "fillers": fillers, "scenes": scenes, "source": "claude"}


CAPTION_SYSTEM = """당신은 한국어 유튜브 예능 자막 작가입니다. 영상 속 설명 그래픽마다 그림 아래 붙일
'한 줄 해석'을 씁니다. 그림이 무엇을 뜻하는지 바로 이해되면서, 피식 웃게 만드는 위트가 있어야 합니다.
- 한국어 4~14글자, 한 줄. 문장부호는 ?, !, ~, … 정도만. 이모지와 해시태그는 쓰지 마세요.
- 화자가 실제로 한 말과 맥락에 맞게. 없는 사실을 지어내지 말고, 사람을 비하하거나 조롱하지 마세요.
- 말장난, 과장, 반전, 요즘 유행어 톤을 적당히. 예: "립밤은 국룰", "사우디 패션 = 넘사벽", "90% vs 5%, 실화?"
- 그래픽마다 서로 다른 표현을 쓰세요."""

CAPTION_SCHEMA = {
    "type": "object",
    "properties": {
        "captions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"index": {"type": "integer"}, "caption": {"type": "string"}},
                "required": ["index", "caption"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["captions"],
    "additionalProperties": False,
}


def make_captions(words: list[dict], scenes: list[dict], targets: list[int]) -> dict[int, str]:
    """설명 그래픽 번호 -> 위트 있는 한국어 한 줄 해석."""
    if not targets:
        return {}
    items = []
    for i in targets:
        sc = scenes[i]
        t0, t1 = words[sc["start_word"]]["s"] - 8, words[sc["end_word"]]["e"] + 4
        ctx = " ".join(w["w"] for w in words if t0 <= w["s"] <= t1)
        kind = "아이콘" if sc["kind"] == "icon" else "카드"
        labels = f" / 라벨: {', '.join(sc['labels'])}" if sc.get("labels") else ""
        items.append(f"[{i}] 종류: {kind} / 그림: {sc['concept']}{labels}\n    앞뒤 대사: {ctx}")
    log(f"Claude에게 그래픽 한 줄 해석 요청 ({len(targets)}개)")
    res = ai.ask_json(CAPTION_SYSTEM, "\n".join(items), CAPTION_SCHEMA, effort="medium")
    return {it["index"]: it["caption"].strip()[:20] for it in res["captions"] if it["index"] in targets}
