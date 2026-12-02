"""OpenAI API로 받아쓰기.

- 단어 단위 시간(컷 편집용): whisper-1, verbose_json + 단어/문장 시간.
- 말한 그대로의 문장 + 화자(자막용): gpt-4o-transcribe-diarize, diarized_json.
  한국어는 한국어로, 영어는 영어로 적고 누가 말했는지(A, B…)도 알려 줍니다.
키(OPENAI_API_KEY)가 없으면 이 모듈은 쓰지 않고 내 컴퓨터의 Whisper로 받아씁니다.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .utils import log, run

WORDS_MODEL = "whisper-1"
SPOKEN_MODEL = os.environ.get("OPENAI_STT_MODEL", "gpt-4o-transcribe-diarize")
CHUNK_SEC = 600  # 10분씩 나눠 보냄 (파일 하나 25MB 제한)

# 군말이 지워지지 않도록 주는 힌트 (컷 편집에서 "음", "어"를 찾으려면 남아 있어야 함)
VERBATIM_HINT = "음, 어, 그러니까 어... 음 이거는, 저, 그 뭐지, 어어 네. Um, uh, like, you know. 들리는 그대로 적습니다."

_client = None


def available() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY"))


def client():
    global _client
    if _client is None:
        from openai import OpenAI
        _client = OpenAI(timeout=600, max_retries=3)
    return _client


def check() -> str | None:
    """키 확인. 문제가 없으면 None, 있으면 이유."""
    import openai
    try:
        client().models.retrieve(WORDS_MODEL)
        return None
    except openai.AuthenticationError:
        return "OpenAI API 키가 올바르지 않습니다."
    except openai.APIConnectionError:
        return "인터넷 연결을 확인해 주세요."
    except openai.APIStatusError as e:
        return f"OpenAI API 오류 ({e.status_code}): {str(e.message)[:200]}"


def _chunks(wav: Path, tmp: Path, duration: float) -> list[tuple[float, Path]]:
    """오디오를 작은 mp3 조각으로 (시작초, 파일)."""
    out, start = [], 0.0
    while start < duration - 0.05:
        f = tmp / f"part_{len(out):03d}.mp3"
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", str(CHUNK_SEC), "-i", str(wav),
             "-ac", "1", "-ar", "16000", "-b:a", "64k", str(f)])
        out.append((start, f))
        start += CHUNK_SEC
    return out


def _get(obj, key, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def transcribe_words(wav: Path, duration: float, language: str | None = None) -> dict:
    """컷 편집용 단어 시간. local transcribe()와 같은 모양으로 돌려줍니다."""
    words, segs, lang = [], [], language or ""
    with tempfile.TemporaryDirectory() as tmp:
        for off, part in _chunks(wav, Path(tmp), duration):
            log(f"  OpenAI 받아쓰기 (단어 시간) {off:.0f}s~")
            kw = {"language": language} if language else {}
            with open(part, "rb") as fh:
                r = client().audio.transcriptions.create(
                    model=WORDS_MODEL, file=fh, response_format="verbose_json",
                    timestamp_granularities=["word", "segment"], prompt=VERBATIM_HINT, **kw)
            lang = lang or _get(r, "language", "")
            for s in _get(r, "segments") or []:
                segs.append({"s": round(off + _get(s, "start"), 3), "e": round(off + _get(s, "end"), 3),
                             "text": _get(s, "text", "").strip()})
            for w in _get(r, "words") or []:
                text = _get(w, "word", "").strip()
                if text:
                    words.append({"i": len(words), "w": text,
                                  "s": round(off + _get(w, "start"), 3), "e": round(off + _get(w, "end"), 3)})
    return {"language": lang, "duration": duration, "segments": segs, "words": words, "engine": "openai"}


def transcribe_spoken(wav: Path, duration: float) -> list[dict]:
    """말한 언어 그대로의 문장과 화자. [{s, e, text, speaker}]"""
    segs = []
    with tempfile.TemporaryDirectory() as tmp:
        for off, part in _chunks(wav, Path(tmp), duration):
            log(f"  OpenAI 받아쓰기 (말한 그대로 + 화자) {off:.0f}s~")
            with open(part, "rb") as fh:
                r = client().audio.transcriptions.create(
                    model=SPOKEN_MODEL, file=fh, response_format="diarized_json", chunking_strategy="auto")
            for s in _get(r, "segments") or []:
                text = _get(s, "text", "").strip()
                if text:
                    segs.append({"s": round(off + _get(s, "start"), 3), "e": round(off + _get(s, "end"), 3),
                                 "text": text, "speaker": str(_get(s, "speaker", "") or "")})
    return segs
