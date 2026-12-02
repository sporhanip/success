"""편집 단계를 하나씩 부를 수 있게 묶은 프로젝트 클래스 (웹앱과 명령줄이 같이 씀).

단계: transcribe(받아쓰기) → plan(군말/그래픽 계획) → cut(컷 편집) → scenes(그래픽 그리기)
      → privacy(개인정보 찾기) → render(최종 합성)
각 단계 결과는 작업 폴더에 저장되고, 앞 단계가 바뀌지 않았으면 다시 계산하지 않습니다.
"""
from __future__ import annotations

import hashlib
import json
import wave
from pathlib import Path

from . import ai
from .cutter import TimeMap, apply_cuts, compute_keep_segments, write_srt
from .utils import load_json, log, probe, save_json

DEFAULT_OPTIONS = {
    "cut_silence": True,
    "cut_fillers": True,
    "scenes": True,
    "captions": True,
    "translate": True,
    "stt": "auto",  # 받아쓰기: auto(OpenAI 키가 있으면 OpenAI) / openai / local  # 영어 대화를 위트 있는 한국어 자막으로  # 그래픽 아래 위트 있는 한국어 한 줄
    "privacy": True,
    "whisper_model": "large-v3-turbo",
    "silence_db": -35.0,
    "min_silence": 0.6,
    "pad": 0.15,
    "ocr_interval": 1.0,
}

ICON_MIN, ICON_MAX = 2.0, 4.0
CARD_MIN, CARD_MAX = 4.0, 7.0


