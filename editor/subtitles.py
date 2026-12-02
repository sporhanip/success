"""대화 자막: 말한 그대로 받아쓴 문장(한국어·영어)을 Claude가 한국 MZ 말투의 짧은 한국어 자막으로 바꾸고,
화면 아래쪽에 붙일 투명 PNG로 굽습니다."""
from __future__ import annotations

import hashlib
import html
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import ai
from .illustrate import find_edge, render_png
from .utils import log

SUBS_VERSION = 2  # 2: 모든 대사를 MZ 말투로

SYSTEM = """당신은 한국 예능·숏폼 자막 작가입니다. 영상 받아쓰기 문장 목록([번호] 시작~끝초 (화자) 문장)을 받습니다.
한국어와 영어가 섞인 대화입니다. 모든 대사를 한국 MZ 말투의 한국어 자막으로 바꾸세요.
- 영어는 한국어로 옮기고, 한국어 대사도 MZ 말투로 다듬습니다. 뜻은 그대로.
- MZ 말투: 짧고 리듬감 있게, 요즘 유행하는 표현을 자연스럽게 (예: ~각, ~인 듯, 찐, 킹받네, 오히려 좋아,
  ㄹㅇ, 레전드, 국룰, 갓생, 폼 미쳤다, 그 잡채, ~하는 편, 맞다이). 매 줄마다 억지로 넣지 말고 적당히.
- 자막 하나는 한국어 22글자 이하. 긴 문장은 여러 자막으로 나누고, 시간은 그 문장 시간 안에서 말 순서대로 나눠 주세요.
- 말하지 않은 내용을 지어내지 마세요. 사람이나 성적 지향, 국가·문화를 비하하거나 조롱하지 마세요.
  민감한 이야기는 뜻을 중립적으로 옮기고, 재미는 말투로만 살리세요. 욕설은 쓰지 마세요.
- 이모지, 해시태그는 쓰지 마세요. 문장부호는 ?, !, ~, … 정도만.
- 받아쓰기가 깨진 문장(뜻을 알 수 없는 것)과 "음", "어" 같은 군말만 있는 문장은 건너뛰세요."""

SCHEMA = {
    "type": "object",
    "properties": {
        "cues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start": {"type": "number"},
                    "end": {"type": "number"},
                    "text": {"type": "string"},
                },
                "required": ["start", "end", "text"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["cues"],
    "additionalProperties": False,
}

STYLE = """<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Jua&display=block" rel="stylesheet">
<style>
html,body{margin:0;padding:0;background:transparent;overflow:hidden}
#stage{position:relative;width:{W}px;height:{H}px}
.sub{position:absolute;left:50%;bottom:{BOT}px;transform:translateX(-50%);max-width:{MAXW}px;text-align:center;
  font-family:Jua,'Malgun Gothic',sans-serif;font-size:{FS}px;line-height:1.2;color:#FFFFFF;
  -webkit-text-stroke:{ST}px #1F1F1F;paint-order:stroke fill;text-shadow:{SH}px {SH}px 0 #1F1F1F;
  word-break:keep-all}
</style></head><body><div id="stage"><div class="sub">{TEXT}</div></div></body></html>"""


def make_cues(segments: list[dict]) -> list[dict]:
    """[{s, e, text}] (원본 영상 시간) -> 해석 자막 [{start, end, text}]."""
    if not segments:
        return []
    listing = "\n".join(f"[{i}] {s['s']:.2f}~{s['e']:.2f} ({s.get('speaker') or '?'}) {s['text']}"
                        for i, s in enumerate(segments))
    log(f"Claude에게 대화를 MZ 말투 자막으로 바꿔 달라고 요청 (문장 {len(segments)}개)")
    res = ai.ask_json(SYSTEM, listing, SCHEMA, effort="medium", max_tokens=16000)
    cues = []
    for c in sorted(res["cues"], key=lambda c: c["start"]):
        text = c["text"].strip()
        if text and c["end"] > c["start"]:
            cues.append({"start": round(c["start"], 3), "end": round(c["end"], 3), "text": text[:40]})
    for a, b in zip(cues, cues[1:]):  # 겹치지 않게
        a["end"] = min(a["end"], b["start"])
    return [c for c in cues if c["end"] - c["start"] >= 0.3]


def build_html(text: str, w: int, h: int) -> str:
    unit = min(w, h) / 720
    return (STYLE.replace("{W}", str(w)).replace("{H}", str(h))
            .replace("{FS}", str(round(38 * unit))).replace("{ST}", str(max(2, round(7 * unit))))
            .replace("{SH}", str(max(2, round(4 * unit)))).replace("{BOT}", str(round(h * 0.07)))
            .replace("{MAXW}", str(round(w * 0.86))).replace("{TEXT}", html.escape(text)))


def make_sub_images(cues: list[dict], out_dir: Path, w: int, h: int, workers: int = 4) -> None:
    """각 자막에 image 를 채웁니다(제자리 수정)."""
    edge = find_edge()
    if edge is None:
        raise RuntimeError("Edge/Chrome을 찾지 못해 해석 자막을 만들 수 없습니다.")
    out_dir.mkdir(parents=True, exist_ok=True)

    def job(c):
        png = out_dir / f"sub_{hashlib.md5(c['text'].encode()).hexdigest()[:10]}_{w}x{h}.png"
        if not png.exists():
            render_png(build_html(c["text"], w, h), png, w, h, edge)
        c["image"] = str(png)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(job, cues))
