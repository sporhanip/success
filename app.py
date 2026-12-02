"""영상 자동 편집기 - 로컬 웹앱.  실행: 웹앱실행.bat  (브라우저에서 http://127.0.0.1:7860)"""
from __future__ import annotations

import os
import subprocess
import threading
import time
import traceback
import webbrowser
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, abort, jsonify, request, send_file, send_from_directory

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

from editor import utils  # noqa: E402
from editor.pipeline import Project  # noqa: E402

UPLOADS = ROOT / "uploads"
RESULTS = ROOT / "결과"
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
UPLOADS.mkdir(exist_ok=True)
RESULTS.mkdir(exist_ok=True)

app = Flask(__name__, static_folder=str(ROOT / "web"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 ** 3  # 20GB

JOB = {"running": False, "video": None, "action": None, "error": None, "progress": None,
       "started": None, "finished": None, "log": []}
LOCK = threading.Lock()
ACTION_NAMES = {"all": "한 번에 전부", "cut": "컷 편집", "scenes": "설명 그래픽 만들기",
                "privacy": "개인정보 찾기", "render": "최종 영상 만들기", "redraw": "그래픽 다시 그리기"}


def _on_log(ts, msg):
    JOB["log"].append(f"[{ts}] {msg}")
    del JOB["log"][:-400]


utils.LISTENERS.append(_on_log)


def video_path(name: str) -> Path:
    p = (UPLOADS / name).resolve()
    if p.parent != UPLOADS.resolve() or not p.exists():
        abort(404)
    return p


def project(name: str, options=None) -> Project:
    return Project(video_path(name), RESULTS, options)


@app.get("/")
def index():
    return send_from_directory(ROOT / "web", "index.html")


@app.get("/api/videos")
def videos():
    items = []
    for p in sorted(UPLOADS.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.suffix.lower() in VIDEO_EXT:
            done = (RESULTS / f"{p.stem}_편집본.mp4").exists()
            items.append({"name": p.name, "size_mb": round(p.stat().st_size / 1024 ** 2, 1), "done": done})
    return jsonify(items)


@app.post("/api/upload")
def upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="파일이 없습니다."), 400
    name = Path(f.filename).name
    if Path(name).suffix.lower() not in VIDEO_EXT:
        return jsonify(error="영상 파일(mp4, mov, mkv 등)만 올릴 수 있습니다."), 400
    f.save(UPLOADS / name)
    return jsonify(name=name)


@app.post("/api/run")
def run_action():
    data = request.get_json(force=True)
    name, action = data.get("video"), data.get("action")
    if action not in ACTION_NAMES:
        return jsonify(error="알 수 없는 기능"), 400
    video_path(name)
    with LOCK:
        if JOB["running"]:
            return jsonify(error="다른 작업이 진행 중입니다. 끝난 뒤 눌러 주세요."), 409
        JOB.update(running=True, video=name, action=action, error=None, progress=None,
                   started=time.time(), finished=None, log=[])

    def work():
        try:
            proj = project(name, data.get("options"))
            utils.log(f"▶ {ACTION_NAMES[action]} 시작: {name}")
            if action == "redraw":
                proj.cut()
                proj.scenes(force=True, only=int(data["index"]))
            else:
                proj.run(action, progress=lambda p: JOB.update(progress=p))
            utils.log(f"✔ {ACTION_NAMES[action]} 끝")
        except Exception as e:
            JOB["error"] = str(e)
            utils.log(f"✖ 오류: {e}")
            traceback.print_exc()
        finally:
            JOB.update(running=False, finished=time.time())

    threading.Thread(target=work, daemon=True).start()
    return jsonify(ok=True)


@app.get("/api/status")
def status():
    since = int(request.args.get("since", 0))
    return jsonify({k: v for k, v in JOB.items() if k != "log"} | {
        "log": JOB["log"][since:], "log_len": len(JOB["log"]),
        "action_name": ACTION_NAMES.get(JOB["action"], "")})


@app.get("/api/project/<name>")
def project_state(name):
    return jsonify(project(name).state())


@app.post("/api/project/<name>/scenes")
def update_scenes(name):
    proj = project(name)
    plan = proj.plan()
    for upd in request.get_json(force=True):
        sc = plan["scenes"][int(upd["index"])]
        if "enabled" in upd:
            sc["enabled"] = bool(upd["enabled"])
        if "caption" in upd and upd["caption"].strip() != sc.get("caption", ""):
            sc["caption"] = upd["caption"].strip()[:20]
            sc.pop("image", None)  # 한 줄이 바뀌면 다시 구움 (그림 자체는 재사용)
        if "position" in upd and upd["position"] != sc.get("position"):
            sc["position"] = upd["position"]
            sc.pop("image", None)  # 위치가 바뀌면 다시 구움 (그림 자체는 재사용)
    proj.save_plan(plan)
    return jsonify(ok=True)


@app.post("/api/project/<name>/regions")
def update_regions(name):
    proj = project(name)
    regions = proj.regions()
    for upd in request.get_json(force=True):
        regions[int(upd["index"])]["enabled"] = bool(upd["enabled"])
    proj.save_regions(regions)
    return jsonify(ok=True)


@app.get("/api/project/<name>/region/<int:i>/thumb")
def region_thumb(name, i):
    proj = project(name)
    r = proj.regions()[i]
    thumb = proj.p(f"thumbs/region_{i}_{r['start']}.jpg")
    if not thumb.exists():
        thumb.parent.mkdir(exist_ok=True)
        x, y, w, h = r["box"]
        fw, fh = proj.info["width"], proj.info["height"]  # 컷 편집본도 원본과 같은 크기
        mx, my = max(40, w // 2), max(30, h)
        cx0, cy0 = max(0, x - mx), max(0, y - my)
        cx1, cy1 = min(fw, x + w + mx), min(fh, y + h + my)
        t = min(r["start"] + 0.5, max(0.0, r["end"] - 0.1))
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(proj.p("cut.mp4")),
                        "-frames:v", "1", "-vf",
                        f"crop={cx1 - cx0}:{cy1 - cy0}:{cx0}:{cy0},"
                        f"drawbox=x={x - cx0}:y={y - cy0}:w={w}:h={h}:color=red@0.9:t=3",
                        str(thumb)], capture_output=True)
    if not thumb.exists():
        abort(404)
    return send_file(thumb, max_age=0)


@app.get("/files/<name>/<kind>")
def files(name, kind):
    proj = project(name)
    if kind == "output":
        path = proj.output
    elif kind == "cut":
        path = proj.p("cut.mp4")
    elif kind == "original":
        path = proj.video
    elif kind == "srt":
        path = proj.output.with_suffix(".srt")
    else:
        abort(404)
    if not path.exists():
        abort(404)
    return send_file(path, conditional=True, download_name=path.name,
                     as_attachment=request.args.get("download") == "1", max_age=0)


@app.get("/files/<name>/scene/<img>")
def scene_image(name, img):
    proj = project(name)
    folder = (proj.work / "scenes").resolve()
    p = (folder / img).resolve()
    if p.parent != folder or not p.exists():
        abort(404)
    return send_file(p, max_age=0)


@app.post("/api/open-folder")
def open_folder():
    os.startfile(RESULTS)  # noqa: S606 - 로컬 결과 폴더 열기
    return jsonify(ok=True)


if __name__ == "__main__":
    url = "http://127.0.0.1:7860"
    print(f"\n  영상 자동 편집기 웹앱: {url}\n  (이 창을 닫으면 웹앱도 꺼집니다)\n")
    import sys
    if "--no-browser" not in sys.argv:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=7860, threaded=True)