class Project:
    def __init__(self, video: Path, out_dir: Path, options: dict | None = None):
        self.video = Path(video).resolve()
        self.out_dir = Path(out_dir)
        self.work = self.out_dir / f"{self.video.stem}_작업"
        self.work.mkdir(parents=True, exist_ok=True)
        opt_file = self.work / "options.json"
        try:
            saved = load_json(opt_file) if opt_file.exists() else {}
        except ValueError:
            saved = {}
        self.opts = {**DEFAULT_OPTIONS, **saved, **(options or {})}
        if options and self.opts != {**DEFAULT_OPTIONS, **saved}:
            save_json(opt_file, self.opts)
        self.output = self.out_dir / f"{self.video.stem}_편집본.mp4"
        self._info = None
        self._use_ai = None

    # ---------- 공통 ----------
    @property
    def info(self):
        if self._info is None:
            self._info = probe(self.video)
        return self._info

    @property
    def use_ai(self) -> bool:
        if self._use_ai is None:
            self._use_ai = ai.available()
            if not self._use_ai:
                log("ANTHROPIC_API_KEY 가 없어 AI 없이 진행합니다.")
            elif problem := ai.check():
                log(f"{problem} → AI 없이 진행합니다 (군말은 단순 규칙, 설명 그래픽 없음).")
                self._use_ai = False
        return self._use_ai

    def p(self, name: str) -> Path:
        return self.work / name

    # ---------- 1. 받아쓰기 ----------
    def use_openai_stt(self) -> bool:
        from . import stt_openai
        mode = self.opts.get("stt", "auto")
        return mode != "local" and stt_openai.available()

    def transcribe(self, force=False) -> dict:
        from . import transcribe as tr
        path = self.p("transcript.json")
        if not self.info["has_audio"]:
            return {"words": [], "segments": []}
        wav = self.p("audio.wav")
        if not wav.exists():
            tr.extract_audio(self.video, wav)
        if path.exists() and not force:
            return load_json(path)
        log("받아쓰기 시작")
        t = None
        if self.use_openai_stt():
            from . import stt_openai
            try:
                t = stt_openai.transcribe_words(wav, self.info["duration"])
            except Exception as e:  # OpenAI가 안 되면 내 컴퓨터의 Whisper로
                log(f"  OpenAI 받아쓰기 실패, 내 컴퓨터로 받아씁니다: {e}")
        if t is None:
            t = tr.transcribe(wav, self.opts["whisper_model"])
            t["engine"] = "local"
        save_json(path, t)
        return t

    def silences(self):
        from . import transcribe as tr
        if not self.info["has_audio"]:
            return []
        wav = self.p("audio.wav")
        s = tr.detect_silences(wav, self.opts["silence_db"], self.opts["min_silence"])
        with wave.open(str(wav), "rb") as wf:
            audio_len = wf.getnframes() / wf.getframerate()
        if audio_len < self.info["duration"] - 0.3:
            s.append((audio_len, self.info["duration"]))
        return s

    # ---------- 2. 계획 ----------
    def plan(self, force=False) -> dict:
        from .planner import PLAN_VERSION, make_plan
        path = self.p("plan.json")
        if path.exists() and not force:
            plan = load_json(path)
            wh = self.words_hash()
            if plan.get("words_hash") is None:  # 예전 계획: 지금 받아쓰기 기준으로 표시
                plan["words_hash"] = wh
                save_json(path, plan)
            if (plan.get("version") == PLAN_VERSION and plan["words_hash"] == wh
                    and not (plan.get("source") == "heuristic" and self.use_ai)):
                return plan
            if plan["words_hash"] != wh:
                log("받아쓰기가 바뀌어서 계획을 다시 세웁니다.")
        words = self.transcribe()["words"]
        log("군말과 설명 그래픽 위치 고르는 중")
        plan = make_plan(words, self.use_ai)
        plan["words_hash"] = self.words_hash()
        save_json(path, plan)
        log(f"  군말 {len(plan['fillers'])}개, 그래픽 후보 {len(plan['scenes'])}개")
        return plan

    def words_hash(self) -> str:
        words = self.transcribe().get("words", [])
        return hashlib.md5(json.dumps([[w["w"], w["s"]] for w in words], ensure_ascii=False).encode()).hexdigest()[:10]

    def save_plan(self, plan: dict):
        save_json(self.p("plan.json"), plan)

    # ---------- 3. 컷 편집 ----------
    def keep_segments(self):
        words = self.transcribe()["words"]
        plan = self.plan()
        fillers = plan["fillers"] if self.opts["cut_fillers"] else []
        sil = self.silences() if self.opts["cut_silence"] else []
        return compute_keep_segments(self.info["duration"], sil, words, fillers, self.info["fps"],
                                     pad=self.opts["pad"], min_silence=self.opts["min_silence"])

    def cut(self, force=False) -> Path:
        cut_video, kpath = self.p("cut.mp4"), self.p("keep_segments.json")
        keep = self.keep_segments()
        if force or not cut_video.exists() or not kpath.exists() or load_json(kpath) != [list(k) for k in keep]:
            log(f"컷 편집: {len(keep)}개 구간 이어 붙이는 중")
            apply_cuts(self.video, cut_video, keep, self.info["fps"], self.info["has_audio"], self.work)
            save_json(kpath, keep)
            removed = self.info["duration"] - sum(b - a for a, b in keep)
            log(f"  {self.info['duration']:.1f}s → {self.info['duration'] - removed:.1f}s ({removed:.1f}s 줄임)")
        return cut_video

    def keep_hash(self) -> str:
        kpath = self.p("keep_segments.json")
        return hashlib.md5(kpath.read_bytes()).hexdigest()[:10] if kpath.exists() else ""

    def cut_info(self):
        ci = probe(self.cut())
        ci["fps"] = self.info["fps"]
        return ci

    # ---------- 4. 설명 그래픽 ----------
    def scenes(self, force=False, only: int | None = None) -> list[dict]:
        from .illustrate import make_scene_images
        plan = self.plan()
        if not plan["scenes"]:
            log("넣을 설명 그래픽이 없습니다.")
            return []
        if not self.use_ai:
            log("AI를 쓸 수 없어 설명 그래픽을 건너뜁니다.")
            return plan["scenes"]
        ci = self.cut_info()
        if self.opts.get("captions", True):
            self.add_captions(plan)
        targets = plan["scenes"] if only is None else [plan["scenes"][only]]
        if force:
            from .illustrate import scene_key
            for sc in targets:
                for fpath in (self.work / "scenes").glob(f"{scene_key(sc)}*"):
                    fpath.unlink()
        log(f"설명 그래픽 그리는 중 ({len(targets)}개)")
        make_scene_images(targets, self.work / "scenes", ci["width"], ci["height"])
        self.save_plan(plan)
        return plan["scenes"]

    def add_captions(self, plan: dict) -> None:
        """아직 한 줄 해석이 없는 그래픽에 Claude가 위트 있는 한국어 한 줄을 붙입니다(사용자가 고친 것은 유지)."""
        from .planner import make_captions
        todo = [i for i, sc in enumerate(plan["scenes"]) if "caption" not in sc]
        if not todo:
            return
        try:
            caps = make_captions(self.transcribe()["words"], plan["scenes"], todo)
        except Exception as e:  # 한 줄 해석이 실패해도 그래픽은 그대로 진행
            log(f"  한 줄 해석 실패: {e}")
            return
        for i, c in caps.items():
            plan["scenes"][i]["caption"] = c
        self.save_plan(plan)

    def timed_scenes(self, plan, words, tmap: TimeMap, duration: float) -> list[dict]:
        """현재 컷 기준으로 그래픽이 나올 시간을 계산 (겹치면 앞의 것 우선)."""
        out, last_end = [], -1.0
        cand = [sc for sc in plan["scenes"] if sc.get("enabled", True) and sc.get("image")
                and Path(sc["image"]).exists()]
        for sc in sorted(cand, key=lambda s: words[s["start_word"]]["s"]):
            s = tmap(words[sc["start_word"]]["s"])
            e = tmap(words[sc["end_word"]]["e"])
            lo, hi = (ICON_MIN, ICON_MAX) if sc["kind"] == "icon" else (CARD_MIN, CARD_MAX)
            e = min(max(e, s + lo), s + hi, duration)
            if s < last_end + 0.4 or e - s < 1.2:
                continue
            out.append({**sc, "out_start": round(s, 3), "out_end": round(e, 3)})
            last_end = e
        return out

    # ---------- 5. 개인정보 ----------
    def privacy(self, force=False) -> list[dict]:
        from .privacy import find_pii_regions
        path = self.p("privacy.json")
        kh = self.keep_hash()
        if path.exists() and not force:
            data = load_json(path)
            if isinstance(data, list):  # 예전 형식
                data = {"keep_hash": kh, "regions": data}
                save_json(path, data)
            if data["keep_hash"] == kh:
                return data["regions"]
            log("컷이 바뀌어서 개인정보를 다시 찾습니다.")
        ci = self.cut_info()
        log("화면 속 개인정보 찾는 중")
        regions = find_pii_regions(self.p("cut.mp4"), ci, self.opts["ocr_interval"], self.use_ai, ci["duration"])
        for r in regions:
            r.setdefault("enabled", True)
        save_json(path, {"keep_hash": self.keep_hash(), "regions": regions})
        log(f"  모자이크 후보 {len(regions)}곳")
        return regions

    def regions(self) -> list[dict]:
        path = self.p("privacy.json")
        if not path.exists():
            return []
        data = load_json(path)
        return data if isinstance(data, list) else data["regions"]

    def save_regions(self, regions):
        save_json(self.p("privacy.json"), {"keep_hash": self.keep_hash(), "regions": regions})

    # ---------- 6. 최종 합성 ----------
    # ---------- 5-2. 영어 대화 해석 자막 ----------
    def subtitles(self, force=False) -> list[dict]:
        """영어로 말한 부분의 한국어 해석 자막 [{start, end, text}] (원본 영상 시간)."""
        from .subtitles import SUBS_VERSION, make_cues
        from .transcribe import transcribe_spoken
        path = self.p("subtitles.json")
        if path.exists() and not force:
            data = load_json(path)
            if data.get("version") == SUBS_VERSION:
                return data["cues"]
        if not self.use_ai:
            log("AI를 쓸 수 없어 영어 해석 자막을 건너뜁니다.")
            return []
        sp = self.p("spoken.json")
        if sp.exists() and not force:
            segs = load_json(sp)
        else:
            self.transcribe()  # audio.wav 준비
            segs = None
            if self.use_openai_stt():
                from . import stt_openai
                try:
                    segs = stt_openai.transcribe_spoken(self.p("audio.wav"), self.info["duration"])
                except Exception as e:
                    log(f"  OpenAI 받아쓰기 실패, 내 컴퓨터로 받아씁니다: {e}")
            if segs is None:
                segs = transcribe_spoken(self.p("audio.wav"), self.opts["whisper_model"])
            save_json(sp, segs)
        cues = make_cues(segs)
        save_json(path, {"version": SUBS_VERSION, "cues": cues})
        log(f"  영어 해석 자막 {len(cues)}개")
        return cues

    def timed_subs(self, tmap: TimeMap, ci: dict) -> list[dict]:
        from .subtitles import make_sub_images
        cues = [dict(c) for c in self.subtitles() if c.get("enabled", True)]
        if not cues:
            return []
        make_sub_images(cues, self.work / "subs", ci["width"], ci["height"])
        out = []
        for c in cues:
            s, e = tmap(c["start"]), min(tmap(c["end"]), ci["duration"])
            if e - s >= 0.3:
                out.append({"kind": "sub", "image": c["image"], "out_start": round(s, 3), "out_end": round(e, 3)})
        return out

    def render(self, progress=None) -> Path:
        from .render import render
        cut_video = self.cut()
        ci = self.cut_info()
        words = self.transcribe()["words"]
        plan = self.plan()
        tmap = TimeMap([tuple(k) for k in load_json(self.p("keep_segments.json"))])
        scenes = self.timed_scenes(plan, words, tmap, ci["duration"]) if self.opts["scenes"] else []
        regions = [r for r in self.privacy() if r.get("enabled", True)] if self.opts["privacy"] else []
        subs = self.timed_subs(tmap, ci) if self.opts.get("translate", True) else []
        log(f"최종 합성 중 (그래픽 {len(scenes)}개, 해석 자막 {len(subs)}개, 모자이크 {len(regions)}곳)")
        self.out_dir.mkdir(parents=True, exist_ok=True)
        render(cut_video, self.output, ci, scenes + subs, regions, progress)
        if words:
            fillers = plan["fillers"] if self.opts["cut_fillers"] else []
            write_srt(words, fillers, tmap, self.output.with_suffix(".srt"))
        self.write_report(ci, plan, scenes, regions, words)
        log(f"완료! → {self.output}")
        return self.output

    def write_report(self, ci, plan, scenes, regions, words):
        kind = {"icon": "아이콘", "card": "카드"}
        lines = [
            f"# 편집 보고서: {self.video.name}",
            f"- 길이: {self.info['duration']:.1f}초 → {ci['duration']:.1f}초",
            f"- 잘라낸 군말: {', '.join(words[i]['w'] for i in plan['fillers']) if self.opts['cut_fillers'] and plan['fillers'] else '없음'}",
            f"- 설명 그래픽 {len(scenes)}개:",
            *[f"  - {s['out_start']:.1f}~{s['out_end']:.1f}초 [{kind[s['kind']]}] {s['concept']}" for s in scenes],
            f"- 모자이크 {len(regions)}곳:",
            *[f"  - {r['start']:.1f}~{r['end']:.1f}초  {r['type']}" for r in regions],
        ]
        self.output.with_name(f"{self.video.stem}_편집보고서.md").write_text("\n".join(lines), encoding="utf-8")

    # ---------- 묶음 실행 ----------
    def run(self, action: str, progress=None):
        if action == "cut":
            self.cut()
        elif action == "subs":
            self.subtitles(force=True)
        elif action == "scenes":
            self.cut()
            self.scenes()
        elif action == "privacy":
            self.cut()
            self.privacy()
        elif action == "render":
            self.render(progress)
        elif action == "all":
            self.cut()
            if self.opts["scenes"]:
                self.scenes()
            if self.opts["privacy"]:
                self.privacy()
            self.render(progress)
        else:
            raise ValueError(action)

    # ---------- 웹 화면용 상태 ----------
    def state(self) -> dict:
        plan = load_json(self.p("plan.json")) if self.p("plan.json").exists() else None
        scenes = []
        if plan and plan.get("version") == 2:
            for i, sc in enumerate(plan["scenes"]):
                scenes.append({
                    "index": i, "kind": sc["kind"], "concept": sc["concept"], "labels": sc.get("labels", []),
                    "enabled": sc.get("enabled", True), "position": sc.get("position", "top-right"),
                    "caption": sc.get("caption", ""),
                    "image": Path(sc["image"]).name if sc.get("image") and Path(sc["image"]).exists() else None,
                    "error": sc.get("error"),
                })
        times = {}
        if plan and self.p("keep_segments.json").exists() and self.p("transcript.json").exists():
            words = load_json(self.p("transcript.json"))["words"]
            tmap = TimeMap([tuple(k) for k in load_json(self.p("keep_segments.json"))])
            for i, sc in enumerate(plan.get("scenes", [])):
                times[i] = round(tmap(words[sc["start_word"]]["s"]), 1)
        for sc in scenes:
            sc["time"] = times.get(sc["index"])
        report = self.output.with_name(f"{self.video.stem}_편집보고서.md")
        return {
            "video": self.video.name,
            "options": self.opts,
            "steps": {
                "transcribe": self.p("transcript.json").exists(),
                "cut": self.p("cut.mp4").exists(),
                "scenes": any(s["image"] for s in scenes),
                "privacy": self.p("privacy.json").exists(),
                "render": self.output.exists(),
            },
            "fillers": len(plan["fillers"]) if plan else None,
            "scenes": scenes,
            "regions": [{"index": i, "start": r["start"], "end": r["end"], "type": r["type"],
                         "enabled": r.get("enabled", True)} for i, r in enumerate(self.regions())],
            "report": report.read_text(encoding="utf-8") if report.exists() else "",
        }
