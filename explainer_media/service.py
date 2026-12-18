"""Tool API. Heavy tools return as soon as the job is queued."""

import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from . import ASSEMBLER_VERSION, RENDER_VERSION, credentials
from .atomic import atomic_write_text
from .config import EDITABLE, Config
from .elevenlabs import ElevenLabsClient, ElevenLabsError, ElevenLabsSynthesizer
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
ELEVEN_VOICE_ID = re.compile(r"^[A-Za-z0-9]{10,40}$")
RATE = re.compile(r"^[+-]\d{1,3}%$")
PROVIDERS = {
    "edge": {"name": "Microsoft (edge-tts)", "needs_key": False,
             "note": "Free Microsoft Edge read-aloud voices. Unofficial endpoint, so clips sometimes fail and are retried."},
    "elevenlabs": {"name": "ElevenLabs", "needs_key": True,
                   "note": "Paid API with an account. Characters count against the plan quota."},
}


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
        # A test passes one synthesizer for every provider.
        self._override = synthesizer
        self.eleven = ElevenLabsClient(config.elevenlabs_base_url, lambda: credentials.get_key("elevenlabs"))
        self.synthesizers = {
            "edge": EdgeTtsSynthesizer(config.edge_tts_exe),
            "elevenlabs": ElevenLabsSynthesizer(self.eleven),
        }
        self.api_token = _load_token(config.data_dir / "api-token")
        self._settings_lock = threading.Lock()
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

    @property
    def synthesizer(self):
        return self.synthesizer_for(self.config.tts_provider)

    def synthesizer_for(self, provider: str):
        if self._override is not None:
            return self._override
        if provider not in self.synthesizers:
            raise ValueError(f"unknown narration provider {provider!r}; choose one of {', '.join(PROVIDERS)}")
        return self.synthesizers[provider]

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
            "logical_cpus": logical_cpus(),
            "render_workers": self.config.render_workers,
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
            "work_dir": job.work_dir,
            "updated_at": job.updated_at,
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

    def _voice_for(self, provider: str, voice: str | None) -> str:
        if provider == "elevenlabs":
            voice = voice or self.config.elevenlabs_voice
            if not voice:
                raise ValueError("no ElevenLabs voice is selected; pick one in Settings or pass voice=<voice_id>")
            if not ELEVEN_VOICE_ID.match(voice):
                raise ValueError(f"voice {voice!r} is not an ElevenLabs voice_id")
            if not credentials.get_key("elevenlabs"):
                raise ValueError("no ElevenLabs API key is set; add it in Settings or set ELEVENLABS_API_KEY")
            return voice
        voice = voice or self.config.default_voice
        if not VOICE_NAME.match(voice):
            raise ValueError(f"voice {voice!r} is not an edge-tts voice name such as en-US-AndrewNeural")
        return voice

    def _provider_options(self, provider: str) -> tuple[dict | None, dict]:
        """(cache-key fields, request options). Microsoft clips keep the original key so old clips stay valid."""
        if provider != "elevenlabs":
            return None, {}
        options = {
            "model": self.config.elevenlabs_model,
            "language": self.config.elevenlabs_language,
            "stability": self.config.elevenlabs_stability,
            "similarity": self.config.elevenlabs_similarity,
            "style": self.config.elevenlabs_style,
        }
        return {"provider": provider, **options}, options

    def narrate(self, work_dir: str, voice: str | None = None, rate: str | None = None,
                allow_fallback_voice: bool = False, allow_sensitive: bool = False, refresh: bool = False,
                provider: str | None = None) -> dict:
        work = self._work(work_dir)
        beats = self._beats(work)
        if not allow_sensitive:
            hits = scan_beats(beats, self.rules)
            if hits:
                raise SensitiveText(hits)
        provider = provider or self.config.tts_provider
        if provider not in PROVIDERS:
            raise ValueError(f"provider must be one of {', '.join(PROVIDERS)}, got {provider!r}")
        voice = self._voice_for(provider, voice)
        rate = rate or self.config.default_rate
        if not RATE.match(rate):
            raise ValueError(f"rate {rate!r} must look like +0%, +10%, or -5%")
        clip_extra, provider_options = self._provider_options(provider)
        clips = plan_clips(beats, voice, rate, clip_extra)
        params = {
            "tool": "narrate",
            "work_dir": str(work),
            "provider": provider,
            "clip_extra": clip_extra,
            "provider_options": provider_options,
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

    def render(self, work_dir: str, out: str, fps: int = 30, range: str | None = None, refresh: bool = False,
               workers: int | None = None, draft: bool = False) -> dict:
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
        cpus = logical_cpus()
        workers = self.config.render_workers if workers is None else int(workers)
        if not 1 <= workers <= cpus:
            raise ValueError(f"workers must be from 1 to {cpus}, the logical CPUs on this machine")
        if draft:
            fps = min(fps, DRAFT_FPS)
            if range:
                raise ValueError("draft renders the whole film; leave range empty")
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
        if draft:
            chunk_base["scale"] = DRAFT_SCALE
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
            "draft": bool(draft),
            **versions,
        }
        # The worker count changes how fast, not what: the same film with other workers is the same job.
        job_id = key_of(params)
        params["workers"] = workers
        return self._enqueue("render", work, job_id, params)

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


    # ---- settings the desktop app edits -------------------------------------------------

    def settings(self) -> dict:
        locked = [name for name in EDITABLE if self.config.source_of(name) == "environment"]
        return {
            "values": {name: _plain(getattr(self.config, name)) for name in EDITABLE},
            "sources": {name: self.config.source_of(name) for name in EDITABLE},
            "locked": locked,
            "file": str(self.config.settings_path()),
        }

    def update_settings(self, patch: dict) -> dict:
        if not isinstance(patch, dict):
            raise ValueError("settings must be a JSON object")
        unknown = sorted(set(patch) - set(EDITABLE))
        if unknown:
            raise ValueError(f"not editable here: {', '.join(unknown)}")
        locked = [name for name in patch if self.config.source_of(name) == "environment"]
        if locked:
            raise ValueError(f"set by environment variables, change them there: {', '.join(locked)}")
        trial = Config(**{key: value for key, value in self.config.__dict__.items() if key != "sources"})
        trial.apply(patch, "settings")
        _validate_settings(trial)
        with self._settings_lock:
            path = self.config.settings_path()
            stored = {}
            if path.is_file():
                try:
                    stored = json.loads(path.read_text(encoding="utf-8"))
                except ValueError:
                    stored = {}
            stored.update({name: _plain(getattr(trial, name)) for name in patch})
            atomic_write_text(path, json.dumps(stored, ensure_ascii=False, indent=1))
            self.config.apply(patch, "settings")
            self.rules = compile_patterns(self.config.block_patterns)
        return self.settings()

    # ---- providers ------------------------------------------------------------------------

    def providers(self) -> dict:
        rows = []
        for provider_id, info in PROVIDERS.items():
            row = {"id": provider_id, **info, "active": provider_id == self.config.tts_provider}
            if info["needs_key"]:
                key = credentials.get_key(provider_id)
                row.update(key_set=bool(key), key_hint=credentials.hint(key), key_source=credentials.key_source(provider_id))
                row["ready"] = bool(key) and bool(self.config.elevenlabs_voice)
            else:
                row["ready"] = True
            rows.append(row)
        return {"active": self.config.tts_provider, "providers": rows}

    def set_provider_key(self, provider: str, api_key: str) -> dict:
        if provider != "elevenlabs":
            raise ValueError(f"{provider} does not use an API key")
        api_key = (api_key or "").strip()
        if len(api_key) < 20:
            raise ValueError("that does not look like an ElevenLabs API key")
        account = None
        try:
            account = self.eleven.subscription(key=api_key)
        except ElevenLabsError as exc:
            # A key scoped without user_read still synthesizes; only a rejected key is refused.
            if exc.code != "missing_permissions":
                raise ValueError(f"ElevenLabs refused the key: {exc.message}") from exc
        credentials.set_key(provider, api_key)
        return {"saved": True, "key_hint": credentials.hint(api_key), "account": account}

    def delete_provider_key(self, provider: str) -> dict:
        credentials.delete_key(provider)
        return {"deleted": True, "key_set": bool(credentials.get_key(provider))}

    def eleven_account(self) -> dict:
        try:
            return self.eleven.subscription()
        except ElevenLabsError as exc:
            raise ValueError(str(exc)) from exc

    def eleven_voices(self, search: str | None = None) -> list[dict]:
        try:
            return self.eleven.voices(search)
        except ElevenLabsError as exc:
            raise ValueError(str(exc)) from exc

    def eleven_models(self) -> list[dict]:
        from .elevenlabs import MODELS

        if not credentials.get_key("elevenlabs"):
            return MODELS
        try:
            return self.eleven.models() or MODELS
        except ElevenLabsError:
            return MODELS

    def preview_voice(self, provider: str, voice: str | None = None, text: str | None = None) -> Path:
        """Record one sample sentence with the chosen voice. Returns the mp3 path."""
        text = (text or "This is how the narration of your explainer will sound.").strip()[:300]
        hits = scan_beats([{"id": "preview", "s": [{"sub": text}]}], self.rules)
        if hits:
            raise SensitiveText(hits)
        voice = self._voice_for(provider, voice)
        clip_extra, options = self._provider_options(provider)
        digest = key_of({"preview": text, "voice": voice, "provider": provider, **(clip_extra or {})})
        dest = self.config.data_dir / "previews" / f"{digest}.mp3"
        if dest.is_file() and dest.stat().st_size > 1000:
            return dest
        attempt = self.synthesizer_for(provider).synthesize(
            text=text, voice=voice, rate=self.config.default_rate, dest=dest,
            timeout=self.config.tts_timeout, options=options,
        )
        if not attempt.ok:
            from .tts import HINTS

            raise ValueError(f"preview failed: {attempt.error_line or attempt.error_class}. {HINTS.get(attempt.error_class, '')}".strip())
        return dest

