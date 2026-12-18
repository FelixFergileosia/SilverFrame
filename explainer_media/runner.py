"""Run one job to a terminal state. Callers poll the store; they do not hold the process."""

import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .assemble import publish_narration, trim_clip
from .atomic import atomic_copy, atomic_write_text
from .browser import PageScriptError, collect_boxes, open_scene, seek
from .hashing import key_of
from .layout import classify, raw_report, report
from .render import (
    chunk_key,
    chunk_spans,
    concat_and_mux,
    contact_sheet,
    duration_ok,
    extract_frames,
    frame_count,
    overlaps_frames,
    probe_media,
    scene_files,
    seconds_to_frames,
)
from .hashing import sha256_file
from .timeline import clip_key, parse_timing_js, word_count
from .tts import HINTS


class Cancelled(Exception):
    pass


class SceneChanged(Exception):
    pass


def _expected_scene(job) -> dict | None:
    if "chunk_base" in job.params:
        return job.params["chunk_base"].get("scene")
    return job.params.get("scene")


def scene_guard(job, work: Path) -> None:
    """Job and cache keys hash the files at call time. Never publish output drawn from files edited since."""
    expected = _expected_scene(job)
    if expected is None:
        return
    current = scene_files(work)
    if current != expected:
        changed = sorted(name for name in set(current) | set(expected) if current.get(name) != expected.get(name))
        raise SceneChanged(
            f"scene files changed after this job was queued ({', '.join(changed)}). "
            "Nothing was cached from the changed files; call the tool again."
        )


