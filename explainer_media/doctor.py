"""Environment checks. Each failed check names the command that fixes it."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import SERVICE_VERSION
from .config import Config, default_config_path
from .versions import chromium_version, edge_tts_version, tool_version

MIN_EDGE_TTS = (7, 4)
EXAMPLE = Path(__file__).resolve().parent / "examples" / "minimal"

CHROMIUM_PROBE = (
    "from playwright.sync_api import sync_playwright\n"
    "with sync_playwright() as p:\n"
    "    b = p.chromium.launch()\n"
    "    print(b.version)\n"
    "    b.close()\n"
)


def _check(name: str, ok: bool, detail: str, fix: str = "", warn: bool = False) -> dict:
    row = {"name": name, "status": "ok" if ok else ("warn" if warn else "fail"), "detail": detail}
    if not ok and fix:
        row["fix"] = fix
    return row


def _version_tuple(text: str) -> tuple:
    parts = []
    for piece in text.split(".")[:2]:
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def run_checks(config: Config, service=None) -> dict:
    checks = []
    py = ".".join(str(part) for part in sys.version_info[:3])
    checks.append(_check("python", sys.version_info >= (3, 11), f"{py} at {sys.executable}", "Use Python 3.11 or newer."))
    cpus = os.cpu_count() or 1
    checks.append(_check("cpu", True, f"{cpus} logical CPUs; render_workers default {config.render_workers} "
                                      f"(render takes workers from 1 to {cpus} per call)", ""))

    edge = edge_tts_version()
    command = config.edge_tts_exe or f"{sys.executable} -m edge_tts"
    edge_ok = edge != "unknown" and _version_tuple(edge) >= MIN_EDGE_TTS
    checks.append(_check(
        "edge-tts", edge_ok, f"{edge} via {command}",
        f'"{sys.executable}" -m pip install -U edge-tts (older versions get 403 from Microsoft)',
    ))

    for name, command_name in (("ffmpeg", config.ffmpeg), ("ffprobe", config.ffprobe)):
        found = tool_version(command_name)
        checks.append(_check(
            name, found not in {"missing", "unknown"}, f"{found} ({command_name})",
            f"Install {name} and put it on PATH, or set EXPLAINER_MEDIA_{name.upper()} to its full path.",
        ))

    try:
        probe = subprocess.run([sys.executable, "-c", CHROMIUM_PROBE], capture_output=True, text=True, timeout=60)
        launched = probe.returncode == 0
        detail = probe.stdout.strip() if launched else (probe.stderr.strip().splitlines() or ["no output"])[-1][:200]
    except subprocess.TimeoutExpired:
        launched, detail = False, "Chromium did not start within 60 s"
    checks.append(_check(
        "chromium", launched, f"{detail} ({chromium_version()})",
        f'"{sys.executable}" -m playwright install chromium',
    ))

    fonts = config.fonts_dir / "fonts.css"
    checks.append(_check("fonts", fonts.is_file(), str(config.fonts_dir), "Reinstall the package, or fix EXPLAINER_MEDIA_FONTS."))

    try:
        config.data_dir.mkdir(parents=True, exist_ok=True)
        probe_file = config.data_dir / ".doctor"
        probe_file.write_text("ok", encoding="utf-8")
        probe_file.unlink()
        writable = True
    except OSError as exc:
        writable = False
        detail = str(exc)
    checks.append(_check(
        "data_dir", writable, str(config.data_dir) if writable else detail,
        "Set EXPLAINER_MEDIA_DATA to a writable folder.",
    ))

    config_path = default_config_path()
    checks.append(_check(
        "config", True, f"{config_path} ({'found' if config_path.is_file() else 'not present, defaults in use'})",
    ))

    if service is not None:
        cache = service.store.cache_stats()
        checks.append(_check("cache", True, f"{cache['entries']} entries, {cache['bytes'] / 1024 ** 2:.0f} MiB of "
                                            f"{config.cache_limit_bytes / 1024 ** 3:.1f} GiB"))

    return {
        "version": SERVICE_VERSION,
        "ok": all(row["status"] != "fail" for row in checks),
        "checks": checks,
    }


def smoke(config: Config) -> dict:
    """Run the bundled example through every picture step in a throwaway folder. Nothing is sent to Microsoft."""
    from .service import Service

    steps = []
    with tempfile.TemporaryDirectory(prefix="explainer-media-smoke-") as tmp:
        root = Path(tmp)
        work = root / "film"
        shutil.copytree(EXAMPLE, work)
        local = Config(**{**config.__dict__, "data_dir": root / "data"})
        svc = Service(local)

        def step(name, call):
            started = time.perf_counter()
            body = call()
            if body.get("state") not in {"succeeded"}:
                svc.drain()
                body = svc.job_status(body["job_id"])
            steps.append({"step": name, "state": body["state"], "secs": round(time.perf_counter() - started, 1),
                          "error": body.get("last_error")})
            return body

        try:
            timing = step("draft_timing", lambda: svc.draft_timing(str(work)))
            total = timing["result"]["total"]
            subprocess.check_call(
                [config.ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
                 "-t", f"{total:.3f}", str(work / "narration.wav")],
                stdout=subprocess.DEVNULL,
            )
            layout = step("check_layout", lambda: svc.check_layout(str(work), mode="gate"))
            if layout["state"] == "succeeded":
                steps[-1]["problems"] = layout["result"]["problems"]
            step("stills", lambda: svc.stills(str(work), times=[0.5, total - 0.5]))
            rendered = step("render", lambda: svc.render(str(work), str(root / "out" / "smoke.mp4"), fps=10))
            if rendered["state"] == "succeeded":
                steps[-1]["duration"] = rendered["result"]["duration"]
        except Exception as exc:
            steps.append({"step": "smoke", "state": "failed", "secs": 0, "error": f"{type(exc).__name__}: {exc}"})
        finally:
            svc.close()
    return {"ok": all(row["state"] == "succeeded" for row in steps), "steps": steps}
