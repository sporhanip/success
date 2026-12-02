"""설명 그래픽 생성.

두 종류:
  - icon : 아이콘/로고 같은 오브젝트 하나. 배경이 투명한 스티커로 영상 위 모서리에 떠오름.
  - card : 과정/비교/구조를 설명하는 작은 일러스트. 배경 없이 투명한 스티커로 떠오름.
           위치: 가운데(기본) 또는 왼쪽 위/오른쪽 위(작게, 사람 얼굴을 가리지 않게).

스타일: "Soft Neo-Brutal Doodle" (2025~26 트렌드 조합)
  - 굵은 먹색 외곽선 + 딱 떨어지는 오프셋 그림자 (네오 브루탈리즘)
  - 밝은 파스텔 팔레트 + 은은한 그레인 질감
  - 흰 테두리로 오려 낸 스티커(다이컷) 아이콘
  - 별, 반짝이, 꼬불선 같은 손그림 낙서 포인트

Claude가 SVG를 그리고, Edge(헤드리스)가 투명 배경 PNG(영상과 같은 크기)로 굽습니다.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import ai
from .utils import log

INK = "#1F1F1F"
PALETTE = "lilac #C9B6FF, mint #A8E6CF, peach #FFB38A, butter #FFE07A, sky #8CC8FF, coral #FF7A7A"

COMMON_STYLE = f"""Art style - "Soft Neo-Brutal Doodle" (current 2025-26 illustration trend):
- Chunky ink outlines {INK}, stroke-width 6-9 (in a 1000-unit canvas), round caps and joins.
- Hard offset shadows: behind each main shape put a copy filled {INK}, shifted +10,+10. No blur, no gradients.
- Flat fills from this bright pastel palette only: {PALETTE}, plus white #FFFFFF and ink.
- Friendly rounded geometry, simple cute faces allowed on objects/characters (two dot eyes, small smile).
- A few small doodle accents (sparkles, 4-point stars, squiggles, motion lines) in ink - decorative, not cluttered.
- Slightly hand-drawn feel: you may wrap outlined groups in <g filter="url(#wobble)"> using exactly:
  <filter id="wobble"><feTurbulence type="fractalNoise" baseFrequency="0.03" numOctaves="2" seed="7"/><feDisplacementMap in="SourceGraphic" scale="3" xChannelSelector="R" yChannelSelector="G"/></filter>