class ChildRegistry:
    def __init__(self):
        self._lock = threading.Lock()
        self._procs: dict[str, list] = {}
        self._killed: set[str] = set()

    def add(self, job_id: str, proc) -> None:
        with self._lock:
            self._procs.setdefault(job_id, []).append(proc)

    def discard(self, job_id: str, proc) -> None:
        with self._lock:
            items = self._procs.get(job_id, [])
            if proc in items:
                items.remove(proc)

    def kill(self, job_id: str) -> None:
        with self._lock:
            self._killed.add(job_id)
            procs = list(self._procs.get(job_id, []))
        for proc in procs:
            try:
                proc.kill()
            except OSError:
                pass

    def was_killed(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._killed

    def clear(self, job_id: str) -> None:
        with self._lock:
            self._killed.discard(job_id)


class CircuitBreaker:
    def __init__(self, limit: int, pause: float):
        self.limit = limit
        self.pause = pause
        self.streak = 0
        self._lock = threading.Lock()

    def record(self, ok: bool) -> float:
        with self._lock:
            if ok:
                self.streak = 0
                return 0.0
            self.streak += 1
            if self.streak >= self.limit:
                self.streak = 0
                return self.pause
            return 0.0


def _cancelled(svc, job_id: str) -> bool:
    job = svc.store.get(job_id)
    return job is None or job.state == "cancelled"


def _heartbeat(svc, job_id: str, seconds: float) -> bool:
    """Sleep during a deliberate pause. Returns False when the job was cancelled."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if _cancelled(svc, job_id):
            return False
        svc.store.touch(job_id)
        time.sleep(min(5.0, max(0.0, deadline - time.monotonic())))
    return not _cancelled(svc, job_id)


def _backoff(svc, failed_index: int) -> float:
    table = svc.config.backoff
    if not table:
        return 0.0
    return float(table[min(failed_index, len(table) - 1)])


class ProviderFailed(Exception):
    pass


def _synthesize_voice(svc, job, clip, voice: str, options: dict | None = None):
    provider = job.params.get("provider", "edge")
    digest = clip_key(clip.text, voice, job.params["rate"], job.params.get("clip_extra"))
    synthesizer = svc.synthesizer_for(provider)
    dest = svc.cache.path("clips", digest, ".mp3")
    refresh = bool(job.params.get("refresh")) and voice == job.params["voice"]
    with svc.cache.lock(digest):
        if not refresh and svc.cache.has("clips", digest, ".mp3", minimum=1000):
            return {"status": "cached", "voice": voice, "digest": digest}
        last = None
        for attempt in range(svc.config.tts_attempts):
            if _cancelled(svc, job.id):
                raise Cancelled()
            svc.store.resume(job.id)
            tmp = dest.with_name(f".{digest}.{os.getpid()}.{attempt}.mp3")
            last = synthesizer.synthesize(
                text=clip.text,
                voice=voice,
                rate=job.params["rate"],
                dest=tmp,
                timeout=svc.config.tts_timeout,
                register=svc.children,
                job_id=job.id,
                options=options,
            )
            if not last.ok and svc.children.was_killed(job.id):
                last.error_class = "Timeout"
                last.error_line = "watchdog killed the process"
                svc.children.clear(job.id)
            svc.store.add_attempt(
                job.id, clip.id, word_count(clip.text), voice, last.secs,
                last.exit_code, "ok" if last.ok else "FAIL", last.error_class, last.error_line,
            )
            svc.log(job.id, f"{'ok' if last.ok else 'FAIL'} {clip.id} {voice} {last.secs:.1f}s {last.error_class}")
            if last.ok:
                svc.breaker.record(True)
                svc.cache.publish("clips", digest, ".mp3", tmp)
                tmp.unlink(missing_ok=True)
                return {"status": "new", "voice": voice, "digest": digest}
            tmp.unlink(missing_ok=True)
            if last.fatal:
                hint = HINTS.get(last.error_class, "")
                raise ProviderFailed(f"{provider} cannot record clip {clip.id}: {last.error_line}. {hint}".strip())
            pause = svc.breaker.record(False)
            delay = pause if pause else _backoff(svc, attempt)
            if delay and not _heartbeat(svc, job.id, delay):
                raise Cancelled()
        return {
            "status": "empty", "voice": voice, "digest": digest,
            "error": None if last is None else last.error_line,
            "error_class": None if last is None else last.error_class,
        }


def execute_narrate(svc, job) -> None:
    from .timeline import load_beats

    work = Path(job.params["work_dir"])
    beats = load_beats(work / "beats.json")
    clips = []
    from .timeline import plan_clips
    clips = plan_clips(beats, job.params["voice"], job.params["rate"], job.params.get("clip_extra"))
    svc.store.mark_running(job.id, len(clips))
    provider = job.params.get("provider", "edge")
    base_options = dict(job.params.get("provider_options") or {})
    cached, fresh, fallback, empty = [], [], [], []
    digests = {}
    for index, clip in enumerate(clips):
        if _cancelled(svc, job.id):
            raise Cancelled()
        options = {
            **base_options,
            "previous_text": clips[index - 1].text if index > 0 else None,
            "next_text": clips[index + 1].text if index + 1 < len(clips) else None,
        }
        outcome = _synthesize_voice(svc, job, clip, job.params["voice"], options)
        if outcome["status"] == "empty" and job.params.get("allow_fallback_voice") and provider == "edge":
            outcome = _synthesize_voice(svc, job, clip, svc.config.fallback_voice)
            if outcome["status"] in {"cached", "new"}:
                outcome["status"] = "fallback"
        digests[clip.id] = outcome["digest"]
        if outcome["status"] == "cached":
            cached.append(clip.id)
        elif outcome["status"] == "new":
            fresh.append(clip.id)
        elif outcome["status"] == "fallback":
            fallback.append({"id": clip.id, "voice": outcome["voice"]})
        else:
            empty.append({"id": clip.id, "error_class": outcome.get("error_class"), "error": outcome.get("error")})
        svc.store.touch(job.id, index + 1, error=None if not empty else "partial")
    result = {
        "clips_cached": cached,
        "clips_new": fresh,
        "clips_fallback": fallback,
        "clips_empty": empty,
        "work_dir": str(work),
    }
    if empty:
        classes = [item["error_class"] for item in empty if item.get("error_class")]
        common = max(set(classes), key=classes.count) if classes else None
        result["next"] = "Call narrate again with the same arguments to continue the empty clips."
        if common in HINTS:
            result["hint"] = HINTS[common]
        svc.store.finish(job.id, "partial", result=result)
        svc.log(job.id, f"partial empty={len(empty)}")
        return
    wavs = {}
    for clip in clips:
        digest = digests[clip.id]
        mp3 = svc.cache.path("clips", digest, ".mp3")
        wav = mp3.with_suffix(".wav")
        trim_clip(mp3, wav)
        wavs[clip.id] = wav
    published = publish_narration(work, beats, wavs)
    result.update(total=published["total"], sentences=published["sentences"],
                  timing_js=str(work / "timing.js"), narration_wav=str(work / "narration.wav"),
                  narration_srt=str(work / "narration.srt"))
    svc.store.finish(job.id, "succeeded", result=result)
    svc.log(job.id, f"succeeded total={published['total']}")


def _times_of(job) -> list[float]:
    return [float(value) for value in job.params["times"]]


def execute_check_layout(svc, job) -> None:
    from playwright.sync_api import sync_playwright

    work = Path(job.params["work_dir"])
    times = _times_of(job)
    scene_guard(job, work)
    svc.store.mark_running(job.id, len(times))
    grouped: dict[float, list] = {}
    with sync_playwright() as playwright:
        browser, page, errors = open_scene(
            playwright, work, svc.config.fonts_dir, svc.config.ready_timeout_ms, svc.config.frame_timeout_ms,
        )
        seen = 0
        try:
            for index, stamp in enumerate(times):
                if _cancelled(svc, job.id):
                    raise Cancelled()
                fresh: list[dict] = []
                boxes: list[dict] = []
                try:
                    seek(page, stamp, errors)
                    boxes = collect_boxes(page)
                except PageScriptError as exc:
                    fresh = exc.errors
                else:
                    fresh = errors[seen:]
                seen = len(errors)
                grouped[stamp] = classify(boxes, fresh)
                svc.store.touch(job.id, index + 1)
        finally:
            browser.close()
    scene_guard(job, work)
    body = report(times, grouped)
    detail = work / "layout-report.json"
    atomic_write_text(detail, json.dumps(raw_report(times, grouped), ensure_ascii=False, indent=1))
    body["detail"] = str(detail)
    svc.store.finish(job.id, "succeeded", result=body)
    svc.log(job.id, f"layout issues={len(body['issues'])}")


def execute_stills(svc, job) -> None:
    from playwright.sync_api import sync_playwright

    work = Path(job.params["work_dir"])
    times = _times_of(job)
    svc.store.mark_running(job.id, len(times))
    scene_guard(job, work)
    base = {key: job.params[key] for key in ("scene", "timing") if key in job.params}
    base["render"] = job.params.get("render")
    base["chromium"] = job.params.get("chromium")
    pngs = []
    with sync_playwright() as playwright:
        browser, page, errors = open_scene(
            playwright, work, svc.config.fonts_dir, svc.config.ready_timeout_ms, svc.config.frame_timeout_ms,
        )
        try:
            for index, stamp in enumerate(times):
                if _cancelled(svc, job.id):
                    raise Cancelled()
                seek(page, stamp, errors)
                digest = key_of({**base, "t": stamp, "format": "png"})
                dest = work / f"still_{stamp:.3f}.png"
                cached = None if job.params.get("refresh") else svc.cache.has("frames", digest, ".png", minimum=1000)
                if cached:
                    atomic_copy(cached, dest)
                else:
                    dest.write_bytes(page.screenshot(type="png"))
                    scene_guard(job, work)
                    svc.cache.publish("frames", digest, ".png", dest)
                pngs.append(dest)
                svc.store.touch(job.id, index + 1)
        finally:
            browser.close()
    sheets = []
    for offset in range(0, len(pngs), 6):
        group = pngs[offset:offset + 6]
        sheet = work / f"contact-{(offset // 6) + 1:02d}.jpg"
        contact_sheet(group, sheet)
        sheets.append(str(sheet))
    svc.store.finish(job.id, "succeeded", result={
        "stills": [str(path) for path in pngs],
        "contact_sheets": sheets,
    })


def _render_span(svc, job, work: Path, span: tuple[int, int], fps: int, dest: Path, progress: dict) -> None:
    from playwright.sync_api import sync_playwright

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part.mp4")
    scale = float(job.params["chunk_base"].get("scale", 1.0))
    quality = ["-preset", "medium", "-crf", "18"] if scale >= 1 else ["-preset", "veryfast", "-crf", "24"]
    command = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "image2pipe", "-framerate", str(fps), "-c:v", "mjpeg", "-i", "-",
        "-c:v", "libx264", *quality, "-pix_fmt", "yuv420p",
        "-an", str(tmp),
    ]
    encoder = subprocess.Popen(command, stdin=subprocess.PIPE)
    svc.children.add(job.id, encoder)
    try:
        with sync_playwright() as playwright:
            browser, page, errors = open_scene(
                playwright, work, svc.config.fonts_dir, svc.config.ready_timeout_ms, svc.config.frame_timeout_ms, scale,
            )
            try:
                for frame in range(span[0], span[1]):
                    if _cancelled(svc, job.id):
                        raise Cancelled()
                    seek(page, frame / fps, errors)
                    if encoder.stdin is None:
                        raise RuntimeError("ffmpeg stdin closed")
                    encoder.stdin.write(page.screenshot(type="jpeg", quality=job.params["jpeg_quality"]))
                    with progress["lock"]:
                        progress["n"] += 1
                        done = progress["n"]
                    svc.store.touch(job.id, done)
            finally:
                browser.close()
        if encoder.stdin:
            encoder.stdin.close()
        code = encoder.wait(timeout=180)
        if code != 0:
            raise RuntimeError(f"ffmpeg exited {code}")
        scene_guard(job, work)
        os.replace(tmp, dest)
    finally:
        svc.children.discard(job.id, encoder)
        if encoder.poll() is None:
            encoder.kill()
        tmp.unlink(missing_ok=True)


def execute_render(svc, job) -> None:
    work = Path(job.params["work_dir"])
    scene_guard(job, work)
    timing = parse_timing_js((work / "timing.js").read_text(encoding="utf-8"))
    total = float(timing["total"])
    fps = int(job.params["fps"])
    total_frames = frame_count(total, fps)
    if total_frames < 1:
        raise RuntimeError("timeline has no frames")
    per_chunk = max(1, int(svc.config.chunk_seconds * fps))
    spans = chunk_spans(total_frames, per_chunk)
    spec = job.params.get("range")
    draft = bool(job.params.get("draft"))
    # A draft never feeds a later range render: its chunks have another resolution.
    manifest_rows = None if draft else svc.store.load_manifest(str(work), fps)
    if spec and not manifest_rows:
        raise RuntimeError("range render needs a previous full render of this work_dir at the same fps")
    manifest = {(row["i0"], row["i1"]): row for row in (manifest_rows or [])}
    range_frames = seconds_to_frames(spec[0], spec[1], fps, total_frames) if spec else None
    base = job.params["chunk_base"]
    chosen = []
    to_render = []
    range_patched = False
    reused = 0
    from_cache = 0
    for span in spans:
        current = chunk_key(base, span)
        cached = None if job.params.get("refresh") else svc.cache.has("chunks", current, ".mp4", minimum=1000)
        in_range = range_frames is None or overlaps_frames(span, range_frames[0], range_frames[1])
        old = manifest.get(span)
        if not in_range and old and Path(old["path"]).is_file():
            chosen.append(Path(old["path"]))
            reused += 1
            if old.get("hash") != current:
                range_patched = True
            continue
        if cached and not (in_range and job.params.get("refresh")):
            chosen.append(cached)
            from_cache += 1
            continue
        to_render.append((span, current))
        chosen.append(svc.cache.path("chunks", current, ".mp4"))
    already = total_frames - sum(span[1] - span[0] for span, _digest in to_render)
    progress = {"n": already, "lock": threading.Lock()}
    svc.store.mark_running(job.id, total_frames)
    svc.store.touch(job.id, already)
    workers = max(1, min(int(job.params.get("workers") or svc.config.render_workers), len(to_render) or 1))
    if to_render:
        errors: list[BaseException] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(_render_span, svc, job, work, span, fps, svc.cache.path("chunks", digest, ".mp4"), progress)
                for span, digest in to_render
            ]
            for future in futures:
                try:
                    future.result()
                except Exception as exc:
                    errors.append(exc)
        if errors:
            svc.children.kill(job.id)
            raise errors[0]
        for _span, digest in to_render:
            produced = svc.cache.path("chunks", digest, ".mp4")
            svc.store.cache_upsert("chunks", digest, str(produced), produced.stat().st_size)
        svc.cache.evict()
    out = Path(job.params["out"])
    out.parent.mkdir(parents=True, exist_ok=True)
    if sha256_file(work / "narration.wav") != job.params["chunk_base"]["narration"]:
        raise SceneChanged("narration.wav changed after this job was queued; call render again")
    staged = out.with_suffix(".staging.mp4")
    concat_and_mux(chosen, work / "narration.wav", total, staged)
    info = probe_media(staged)
    if info["video_codecs"] != ["h264"] or info["audio_codecs"] != ["aac"]:
        raise RuntimeError(f"expected one h264 and one aac, got {info['video_codecs']} {info['audio_codecs']}")
    if not duration_ok(info["duration"], total):
        raise RuntimeError(f"duration {info['duration']:.3f}s is outside 0.05s of TIMING.total {total:.3f}s")
    os.replace(staged, out)
    srt = work / "narration.srt"
    srt_out = None
    if srt.is_file():
        srt_out = str(out.with_suffix(".srt"))
        atomic_copy(srt, Path(srt_out))
    frames = extract_frames(out, total)
    saved = []
    for span in spans:
        current = chunk_key(base, span)
        path = svc.cache.path("chunks", current, ".mp4")
        if not path.is_file():
            old = manifest.get(span)
            if old and Path(old["path"]).is_file():
                saved.append({"i0": span[0], "i1": span[1], "hash": old["hash"], "path": old["path"]})
                continue
        saved.append({"i0": span[0], "i1": span[1], "hash": current, "path": str(path)})
    if not draft:
        svc.store.save_manifest(str(work), fps, saved)
    svc.store.finish(job.id, "succeeded", result={
        "out": str(out),
        "srt": srt_out,
        "frames": frames,
        "duration": info["duration"],
        "range_patched": range_patched,
        "chunks_rendered": len(to_render),
        "chunks_from_cache": from_cache,
        "chunks_from_previous_render": reused,
        "workers": workers,
        "draft": draft,
    })
    svc.log(job.id, f"render {out} patched={range_patched} rendered={len(to_render)} cached={from_cache} previous={reused}")


DISPATCH = {
    "narrate": execute_narrate,
    "check_layout": execute_check_layout,
    "stills": execute_stills,
    "render": execute_render,
}


def run_job(svc, job) -> None:
    try:
        DISPATCH[job.tool](svc, job)
    except Cancelled:
        svc.log(job.id, "cancelled")
    except Exception as exc:
        current = svc.store.get(job.id)
        if current and current.state not in {"succeeded", "partial", "failed", "cancelled"}:
            message = f"{type(exc).__name__}: {exc}"
            svc.store.finish(job.id, "failed", error=message[:500])
            svc.log(job.id, message[:500])
