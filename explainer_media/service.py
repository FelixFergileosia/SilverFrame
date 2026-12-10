"""Tool API. Heavy tools return as soon as the job is queued."""

import re
import threading
import time
from pathlib import Path

from . import ASSEMBLER_VERSION, RENDER_VERSION
from .atomic import atomic_write_text
from .config import Config
from .hashing import key_of, sha256_file
from .media_tools import configure as configure_media_tools
from .render import scene_files
from .runner import ChildRegistry, CircuitBreaker, run_job
from .sensitive import SensitiveText, compile_patterns, scan_beats
from .store import Store, parse_since, utcnow
from .timeline import draft_timeline, gate_times, load_beats, parse_timing_js, plan_clips, spoken_payload, timing_js
from .tts import EdgeTtsSynthesizer
from .versions import Versions, detect_versions

ACTIVE = {"queued", "running", "stalled"}
# Voice waits on Microsoft; pictures wait on Chromium. Neither lane should hold up the other.
LANES = {
    "voice": ("narrate",),
    "picture": ("stills", "check_layout", "render"),
}
VOICE_NAME = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]+){2,3}$")
RATE = re.compile(r"^[+-]\d{1,3}%$")


class Service:
    def __init__(self, config: Config, *, synthesizer=None, versions: Versions | None = None, background: bool = False):
        self.config = config
        config.data_dir.mkdir(parents=True, exist_ok=True)
        configure_media_tools(config.ffmpeg, config.ffprobe)
        self.rules = compile_patterns(config.block_patterns)
        self.store = Store(config.data_dir / "jobs.sqlite")
        from .cache import Cache
        self.cache = Cache(config.data_dir / "cache", config.cache_limit_bytes, self.store)
        self.versions = versions or detect_versions(config.ffmpeg)
        self.synthesizer = synthesizer or EdgeTtsSynthesizer(config.edge_tts_exe)
        self.children = ChildRegistry()
        self.breaker = CircuitBreaker(config.circuit_failures, config.circuit_pause)
        self.started_at = time.time()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        if background:
            self.start()

    def start(self) -> None:
        self.store.requeue_interrupted()
        self.prune_logs()
        self._threads = [
            threading.Thread(target=self._dispatch_loop, args=(tools,), name=f"explainer-{lane}", daemon=True)
            for lane, tools in LANES.items()
        ]
        self._threads.append(threading.Thread(target=self._watch_loop, name="explainer-watch", daemon=True))
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self._stop.set()

    def close(self) -> None:
        self.stop()
        self.store.close()

    def log(self, job_id: str, message: str) -> None:
        path = self.config.data_dir / "logs" / f"{job_id}.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{utcnow()} {message}\n")

    def prune_logs(self) -> int:
        folder = self.config.data_dir / "logs"
        if not folder.is_dir() or self.config.log_retention_days <= 0:
            return 0
        cutoff = time.time() - self.config.log_retention_days * 86400
        removed = 0
        for path in folder.glob("*.log"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                pass
        return removed

    def _dispatch_loop(self, tools: tuple[str, ...]) -> None:
        while not self._stop.is_set():
            job = self.store.claim_next(tools)
            if job is None:
                self._stop.wait(0.2)
                continue
            run_job(self, job)

    def _watch_loop(self) -> None:
        while not self._stop.wait(2):
            self.watch_once()

    def drain(self, limit: int = 20) -> int:
        ran = 0
        while ran < limit:
            job = self.store.claim_next()
            if job is None:
                return ran
            run_job(self, job)
            ran += 1
        return ran

    def watch_once(self) -> None:
        from datetime import datetime, timezone
        from .store import parse_time

        now = datetime.now(timezone.utc)
        for job in self.store.running_jobs():
            if not job.last_progress_at:
                continue
            age = (now - parse_time(job.last_progress_at)).total_seconds()
            limit = self.config.tts_watchdog if job.tool == "narrate" else self.config.render_watchdog
            if age > limit:
                self.store.mark_stalled(job.id)
                self.children.kill(job.id)
                self.log(job.id, f"watchdog stalled after {age:.0f}s")

    def status(self) -> dict:
        return {
            "status": "ok",
            "service": "explainer-media",
            "version": self.versions.service,
            "uptime_secs": round(time.time() - self.started_at),
            "active_jobs": self.store.queue_depth(),
            "lanes": {lane: list(tools) for lane, tools in LANES.items()},
        }

    def _work(self, work_dir: str) -> Path:
        path = Path(work_dir).expanduser()
        if not path.is_absolute():
            raise ValueError(f"work_dir must be an absolute path, got {work_dir!r}")
        if not path.is_dir():
            raise ValueError(f"work_dir is not a directory: {work_dir}")
        return path.resolve()

    def _beats(self, work: Path) -> list[dict]:
        path = work / "beats.json"
        if not path.is_file():
            raise ValueError(f"beats.json is missing in {work}")
        try:
            return load_beats(path)
        except ValueError as exc:
            raise ValueError(f"beats.json: {exc}") from exc

    def _public(self, job) -> dict:
        body = {
            "job_id": job.id,
            "tool": job.tool,
            "state": job.state,
            "progress": {"n": job.progress_n, "total": job.progress_total},
            "last_progress_at": job.last_progress_at,
            "attempts": job.attempts,
            "last_error": job.error,
        }
        if job.result is not None:
            body["result"] = job.result
        return body

    def _enqueue(self, tool: str, work: Path, job_id: str, params: dict) -> dict:
        existing = self.store.get(job_id)
        if existing and existing.state == "succeeded":
            return self._public(existing)
        if existing and existing.state in ACTIVE:
            return self._public(existing)
        if existing and existing.state in {"partial", "failed", "cancelled"}:
            self.store.requeue(job_id)
            return self._public(self.store.get(job_id))
        created = self.store.create(job_id, tool, str(work), params)
        return self._public(created)

    def draft_timing(self, work_dir: str) -> dict:
        work = self._work(work_dir)
        beats = self._beats(work)
        payload = {
            "tool": "draft_timing",
            "work_dir": str(work),
            **self.versions.as_dict(),
            "assembler": ASSEMBLER_VERSION,
            "spoken": spoken_payload(beats),
        }
        job_id = key_of(payload)
        existing = self.store.get(job_id)
        if existing and existing.state == "succeeded" and existing.result and existing.result.get("timing_js_text"):
            atomic_write_text(work / "timing.js", existing.result["timing_js_text"])
            return self._public(existing)
        timing = draft_timeline(beats)
        text = timing_js(timing)
        atomic_write_text(work / "timing.js", text)
        sentences = sum(len(beat["s"]) for beat in timing["beats"])
        result = {"timing_js": str(work / "timing.js"), "timing_js_text": text, "total": timing["total"], "sentences": sentences}
        job = self.store.create(job_id, "draft_timing", str(work), payload)
        if job.state != "succeeded":
            job = self.store.finish(job_id, "succeeded", result=result)
        return self._public(job)

    def narrate(self, work_dir: str, voice: str | None = None, rate: str | None = None,
                allow_fallback_voice: bool = False, allow_sensitive: bool = False, refresh: bool = False) -> dict:
        work = self._work(work_dir)
        beats = self._beats(work)
        if not allow_sensitive:
            hits = scan_beats(beats, self.rules)
            if hits:
                raise SensitiveText(hits)
        voice = voice or self.config.default_voice
        rate = rate or self.config.default_rate
        if not VOICE_NAME.match(voice):
            raise ValueError(f"voice {voice!r} is not an edge-tts voice name such as en-US-AndrewNeural")
        if not RATE.match(rate):
            raise ValueError(f"rate {rate!r} must look like +0%, +10%, or -5%")
        clips = plan_clips(beats, voice, rate)
        params = {
            "tool": "narrate",
            "work_dir": str(work),
            "voice": voice,
            "rate": rate,
            "allow_fallback_voice": bool(allow_fallback_voice),
            "allow_sensitive": bool(allow_sensitive),
            "refresh": bool(refresh),
            **self.versions.as_dict(),
            "assembler": ASSEMBLER_VERSION,
            "clips": [{"id": clip.id, "hash": clip.content_hash, "pause_after": clip.pause_after} for clip in clips],
        }
        return self._enqueue("narrate", work, key_of(params), params)

    def _visual_times(self, work: Path, times: list[float] | None, mode: str | None) -> list[float]:
        if mode not in (None, "", "gate"):
            raise ValueError(f"mode must be 'gate' or omitted, got {mode!r}")
        if times:
            stamps = [round(float(value), 3) for value in times]
            if any(value < 0 for value in stamps):
                raise ValueError("times must be zero or positive seconds")
        elif mode == "gate":
            stamps = gate_times(self._timing(work))
        else:
            raise ValueError("pass times (seconds) or mode='gate'")
        if len(stamps) > self.config.max_times:
            raise ValueError(f"{len(stamps)} times requested; the limit is {self.config.max_times} per call")
        return stamps

    def _timing(self, work: Path) -> dict:
        path = work / "timing.js"
        if not path.is_file():
            raise ValueError("timing.js is missing; call draft_timing or narrate first")
        try:
            return parse_timing_js(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"timing.js is not 'window.TIMING = {{...}};': {exc}") from exc

    def _require_scene(self, work: Path) -> None:
        if not (work / "scene.html").is_file():
            raise ValueError(f"scene.html is missing in {work}")
        self._timing(work)

    def _picture_params(self, tool: str, work: Path, stamps: list[float], refresh: bool) -> dict:
        return {
            "tool": tool,
            "work_dir": str(work),
            "times": stamps,
            "refresh": bool(refresh),
            "scene": scene_files(work),
            "timing": sha256_file(work / "timing.js"),
            "render": RENDER_VERSION,
            **self.versions.as_dict(),
        }

    def check_layout(self, work_dir: str, times: list[float] | None = None, mode: str | None = None, refresh: bool = False) -> dict:
        work = self._work(work_dir)
        self._require_scene(work)
        stamps = self._visual_times(work, times, mode)
        params = self._picture_params("check_layout", work, stamps, refresh)
        return self._enqueue("check_layout", work, key_of(params), params)

    def stills(self, work_dir: str, times: list[float] | None = None, mode: str | None = None, refresh: bool = False) -> dict:
        work = self._work(work_dir)
        self._require_scene(work)
        stamps = self._visual_times(work, times, mode)
        params = self._picture_params("stills", work, stamps, refresh)
        return self._enqueue("stills", work, key_of(params), params)

    def render(self, work_dir: str, out: str, fps: int = 30, range: str | None = None, refresh: bool = False) -> dict:
        work = self._work(work_dir)
        self._require_scene(work)
        narration = work / "narration.wav"
        if not narration.is_file():
            raise ValueError("narration.wav is missing; call narrate first")
        destination = Path(out).expanduser()
        if not destination.is_absolute():
            raise ValueError(f"out must be an absolute path, got {out!r}")
        if destination.suffix.lower() != ".mp4":
            raise ValueError(f"out must end with .mp4, got {destination.name!r}")
        if destination.is_dir():
            raise ValueError(f"out is a directory: {out}")
        fps = int(fps)
        if not 1 <= fps <= 60:
            raise ValueError("fps must be from 1 to 60")
        spec = _parse_range(range)
        timing = self._timing(work)
        versions = self.versions.as_dict()
        chunk_base = {
            "scene": scene_files(work),
            "narration": sha256_file(narration),
            "fps": fps,
            "jpeg_quality": self.config.jpeg_quality,
            "render": RENDER_VERSION,
            "chromium": versions["chromium"],
            "ffmpeg": versions["ffmpeg"],
        }
        params = {
            "tool": "render",
            "work_dir": str(work),
            "out": str(destination.resolve()),
            "fps": fps,
            "range": spec,
            "refresh": bool(refresh),
            "jpeg_quality": self.config.jpeg_quality,
            "total": timing["total"],
            "chunk_base": chunk_base,
            **versions,
        }
        return self._enqueue("render", work, key_of(params), params)

    def job_status(self, job_id: str) -> dict:
        job = self.store.get(job_id)
        if job is None:
            raise ValueError(f"unknown job_id {job_id!r}; `jobs` lists recent jobs")
        return self._public(job)

    def jobs(self, work_dir: str | None = None, state: str | None = None) -> dict:
        if work_dir:
            work_dir = str(Path(work_dir).expanduser().resolve())
        found = self.store.list_jobs(work_dir, state)
        cache = self.store.cache_stats()
        cache["limit_bytes"] = self.config.cache_limit_bytes
        return {"jobs": [_brief(self._public(job)) for job in found], "cache": cache}

    def cancel(self, job_id: str) -> dict:
        job = self.store.get(job_id)
        if job is None:
            raise ValueError(f"unknown job_id {job_id!r}")
        if job.state in {"succeeded", "partial", "failed", "cancelled"}:
            if job.state != "cancelled":
                return self._public(job)
        self.store.finish(job_id, "cancelled")
        self.children.kill(job_id)
        self.log(job_id, "cancel requested")
        return self._public(self.store.get(job_id))

    def failure_report(self, since: str | None = None, voice: str | None = None) -> dict:
        from .tts import HINTS

        report = self.store.failure_report(parse_since(since), voice)
        hints = {name: HINTS[name] for name in report.get("by_class", {}) if name in HINTS}
        if hints:
            report["hints"] = hints
        return report


def _brief(job: dict) -> dict:
    """A job row for listings: no full result, which can be large."""
    brief = {key: value for key, value in job.items() if key != "result"}
    if job.get("result"):
        brief["has_result"] = True
    return brief


def _parse_range(value: str | None) -> list[float] | None:
    if value is None or value == "":
        return None
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*", value)
    if not match:
        raise ValueError(f"range must be 'start-end' in seconds, such as '12.5-40', got {value!r}")
    start, end = float(match.group(1)), float(match.group(2))
    if end <= start:
        raise ValueError("range end must be after start")
    return [start, end]