Technical: no <script>, no <foreignObject>, no external images or fonts, no raster images.
Output only the SVG code, starting with <svg and ending with </svg>."""

ICON_GUIDE = f"""You draw ONE icon/logo-style object for a Korean YouTube video, shown as a sticker over the video.
Canvas: viewBox="0 0 1000 1000". TRANSPARENT background: do NOT draw any background rectangle.
The object fills about 80% of the canvas, centered, as one bold readable silhouette (it is shown small).
For a brand/app, draw a simplified recognizable logo-style icon in this style (main shape + brand colors allowed).
No text at all, unless the logo itself is a single letter.
{COMMON_STYLE}"""

CARD_GUIDE = f"""You draw ONE small explainer illustration for a Korean YouTube video, shown inside a rounded card
shown over the video. TRANSPARENT background: do NOT draw any background rectangle, panel or frame.
Every element gets a white die-cut sticker rim automatically, so draw solid, outlined shapes. Canvas: viewBox="0 0 {{vw}} {{vh}}".
- Explain the idea visually: objects, arrows (curved, ink, with simple heads), steps left-to-right, before/after.
- Keep it simple: 2-5 elements, big shapes, lots of breathing room, content within the central 90%.
- Text: only the given labels (Korean), each in a pill sticker (rounded rect filled white or butter, ink outline),
  font-family="Jua, 'Malgun Gothic', sans-serif", font-size 52-70, fill {INK}. No titles, no sentences.
{COMMON_STYLE}"""

HEAD = """<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Jua&display=block" rel="stylesheet">
<style>
html,body{margin:0;padding:0;background:transparent;overflow:hidden}
#stage{position:relative;width:{W}px;height:{H}px}
.card{position:absolute;box-sizing:border-box;background:#FFFBF2;border:{B}px solid #1F1F1F;
  border-radius:{R}px;box-shadow:{S}px {S}px 0 #1F1F1F;overflow:hidden}
.card svg{position:absolute;inset:0;width:100%;height:100%}
.grain{position:absolute;inset:0;opacity:.10;mix-blend-mode:multiply;pointer-events:none}
.icon{position:absolute;filter:url(#sticker)}
.icon svg{width:100%;height:100%;display:block}
.tcard{position:absolute;filter:url(#sticker)}
.cap{position:absolute;transform:translateX(-50%) rotate(-2deg);white-space:nowrap;
  font-family:Jua,'Malgun Gothic',sans-serif;color:#1F1F1F;background:#FFE36E;
  border:{B}px solid #1F1F1F;border-radius:999px;box-shadow:{S}px {S}px 0 #1F1F1F;line-height:1.15}
.tcard svg{width:100%;height:100%;display:block}
</style></head><body><div id="stage">
<svg width="0" height="0" style="position:absolute"><defs>
 <filter id="sticker" x="-25%" y="-25%" width="150%" height="150%">
  <feMorphology in="SourceAlpha" operator="dilate" radius="{D}" result="d"/>
  <feFlood flood-color="#FFFFFF"/><feComposite in2="d" operator="in" result="white"/>
  <feMorphology in="d" operator="dilate" radius="2" result="d2"/>
  <feFlood flood-color="#1F1F1F"/><feComposite in2="d2" operator="in" result="rim"/>
  <feOffset in="rim" dx="{SO}" dy="{SO}" result="shadow"/>
  <feMerge><feMergeNode in="shadow"/><feMergeNode in="rim"/><feMergeNode in="white"/><feMergeNode in="SourceGraphic"/></feMerge>
 </filter>
 <filter id="noise"><feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" stitchTiles="stitch"/>
  <feColorMatrix type="saturate" values="0"/></filter>
</defs></svg>
"""

POSITIONS = ["top-right", "top-left", "center"]


def layout(kind: str, w: int, h: int, position: str = "top-right") -> dict:
    """그래픽이 놓일 상자(x, y, w, h)와 SVG 캔버스 비율."""
    if kind == "icon":
        s = int(min(w, h) * 0.26)
        m_x, m_y = int(w * 0.05), int(h * 0.08)
        if position == "top-left":
            x = m_x
        elif position == "center":
            x = (w - s) // 2
        else:
            x = w - s - m_x
        y = m_y if position != "center" else int(h * 0.38 - s / 2)
        return {"x": x, "y": y, "w": s, "h": s, "vw": 1000, "vh": 1000}
    # card
    if position in ("top-left", "top-right") and w >= h:
        cw = int(w * 0.34)  # 작게 모서리에: 가운데 앉은 사람 얼굴을 가리지 않음
        ch = int(cw * 10 / 16)
        m_x, m_y = int(w * 0.04), int(h * 0.06)
        x = m_x if position == "top-left" else w - cw - m_x
        return {"x": x, "y": m_y, "w": cw, "h": ch, "vw": 1600, "vh": 1000}
    if w >= h:
        cw = int(w * 0.58)
        ch = int(cw * 10 / 16)
        if ch > h * 0.64:
            ch = int(h * 0.64)
            cw = int(ch * 16 / 10)
        cy = h * 0.43  # 아래쪽 자막 자리를 비워 두려고 살짝 위로
        vw, vh = 1600, 1000
    else:
        cw = int(w * 0.86)
        ch = cw
        cy = h * 0.40
        vw, vh = 1000, 1000
    return {"x": (w - cw) // 2, "y": int(max(h * 0.04, cy - ch / 2)), "w": cw, "h": ch, "vw": vw, "vh": vh}


def find_edge() -> str | None:
    for p in [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]:
        if os.path.exists(p):
            return p
    return shutil.which("msedge") or shutil.which("chrome")


def sanitize(svg: str) -> str:
    m = re.search(r"<svg[\s\S]*</svg>", svg)
    if not m:
        raise ValueError("SVG를 찾지 못했습니다.")
    svg = m.group(0)
    svg = re.sub(r"<script[\s\S]*?</script>", "", svg, flags=re.I)
    svg = re.sub(r"<foreignObject[\s\S]*?</foreignObject>", "", svg, flags=re.I)
    svg = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*')", "", svg, flags=re.I)
    svg = re.sub(r"(href\s*=\s*[\"'])(?:https?:|file:|data:)[^\"']*", r"\1#", svg, flags=re.I)
    # 바깥 크기 지정은 지우고 viewBox 기준으로 꽉 채움
    svg = re.sub(r"^<svg([^>]*?)\s(width|height)=\"[^\"]*\"", r"<svg\1", svg)
    svg = re.sub(r"^<svg([^>]*?)\s(width|height)=\"[^\"]*\"", r"<svg\1", svg)
    ET.fromstring(svg)  # 문법 검사
    return svg


def draw_svg(scene: dict, vw: int, vh: int) -> str:
    if scene["kind"] == "icon":
        system = ICON_GUIDE
        user = f"Object to draw: {scene['visual']}\n(Context in the video, Korean: {scene['concept']})"
    else:
        system = CARD_GUIDE.replace("{vw}", str(vw)).replace("{vh}", str(vh))
        labels = ", ".join(scene.get("labels") or []) or "(none - no text at all)"
        user = (f"Concept being explained (Korean): {scene['concept']}\n"
                f"What to draw: {scene['visual']}\nLabels to use: {labels}")
    last_err = None
    for _ in range(2):
        try:
            return sanitize(ai.ask_text(system, user, effort="medium", max_tokens=24000))
        except (ValueError, ET.ParseError) as e:
            last_err = e
    raise RuntimeError(f"SVG 생성 실패: {last_err}")


def build_html(kind: str, svg: str, w: int, h: int, box: dict, caption: str = "") -> str:
    unit = min(w, h) / 720
    head = (HEAD.replace("{W}", str(w)).replace("{H}", str(h))
            .replace("{B}", str(max(2, round(4 * unit)))).replace("{R}", str(round(28 * unit)))
            .replace("{S}", str(max(3, round(10 * unit))))
            .replace("{D}", str(max(3, round(box["w"] * (0.045 if kind == "icon" else 0.012)))))
            .replace("{SO}", str(max(3, round(6 * unit)))))
    style = f"left:{box['x']}px;top:{box['y']}px;width:{box['w']}px;height:{box['h']}px"
    if kind == "icon":
        body = f'<div class="icon" style="{style}">{svg}</div>'
    else:
        body = f'<div class="tcard" style="{style}">{svg}</div>'  # 흰 카드 배경 없이 투명
    if caption:  # 그림 아래 노란 말풍선 한 줄 (위트 있는 한국어 해석)
        fs = round(min(w, h) * (0.045 if kind == "icon" else 0.05))
        cx = box["x"] + box["w"] / 2
        cy = box["y"] + box["h"] + (fs * 0.2 if kind == "icon" else fs * 0.5)
        pad = f"{round(fs * 0.22)}px {round(fs * 0.6)}px"
        body += (f'<div class="cap" style="left:{cx:.0f}px;top:{cy:.0f}px;font-size:{fs}px;padding:{pad}">'
                 f'{html.escape(caption)}</div>'
                 f'<script>const c=document.querySelector(".cap"),r=c.getBoundingClientRect(),m={round(w * 0.015)};'
                 f'if(r.right>{w}-m)c.style.left=(parseFloat(c.style.left)-(r.right-{w}+m))+"px";'
                 f'if(r.left<m)c.style.left=(parseFloat(c.style.left)+(m-r.left))+"px";</script>')
    return head + body + "</div></body></html>"


def render_png(html: str, png: Path, w: int, h: int, edge: str) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:  # Edge가 늦게 파일을 놓는 경우
        page = Path(tmp) / "scene.html"
        page.write_text(html, encoding="utf-8")
        shot = Path(tmp) / "shot.png"
        subprocess.run([
            edge, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
            f"--user-data-dir={Path(tmp) / 'profile'}", "--force-device-scale-factor=1",
            "--default-background-color=00000000",
            f"--window-size={w},{h}", "--virtual-time-budget=5000",
            f"--screenshot={shot}", page.as_uri(),
        ], capture_output=True, timeout=120)
        if not shot.exists():
            raise RuntimeError("Edge로 그림을 굽지 못했습니다.")
        shutil.copyfile(shot, png)


def scene_key(sc: dict) -> str:
    return hashlib.md5(json.dumps([sc["kind"], sc["concept"], sc["visual"], sc.get("labels")],
                                  ensure_ascii=False).encode()).hexdigest()[:10]


def make_scene_images(scenes: list[dict], out_dir: Path, w: int, h: int, workers: int = 4) -> None:
    """각 장면에 svg/image/box 를 채웁니다(제자리 수정). 실패한 장면은 'error' 를 남깁니다."""
    edge = find_edge()
    if edge is None:
        raise RuntimeError("Edge/Chrome을 찾지 못해 설명 그래픽을 만들 수 없습니다.")
    out_dir.mkdir(parents=True, exist_ok=True)

    def job(sc):
        try:
            key = scene_key(sc)
            svg_path = out_dir / f"{key}.svg"
            pos = sc.get("position", "top-right" if sc["kind"] == "icon" else "center")
            box = layout(sc["kind"], w, h, pos)
            cap = (sc.get("caption") or "").strip()
            ck = "_c" + hashlib.md5(cap.encode()).hexdigest()[:6] if cap else ""
            png = out_dir / f"{key}_{pos if sc['kind'] == 'icon' else 'tcard-' + pos}{ck}_{w}x{h}.png"
            if not png.exists():
                if svg_path.exists():
                    svg = svg_path.read_text(encoding="utf-8")
                else:
                    svg = draw_svg(sc, box["vw"], box["vh"])
                    svg_path.write_text(svg, encoding="utf-8")
                render_png(build_html(sc["kind"], svg, w, h, box, cap), png, w, h, edge)
            sc.update(svg=str(svg_path), image=str(png), box=[box["x"], box["y"], box["w"], box["h"]])
            sc.pop("error", None)
            log(f"  그래픽 완료 [{'아이콘' if sc['kind'] == 'icon' else '카드'}] {sc['concept']}")
        except Exception as e:  # 한 장면 실패가 전체를 멈추지 않게
            sc["error"] = str(e)
            log(f"  그래픽 실패 ({sc['concept']}): {e}")

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(job, scenes))
