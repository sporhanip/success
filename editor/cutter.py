"""컷 편집: 무음/군말 구간을 계산하고 ffmpeg로 잘라 붙입니다.

이해를 해치지 않도록:
  - 말소리(군말이 아닌 단어) 위는 절대 자르지 않습니다.
  - 무음은 통째로 없애지 않고 앞뒤에 여유(pad)를 남겨 자연스러운 숨 고르기를 유지합니다.
"""
from __future__ import annotations

import math
import re
from bisect import bisect_right
from fractions import Fraction
from pathlib import Path

from .utils import run

FILLERS = {"어", "음", "으음", "음음", "어어", "으", "엄", "흠", "어음", "으으", "음음음", "어어어", "그으", "저어", "에", "에에"}
_PUNCT = re.compile(r"[\s,.?!…~\-·]+")


def norm(word: str) -> str:
    return _PUNCT.sub("", word)


def heuristic_fillers(words: list[dict]) -> list[int]:
    """AI 없이 쓸 때: 단독 군말만 고릅니다."""
    return [w["i"] for w in words if norm(w["w"]) in FILLERS]


def _merge(intervals: list[tuple[float, float]], gap: float = 0.0) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for a, b in sorted(intervals):
        if b <= a:
            continue
        if out and a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _subtract(cuts, protect):
    """cuts에서 protect 구간을 뺍니다."""
    result = []
    for a, b in cuts:
        pieces = [(a, b)]
        for pa, pb in protect:
            nxt = []
            for x, y in pieces:
                if pb <= x or pa >= y:
                    nxt.append((x, y))
                else:
                    if pa > x:
                        nxt.append((x, pa))
                    if pb < y:
                        nxt.append((pb, y))
            pieces = nxt
        result.extend(pieces)
    return result


def compute_keep_segments(duration, silences, words, filler_ids, fps: Fraction,
                          pad=0.15, min_silence=0.6, min_keep=0.12):
    filler_set = set(filler_ids)
    cuts = []
    # 1) 무음: 앞뒤 pad만큼 남기고 가운데만 자름
    for s, e in silences:
        e = min(e, duration)
        if e - s >= min_silence:
            a = s + pad if s > 0.01 else 0.0                  # 영상 맨 앞 무음은 통째로
            b = e - pad if e < duration - 0.01 else duration  # 영상 맨 끝 무음도 통째로
            if b > a:
                cuts.append((a, b))
    # 실제 말(군말 아닌 단어)은 보호
    protect = [(w["s"] - 0.04, w["e"] + 0.04) for w in words if w["i"] not in filler_set]
    cuts = _subtract(cuts, protect)
    # 2) 군말: 앞뒤 단어와 겹치지 않는 범위만
    for i in filler_ids:
        w = words[i]
        prev_end = words[i - 1]["e"] if i > 0 else 0.0
        next_start = words[i + 1]["s"] if i + 1 < len(words) else duration
        a = max(w["s"] - 0.03, prev_end + 0.02)
        b = min(w["e"] + 0.05, next_start - 0.02)
        if b - a > 0.08:
            cuts.append((a, b))
    cuts = _merge(cuts, gap=0.05)

    # 프레임 단위로 맞춤 (영상/음성 싱크가 누적해서 밀리지 않도록)
    f = float(fps)
    snap = lambda t: round(t * f) / f
    keep, cursor = [], 0.0
    for a, b in cuts:
        if a > cursor:
            keep.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < duration:
        keep.append((cursor, duration))
    snapped = []
    for a, b in keep:
        a, b = snap(a), snap(b)
        if b - a >= min_keep:
            snapped.append((round(a, 6), round(b, 6)))
    return _merge(snapped)


class TimeMap:
    """원본 시간 -> 편집본 시간 변환."""

    def __init__(self, keep):
        self.keep = keep
        self.starts = [a for a, _ in keep]
        self.offsets, acc = [], 0.0
        for a, b in keep:
            self.offsets.append(acc)
            acc += b - a
        self.total = acc

    def __call__(self, t: float) -> float:
        k = bisect_right(self.starts, t) - 1
        if k < 0:
            return 0.0
        a, b = self.keep[k]
        return self.offsets[k] + (min(t, b) - a)

    def is_kept(self, t: float) -> bool:
        k = bisect_right(self.starts, t) - 1
        return k >= 0 and t <= self.keep[k][1]


def apply_cuts(src: Path, dst: Path, keep, fps: Fraction, has_audio: bool, work: Path) -> None:
    half = 0.5 / float(fps)
    vexpr = "+".join(f"between(t,{a - half:.6f},{b - half:.6f})" for a, b in keep)
    aexpr = "+".join(f"between(t,{a:.6f},{b:.6f})" for a, b in keep)
    graph = (
        f"[0:v]setpts=PTS-STARTPTS,fps={fps.numerator}/{fps.denominator},"
        f"select='{vexpr}',setpts=N/FRAME_RATE/TB[v]"
    )
    if has_audio:
        # 오디오 프레임을 1ms(48샘플) 단위로 쪼개서 고르므로 구간이 많아도 싱크가 밀리지 않음
        graph += (f";[0:a]asetpts=PTS-STARTPTS,aresample=48000,asetnsamples=n=48:p=0,"
                  f"aselect='{aexpr}',asetpts=N/SR/TB[a]")
    script = work / "cut_filter.txt"
    script.write_text(graph, encoding="utf-8")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-filter_complex_script", str(script),
           "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p"]
    if has_audio:
        cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    cmd += [str(dst)]
    run(cmd)


def write_srt(words, filler_ids, tmap: TimeMap, path: Path, max_chars=28, max_gap=0.8) -> None:
    """편집본 기준 자막 파일(덤)."""
    fillers = set(filler_ids)
    kept = [w for w in words if w["i"] not in fillers and tmap.is_kept((w["s"] + w["e"]) / 2)]
    lines, cur = [], []
    for w in kept:
        if cur and (len(" ".join(x["w"] for x in cur + [w])) > max_chars or w["s"] - cur[-1]["e"] > max_gap):
            lines.append(cur)
            cur = []
        cur.append(w)
    if cur:
        lines.append(cur)

    def ts(t):
        ms = int(round(t * 1000))
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    out = []
    for n, line in enumerate(lines, 1):
        s, e = tmap(line[0]["s"]), tmap(line[-1]["e"])
        if e - s < 0.3:
            e = s + 0.3
        out.append(f"{n}\n{ts(s)} --> {ts(e)}\n{' '.join(w['w'] for w in line)}\n")
    path.write_text("\n".join(out), encoding="utf-8")
