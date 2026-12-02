"""유튜브 영상 자동 1차 편집기 (명령줄 버전). 웹 화면은 app.py / 웹앱실행.bat 을 쓰세요.

사용법:  python main.py 영상.mp4 [--only cut|scenes|subs|privacy|render] [옵션]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

from editor.pipeline import Project  # noqa: E402
from editor.utils import log  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="유튜브 영상 자동 1차 편집기")
    ap.add_argument("video", type=Path)
    ap.add_argument("--out-dir", type=Path, default=ROOT / "결과")
    ap.add_argument("--only", choices=["cut", "scenes", "subs", "privacy", "render"], help="이 기능만 실행")
    ap.add_argument("--whisper-model", help="small / medium / large-v3-turbo / large-v3")
    ap.add_argument("--min-silence", type=float, help="이 길이(초) 이상 무음만 자름")
    ap.add_argument("--no-scenes", action="store_true", help="설명 그래픽 넣지 않기")
    ap.add_argument("--no-privacy", action="store_true", help="개인정보 모자이크 하지 않기")
    ap.add_argument("--no-fillers", action="store_true", help="군말 자르지 않기")
    ap.add_argument("--no-silence", action="store_true", help="무음 자르지 않기")
    args = ap.parse_args()

    if not args.video.exists():
        print(f"파일이 없습니다: {args.video}")
        return 1
    opts = {}
    if args.whisper_model:
        opts["whisper_model"] = args.whisper_model
    if args.min_silence is not None:
        opts["min_silence"] = args.min_silence
    for flag, key in (("no_scenes", "scenes"), ("no_privacy", "privacy"),
                      ("no_fillers", "cut_fillers"), ("no_silence", "cut_silence")):
        if getattr(args, flag):
            opts[key] = False
    proj = Project(args.video, args.out_dir, opts)
    log(f"입력: {proj.video.name}  {proj.info['width']}x{proj.info['height']}  {proj.info['duration']:.1f}s")
    proj.run(args.only or "all")
    return 0


if __name__ == "__main__":
    sys.exit(main())
