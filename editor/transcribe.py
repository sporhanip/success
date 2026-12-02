"""음성 추출, 단어 단위 받아쓰기(faster-whisper), 무음 구간 검출."""
from __future__ import annotations

import re
from pathlib import Path

from .utils import log, run

# Whisper는 "음", "어" 같은 군말을 지워 버리는 경향이 있어서,
# 군말이 그대로 적힌 문장을 힌트로 주면 받아쓰기에 더 잘 남습니다.
VERBATIM_HINT = "음, 어, 그러니까 어... 음 이거는, 저, 그 뭐지, 어어 네. 들리는 그대로 적습니다."


def extract_audio(video: Path, wav: Path) -> None:
    run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(wav)])


def transcribe(wav: Path, model_name: str, language: str = "ko") -> dict:
    from faster_whisper import WhisperModel

    log(f"받아쓰기 모델 불러오는 중: {model_name} (처음 한 번은 다운로드합니다)")
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    import wave

    import numpy as np
    with wave.open(str(wav), "rb") as f:  # 16kHz 모노 16비트 (extract_audio에서 만든 파일)
        audio = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32) / 32768.0
    segments, info = model.transcribe(
        audio,
        language=language,
        word_timestamps=True,
        initial_prompt=VERBATIM_HINT,
        condition_on_previous_text=False,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 300, "speech_pad_ms": 200},
    )
    words, segs = [], []
    for seg in segments:
        segs.append({"s": round(seg.start, 3), "e": round(seg.end, 3), "text": seg.text.strip()})
        for w in seg.words or []:
            text = w.word.strip()
            if not text:
                continue
            words.append({"i": len(words), "w": text, "s": round(w.start, 3), "e": round(w.end, 3)})
        log(f"  받아쓰기 {seg.end:6.1f}s / {info.duration:.1f}s")
    return {"language": info.language, "duration": info.duration, "segments": segs, "words": words}


def detect_silences(wav: Path, noise_db: float, min_dur: float) -> list[tuple[float, float]]:
    proc = run([
        "ffmpeg", "-v", "info", "-i", str(wav),
        "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}", "-f", "null", "-",
    ])
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", proc.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", proc.stderr)]
    silences = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else None
        if e is None:  # 파일 끝까지 무음
            e = float("inf")
        silences.append((max(0.0, s), e))
    return silences


def transcribe_spoken(wav: Path, model_name: str) -> list[dict]:
    """언어를 고정하지 않고 말한 그대로 받아씁니다(한국어는 한국어, 영어는 영어).
    영어 대화 해석 자막을 만들 때 씁니다. [{s, e, text}]"""
    from faster_whisper import WhisperModel

    import wave

    import numpy as np
    log(f"말한 언어 그대로 받아쓰기: {model_name}")
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    with wave.open(str(wav), "rb") as f:
        audio = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32) / 32768.0
    segments, info = model.transcribe(
        audio,
        multilingual=True,  # 문장마다 언어를 다시 판단
        condition_on_previous_text=False,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 300, "speech_pad_ms": 200},
    )
    segs = []
    for seg in segments:
        segs.append({"s": round(seg.start, 3), "e": round(seg.end, 3), "text": seg.text.strip()})
        log(f"  받아쓰기 {seg.end:6.1f}s / {info.duration:.1f}s")
    return segs