def _load_token(path: Path) -> str:
    """Shared secret for /api. Only processes that can read the data folder can use the HTTP API."""
    try:
        token = path.read_text(encoding="utf-8").strip()
        if len(token) >= 32:
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    atomic_write_text(path, token)
    return token


def _plain(value):
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, tuple):
        return list(value)
    return value


def _validate_settings(cfg: Config) -> None:
    if cfg.tts_provider not in PROVIDERS:
        raise ValueError(f"tts_provider must be one of {', '.join(PROVIDERS)}")
    if not VOICE_NAME.match(cfg.default_voice):
        raise ValueError(f"default_voice {cfg.default_voice!r} is not an edge-tts voice name")
    if not VOICE_NAME.match(cfg.fallback_voice):
        raise ValueError(f"fallback_voice {cfg.fallback_voice!r} is not an edge-tts voice name")
    if not RATE.match(cfg.default_rate):
        raise ValueError("default_rate must look like +0%, +10%, or -5%")
    if cfg.elevenlabs_voice and not ELEVEN_VOICE_ID.match(cfg.elevenlabs_voice):
        raise ValueError("elevenlabs_voice must be an ElevenLabs voice_id")
    for name in ("elevenlabs_stability", "elevenlabs_similarity", "elevenlabs_style"):
        if not 0 <= getattr(cfg, name) <= 1:
            raise ValueError(f"{name} must be between 0 and 1")
    if cfg.elevenlabs_language and not re.fullmatch(r"[a-z]{2}", cfg.elevenlabs_language):
        raise ValueError("elevenlabs_language must be a two-letter ISO 639-1 code such as en or id")
    if not re.fullmatch(r"[a-z0-9_]{3,64}", cfg.elevenlabs_model):
        raise ValueError("elevenlabs_model must be a model_id such as eleven_multilingual_v2")
    if not 1 <= cfg.render_workers <= logical_cpus():
        raise ValueError(f"render_workers must be from 1 to {logical_cpus()}, the logical CPUs on this machine")
    compile_patterns(cfg.block_patterns)


DRAFT_SCALE = 0.5
DRAFT_FPS = 15


def logical_cpus() -> int:
    return os.cpu_count() or 1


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
