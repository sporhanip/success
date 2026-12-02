# CLAUDE.md

Guidance for Claude Code working in this repository. The general agent guide is [agent.md](agent.md); read it too.

## What this is

A local YouTube video auto-editor for Korean talking/screen-recording videos (Windows, Python 3.12, CPU only).
Pipeline: transcribe → plan → cut → scenes → privacy → render. Each step caches its result in
`결과/<video>_작업/` and is skipped when its inputs have not changed.

## Commands

```powershell
.\.venv\Scripts\python.exe app.py --no-browser      # web app on http://127.0.0.1:7860
.\.venv\Scripts\python.exe main.py <video> [--only cut|scenes|privacy|render]
.\.venv\Scripts\python.exe -m py_compile app.py main.py editor\*.py   # quick syntax check
```

The user launches the app with `웹앱실행.bat` (web) or by dropping a file on `run.bat` (CLI).
For browser testing use the `editor-webapp` entry in `.claude/launch.json`.

## Rules for this project

- **The user is Korean and non-technical.** Reply in Korean, in plain words, and give step-by-step
  instructions (which file to double-click, which button to press). All user-facing text (UI, logs, README) is Korean.
- **`.bat` files must be CRLF and ASCII-only.** LF endings plus Korean text make `cmd.exe` misparse them and the
  window closes instantly. Write them with `[IO.File]::WriteAllText(..., [Text.Encoding]::ASCII)` and `\r\n`.
- **Never commit or print secrets or the user's media.** `.env` holds the API key; `uploads/` and `결과/` hold the
  user's videos and transcripts, which can contain personal information.
- **Paths contain Korean** (the Windows user folder and `결과/` are Korean). Read and write images with `editor.utils.imread`/`imwrite`
  (`cv2.imread` fails on non-ASCII paths); pass files to ffmpeg as argument lists, never through a shell string.
- **Write JSON with `editor.utils.save_json`.** It is atomic; the web app reads the same files from many threads.
- **OpenAI API (speech-to-text only):** `editor/stt_openai.py`, used when `OPENAI_API_KEY` is set
  (`whisper-1` for word timestamps, `gpt-4o-transcribe-diarize` for as-spoken lines + speakers); otherwise local faster-whisper.
- **Claude API:** model `claude-opus-5-5` through `editor/ai.py` only (server-side refusal fallback, structured output).
  `ai.check()` runs first; with no key or no credit, the pipeline falls back to no-AI mode instead of failing.
- Running the pipeline on a real video spends API credit and takes minutes; for quick tests use a short sample
  and `whisper_model: "small"`.

## Gotchas already hit

- faster-whisper's `av` decoder breaks with the installed PyAV, so audio is loaded from the WAV with `wave` + numpy.
- Keep `opencv-python-headless<5`.
- The Windows console is cp949; `editor/utils.py` reconfigures stdout/stderr to UTF-8 so emoji in logs do not crash.
- Edge headless renders the graphics. It needs `--user-data-dir` (temp) and
  `--default-background-color=00000000` for transparent PNGs.
