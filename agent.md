# agent.md

Guide for any coding agent working on this repository.

## Project

**영상 자동 편집기**: a local tool that does a first-pass edit of a Korean YouTube video.

1. **Cut**: removes silences and filler sounds ("어", "음") without cutting into speech.
2. **Explanation graphics**: Claude picks moments and draws SVG graphics, rendered to transparent PNGs.
   - `icon`: a transparent die-cut sticker that pops up in a corner for 2-4 s.
   - `card`: a centered card illustration shown for 4-7 s. It leaves the subtitle band and the facecam visible.
   - Style "Soft Neo-Brutal Doodle": ink outlines, hard offset shadows, pastel palette, grain.
3. **Privacy**: OCRs sampled frames (EasyOCR), classifies the text with regex + Claude, and pixelates matches.
4. **Render**: composites mosaics and graphics with animations and encodes the result with ffmpeg.

## Layout

| Path | Role |
|---|---|
| `app.py`, `web/index.html` | Flask web app (127.0.0.1:7860): upload, per-step buttons, review and toggle graphics/mosaics |
| `main.py` | Command-line entry point |
| `editor/pipeline.py` | `Project` class: each step, caching and invalidation, `state()` for the UI |
| `editor/transcribe.py` | Audio extraction, local faster-whisper word timestamps, silence detection |
| `editor/stt_openai.py` | OpenAI transcription (used when `OPENAI_API_KEY` is set) |
| `editor/subtitles.py` | Dialogue subtitles: Claude rewrites lines as short Korean MZ-style captions |
| `editor/planner.py` | Claude plan: filler word ids + graphic scenes (`PLAN_VERSION`) |
| `editor/cutter.py` | Keep-segment math, frame-snapped ffmpeg cut, `TimeMap`, SRT |
| `editor/illustrate.py` | Style prompts, SVG sanitizing, layout, Edge headless rendering |
| `editor/privacy.py` | Frame sampling, OCR, PII classification, region merging |
| `editor/render.py` | Frame compositor (mosaic, overlays, easing) piped to ffmpeg |
| `editor/ai.py` | The only place that calls the Claude API |
| `editor/utils.py` | Logging (with web listeners), ffprobe, atomic JSON, Korean-path-safe image I/O |

Runtime data that is never committed: `.venv/`, `.env`, `uploads/` (input videos), and `결과/`
(outputs plus per-video work folders with transcripts, plans and caches).

## Setup and run

```powershell
setup.bat                                  # creates .venv, installs requirements, creates .env
.\.venv\Scripts\python.exe app.py          # web app
.\.venv\Scripts\python.exe main.py video.mp4
```

Requires ffmpeg/ffprobe on PATH, Microsoft Edge (or Chrome) for rendering graphics, and `ANTHROPIC_API_KEY` in `.env`.

## Conventions

- User-facing text is Korean. Code comments may be Korean or English.
- Every step must work without the API: no key or no credit means heuristic fillers, no graphics,
  and regex-only privacy.
- When a step's inputs change, invalidate what depends on it:
  - Privacy regions store a `keep_hash` and are recomputed when the cut changes.
  - Scene images are keyed by content hash plus position plus size.
- Persist JSON only through `save_json` (atomic).
- `.bat` files: CRLF line endings, ASCII-only content.
- Test changes on a short sample with `whisper_model: "small"` before running a full video.
  Real runs cost API credit and take minutes.
