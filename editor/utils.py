"""공통 유틸리티: ffmpeg 호출, 로그, JSON 입출력, 이미지 입출력(한글 경로 대응)."""
from __future__ import annotations

import json
import os
import subprocess
import time
from fractions import Fraction
from pathlib import Path

import numpy as np

import sys

# 윈도우 콘솔(cp949)에서 이모지·특수문자 출력 때문에 멈추지 않도록
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

_T0 = time.time()
LISTENERS: list = []  # 웹앱이 진행 로그를 받아 가는 곳


def log(msg: str) -> None:
    elapsed = time.time() - _T0
    print(f"[{elapsed:7.1f}s] {msg}", flush=True)
    for fn in LISTENERS:
        fn(time.strftime("%H:%M:%S"), msg)


def run(cmd: list[str], capture: bool = False) -> subprocess.CompletedProcess:
    """ffmpeg 등 외부 명령 실행. 실패하면 stderr 끝부분을 보여 주고 예외."""
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-15:])
        raise RuntimeError(f"명령 실패: {' '.join(cmd[:3])} ...\n{tail}")
    return proc


def probe(path: Path) -> dict:
    """영상 정보(가로, 세로, fps, 길이, 오디오 유무)."""
    out = run([
        "ffprobe", "-v", "error", "-show_entries",
        "stream=codec_type,width,height,avg_frame_rate,r_frame_rate:stream_side_data=rotation:format=duration",
        "-of", "json", str(path),
    ]).stdout
    data = json.loads(out)
    video = next((s for s in data["streams"] if s.get("codec_type") == "video"), None)
    audio = any(s.get("codec_type") == "audio" for s in data["streams"])
    if video is None:
        raise RuntimeError("영상 스트림이 없습니다.")
    fps_str = video.get("avg_frame_rate") or video.get("r_frame_rate") or "30/1"
    try:
        fps = Fraction(fps_str)
        if fps <= 0 or fps > 240:
            raise ValueError
    except (ValueError, ZeroDivisionError):
        fps = Fraction(30, 1)
    # 너무 정밀한 분수(가변 프레임 영상)는 보기 좋은 값으로 정리
    fps = fps.limit_denominator(1001)
    w, h = int(video["width"]), int(video["height"])
    rotation = 0
    for sd in video.get("side_data_list", []) or []:
        if "rotation" in sd:
            rotation = int(sd["rotation"])
    if abs(rotation) in (90, 270):
        w, h = h, w
    return {
        "width": w,
        "height": h,
        "fps": fps,
        "duration": float(data["format"]["duration"]),
        "has_audio": audio,
    }


def save_json(path: Path, obj) -> None:
    """임시 파일에 쓴 뒤 바꿔 끼움 → 동시에 읽어도 반쯤 쓰인 파일을 보지 않음."""
    import os
    import threading
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    for _ in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # 윈도우: 다른 쪽이 읽는 중이면 잠깐 기다렸다 재시도
            time.sleep(0.05)
    os.replace(tmp, path)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def imread(path: Path):
    """한글 경로에서도 동작하는 이미지 읽기 (BGR)."""
    import cv2
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def imwrite(path: Path, img) -> None:
    import cv2
    ok, buf = cv2.imencode(path.suffix or ".png", img)
    if not ok:
        raise RuntimeError(f"이미지 저장 실패: {path}")
    buf.tofile(str(path))


# ---------- 하드웨어(GPU) 영상 인코딩 ----------
_GPU_ENCODER: str | None = None


def gpu_encoder() -> str:
    """쓸 수 있는 GPU H.264 인코더 이름(엔비디아 nvenc / 인텔 qsv / AMD amf). 없으면 ""(CPU).
    실제로 짧은 영상을 하나 만들어 보고 판단하며, 결과는 한 번만 확인합니다.
    환경 변수 EDITOR_GPU=off 이면 항상 CPU."""
    global _GPU_ENCODER
    if _GPU_ENCODER is None:
        _GPU_ENCODER = ""
        if os.environ.get("EDITOR_GPU", "auto").lower() not in ("off", "0", "cpu", "false"):
            for enc in ("h264_nvenc", "h264_qsv", "h264_amf"):
                r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=1280x720:d=0.3",
                                    "-c:v", enc, "-f", "null", "-"], capture_output=True)
                if r.returncode == 0:
                    _GPU_ENCODER = enc
                    break
        log(f"영상 인코딩: {_GPU_ENCODER + ' (GPU)' if _GPU_ENCODER else 'libx264 (CPU)'}")
    return _GPU_ENCODER


def video_encode_args(quality: int) -> list[str]:
    """H.264 인코딩 옵션. quality는 libx264 CRF 기준(작을수록 고화질, 16~23)."""
    enc = gpu_encoder()
    if enc == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", str(quality + 1), "-pix_fmt", "nv12"]
    if enc == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", str(quality + 1), "-b:v", "0",
                "-pix_fmt", "yuv420p"]
    if enc == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp",
                "-qp_i", str(quality), "-qp_p", str(quality + 2), "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "medium" if quality >= 18 else "veryfast", "-crf", str(quality),
            "-pix_fmt", "yuv420p"]
