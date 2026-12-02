"""화면 속 개인정보 찾기: 일정 간격으로 프레임을 뽑아 글자 인식(EasyOCR) →
정규식 + Claude 판단으로 개인정보인 글자 영역을 골라 모자이크할 구간을 만듭니다."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import numpy as np

from . import ai
from .utils import log

PATTERNS = {
    "전화번호": re.compile(r"(01[016789]|0\d{1,2})[-.)]?\d{3,4}[-.]?\d{4}"),
    "주민등록번호": re.compile(r"\d{6}-?[1-4]\d{6}"),
    "이메일": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "카드번호": re.compile(r"\d{4}-?\d{4}-?\d{4}-?\d{4}"),
    "계좌번호": re.compile(r"\d{2,6}-\d{2,6}-\d{2,8}(-\d{1,3})?"),
    "차량번호": re.compile(r"\d{2,3}(?!동)[가-힣]\d{4}"),
    # 시/도/구/군이 앞에 있는 도로명 주소, 또는 "101동 1203호". ("오후 5:30"을 OCR이 "오로5.30"으로 읽는 경우 제외)
    "주소": re.compile(r"[가-힣]{1,6}(시|도|구|군)[가-힣0-9]{0,12}?[가-힣]{1,8}(로|길)\d{1,4}(-\d{1,4})?|\d{1,4}동\d{1,5}호"),
}

# 날짜/시각처럼 보이면 개인정보 후보에서 뺌 (메신저·파일 탐색기 타임스탬프)
DATE_LIKE = re.compile(r"^\s*(\d{4}[-./]\d{1,2}[-./]\d{1,2})?\s*(오전|오후|오로|오루|AM|PM)?\s*\d{1,2}[:.]\d{2}\s*$", re.I)


def regex_type(text: str) -> str | None:
    compact = re.sub(r"\s+", "", text)
    for name, pat in PATTERNS.items():
        m = pat.search(compact)
        if not m:
            continue
        if name == "계좌번호" and sum(c.isdigit() for c in m.group(0)) < 10:
            continue  # 날짜(2024-01-15) 같은 것 제외
        return name
    return None


CLASSIFY_SYSTEM = """영상 화면에서 글자 인식(OCR)으로 읽은 문자열 목록을 받습니다.
유튜브에 그대로 나가면 안 되는 '개인정보'인 항목의 번호를 고르세요.
개인정보: 일반인의 실명(이름표, 메신저 대화 상대, 택배 송장 이름 등), 전화번호, 집/회사 주소, 이메일,
주민등록번호, 계좌·카드번호, 차량번호, 여권·면허 번호, 아이디/비밀번호, 생년월일+이름 조합, 송장번호.
개인정보가 아님: 회사·브랜드·가게 이름, 유명인 이름, 메뉴/버튼 같은 화면 문구, 일반 단어, 가격,
날짜·시각만 있는 것, 유튜브 채널 주소/채널 ID와 웹사이트·서비스 주소(예: chatgpt.com/c/...),
그리고 영상 자막 문장(화자가 말하는 내용을 옮긴 긴 문장, 화자 본인 이름 소개 포함).
OCR이라 글자가 조금 틀릴 수 있으니 형태로 판단하세요. 애매하면 개인정보로 봅니다(가리는 쪽이 안전)."""

CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"index": {"type": "integer"}, "type": {"type": "string"}},
                "required": ["index", "type"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}


def classify_texts(texts: list[str], use_ai: bool) -> dict[str, str]:
    """{문자열: 개인정보 종류}"""
    texts = [t for t in texts if not DATE_LIKE.match(t)]
    found = {t: k for t in texts if (k := regex_type(t))}
    rest = [t for t in texts if t not in found and len(re.sub(r"\W", "", t)) >= 2]
    if use_ai and rest:
        for start in range(0, len(rest), 400):
            chunk = rest[start:start + 400]
            listing = "\n".join(f"{i}: {t}" for i, t in enumerate(chunk))
            res = ai.ask_json(CLASSIFY_SYSTEM, listing, CLASSIFY_SCHEMA, effort="low")
            for it in res["items"]:
                if 0 <= it["index"] < len(chunk):
                    found[chunk[it["index"]]] = it["type"]
    return found


def _sample_frames(video: Path, interval: float, w: int, h: int, max_w: int = 1280):
    scale = min(1.0, max_w / w)
    sw, sh = int(w * scale) // 2 * 2, int(h * scale) // 2 * 2
    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"fps=1/{interval},scale={sw}:{sh}",
         "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        stdout=subprocess.PIPE,
    )
    size = sw * sh * 3
    n = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield n * interval, np.frombuffer(buf, np.uint8).reshape(sh, sw, 3), sw / w
            n += 1
    finally:
        proc.stdout.close()
        proc.wait()


def _iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union else 0


def find_pii_regions(video: Path, info: dict, interval: float, use_ai: bool, duration: float) -> list[dict]:
    import cv2
    import easyocr

    log("글자 인식 모델 불러오는 중 (처음 한 번은 다운로드합니다)")
    reader = easyocr.Reader(["ko", "en"], gpu=False, verbose=False)
    w, h = info["width"], info["height"]

    detections = []  # (t, text, box[x,y,w,h] in full-res)
    prev_small, prev_dets = None, []
    total = max(1, int(duration / interval))
    for k, (t, frame, scale) in enumerate(_sample_frames(video, interval, w, h)):
        small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (320, 180),
                           interpolation=cv2.INTER_AREA).astype(np.int16)
        # 작은 글자 하나만 새로 나타나도 잡히도록: 눈에 띄게 바뀐 픽셀이 0.05%만 있어도 다시 검사
        if prev_small is not None and (np.abs(small - prev_small) > 18).mean() < 0.0005:
            dets = prev_dets  # 화면이 거의 그대로면 이전 결과 재사용
        else:
            dets = []
            for pts, text, conf in reader.readtext(frame):
                if conf < 0.2:
                    continue
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                box = [min(xs) / scale, min(ys) / scale, (max(xs) - min(xs)) / scale, (max(ys) - min(ys)) / scale]
                dets.append((text, box))
            prev_small, prev_dets = small, dets
        detections.extend((t, text, box) for text, box in dets)
        if k % 20 == 0:
            log(f"  화면 글자 검사 {k}/{total}")

    texts = sorted({d[1] for d in detections})
    log(f"화면 속 글자 {len(texts)}종 중 개인정보 판별 중")
    pii = classify_texts(texts, use_ai)

    # 같은 위치에 연달아 나온 것은 하나의 구간으로 합침
    regions: list[dict] = []
    for t, text, box in sorted(detections, key=lambda d: d[0]):
        if text not in pii:
            continue
        pad = max(6, box[3] * 0.25)
        box = [box[0] - pad, box[1] - pad, box[2] + 2 * pad, box[3] + 2 * pad]
        start, end = max(0.0, t - interval), min(duration, t + interval)
        for r in regions:
            if r["end"] >= start - 0.01 and _iou(r["box"], box) > 0.3:
                x1, y1 = min(r["box"][0], box[0]), min(r["box"][1], box[1])
                x2 = max(r["box"][0] + r["box"][2], box[0] + box[2])
                y2 = max(r["box"][1] + r["box"][3], box[1] + box[3])
                r["box"], r["end"] = [x1, y1, x2 - x1, y2 - y1], max(r["end"], end)
                break
        else:
            regions.append({"start": start, "end": end, "box": box, "type": pii[text], "text": text})

    for r in regions:
        x, y, bw, bh = r["box"]
        x, y = max(0, int(x)), max(0, int(y))
        r["box"] = [x, y, int(min(w - x, bw)), int(min(h - y, bh))]
        r["start"], r["end"] = round(r["start"], 3), round(r["end"], 3)
    return [r for r in regions if r["box"][2] > 2 and r["box"][3] > 2]
