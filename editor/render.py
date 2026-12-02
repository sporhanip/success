"""최종 합성: 컷 편집본 위에 모자이크와 설명 그래픽(투명 아이콘, 가운데 카드)을 입혀 인코딩합니다."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from .utils import log, run, video_encode_args

IN_DUR, OUT_DUR = 0.35, 0.25  # 등장/퇴장 애니메이션 길이(초)
CARD_DIM = 0.30               # 카드가 떠 있는 동안 뒤 영상을 어둡게 하는 정도


def pixelate(frame, box, block):
    import cv2
    x, y, w, h = box
    roi = frame[y:y + h, x:x + w]
    if roi.size == 0:
        return
    small = cv2.resize(roi, (max(1, w // block), max(1, h // block)), interpolation=cv2.INTER_AREA)
    frame[y:y + h, x:x + w] = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)


def _ease_out_back(p):
    c = 1.7
    return 1 + (c + 1) * (p - 1) ** 3 + c * (p - 1) ** 2


def _ease_out(p):
    return 1 - (1 - p) ** 3


class Overlay:
    """투명 PNG 하나. 실제로 그려진 부분만 잘라 두고 그 부분만 합성(빠름)."""

    def __init__(self, scene: dict):
        import cv2
        data = np.fromfile(scene["image"], np.uint8)
        rgba = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
        if rgba.shape[2] == 3:
            rgba = np.dstack([rgba, np.full(rgba.shape[:2], 255, np.uint8)])
        ys, xs = np.nonzero(rgba[:, :, 3] > 0)
        self.y0, self.y1, self.x0, self.x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        crop = rgba[self.y0:self.y1, self.x0:self.x1]
        self.rgb = crop[:, :, :3].astype(np.float32)
        self.alpha = crop[:, :, 3:4].astype(np.float32) / 255.0
        self.kind = scene["kind"]
        # 가운데 카드일 때만 뒤 영상을 살짝 어둡게 (모서리 카드는 그대로)
        self.dim = self.kind == "card" and scene.get("position", "center") == "center"
        self.start, self.end = scene["out_start"], scene["out_end"]

    def strength(self, t):
        d_in, d_out = (0.12, 0.12) if self.kind == "sub" else (IN_DUR, OUT_DUR)  # 자막은 짧게 페이드
        p_in = (t - self.start) / d_in
        p_out = (self.end - t) / d_out
        return max(0.0, min(1.0, p_in, p_out)), max(0.0, min(1.0, p_in))

    def draw(self, frame, t):
        import cv2
        a, p_in = self.strength(t)
        if a <= 0:
            return frame
        if self.kind == "card":
            if self.dim:
                frame = (frame.astype(np.float32) * (1 - CARD_DIM * a)).astype(np.uint8)
            scale = 0.92 + 0.08 * _ease_out(p_in)
        elif self.kind == "sub":
            scale = 1.0
        else:
            scale = 0.55 + 0.45 * _ease_out_back(p_in)  # 톡 튀어나오는 느낌
        rgb, alpha = self.rgb, self.alpha
        h, w = rgb.shape[:2]
        cx, cy = (self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2
        if abs(scale - 1) > 1e-3:
            nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
            rgb = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_LINEAR)
            alpha = cv2.resize(alpha, (nw, nh), interpolation=cv2.INTER_LINEAR)[:, :, None]
            w, h = nw, nh
        x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
        fh, fw = frame.shape[:2]
        sx0, sy0 = max(0, -x0), max(0, -y0)
        dx0, dy0 = max(0, x0), max(0, y0)
        dx1, dy1 = min(fw, x0 + w), min(fh, y0 + h)
        if dx1 <= dx0 or dy1 <= dy0:
            return frame
        region = frame[dy0:dy1, dx0:dx1].astype(np.float32)
        al = alpha[sy0:sy0 + dy1 - dy0, sx0:sx0 + dx1 - dx0] * a
        src = rgb[sy0:sy0 + dy1 - dy0, sx0:sx0 + dx1 - dx0]
        frame = frame.copy() if not frame.flags.writeable else frame
        frame[dy0:dy1, dx0:dx1] = (region * (1 - al) + src * al).astype(np.uint8)
        return frame


def render(cut_video: Path, out: Path, info: dict, scenes: list[dict], regions: list[dict],
           progress=None) -> None:
    w, h, fps = info["width"], info["height"], info["fps"]
    f = float(fps)
    block = max(8, w // 90)
    overlays = [Overlay(sc) for sc in scenes]

    reader = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", str(cut_video), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        stdout=subprocess.PIPE,
    )
    tmp_video = out.with_name(out.stem + "_noaudio.mp4")
    writer = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}",
         "-r", f"{fps.numerator}/{fps.denominator}", "-i", "-",
         *video_encode_args(19), str(tmp_video)],
        stdin=subprocess.PIPE,
    )
    size, n = w * h * 3, 0
    total = max(1.0, info["duration"])
    try:
        while True:
            buf = reader.stdout.read(size)
            if len(buf) < size:
                break
            t = n / f
            act_r = [r for r in regions if r["start"] <= t <= r["end"]]
            act_o = [ov for ov in overlays if ov.start <= t <= ov.end]
            if act_r or act_o:  # 바꿀 것이 있는 프레임만 복사해서 손봄
                frame = np.frombuffer(buf, np.uint8).reshape(h, w, 3).copy()
                for r in act_r:
                    pixelate(frame, r["box"], block)
                for ov in act_o:
                    frame = ov.draw(frame, t)
                writer.stdin.write(memoryview(np.ascontiguousarray(frame)))
            else:
                writer.stdin.write(buf)
            n += 1
            if n % int(f * 10) == 0:
                log(f"  최종 합성 {t:5.0f}s / {total:.0f}s")
                if progress:
                    progress(t / total)
    finally:
        reader.stdout.close()
        reader.wait()
        writer.stdin.close()
        writer.wait()
    if writer.returncode != 0:
        raise RuntimeError("최종 인코딩 실패")

    if info["has_audio"]:
        run(["ffmpeg", "-y", "-v", "error", "-i", str(tmp_video), "-i", str(cut_video),
             "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "copy",
             "-movflags", "+faststart", str(out)])
        tmp_video.unlink()
    else:
        tmp_video.replace(out)
