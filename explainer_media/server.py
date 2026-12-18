"""MCP endpoint. Jobs live in SQLite, so the HTTP session can end without stopping them."""

import functools
import re
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response

from .api import register as register_api
from .config import Config
from .doctor import run_checks
from .sensitive import SensitiveText
from .service import Service

INSTRUCTIONS = """\
Local explainer media daemon. It turns a work folder into narration, stills, layout reports, and an MP4.

Work folder (absolute path, passed as work_dir):
- beats.json: [{"id": "hook", "s": [{"sub": "Subtitle text.", "say": "optional spoken form", "pause_after": 0.4}]}]
- scene.html: loads timing.js, defines a global seek(t) that draws the frame at t seconds, and sets
  window.READY = true once fonts are loaded. Viewport 1920x1080. Keep readable boxes above y=930 (subtitle zone).
- timing.js (written by draft_timing or narrate): window.TIMING = {total, beats: [{id, start, end, s: [{start, end, sub}]}]}.

Order: draft_timing -> build scene.html -> check_layout and stills (mode='gate') -> narrate -> render.
narrate, stills, check_layout, and render return a job_id at once. Poll job_status until the state is
succeeded, partial, failed, or cancelled. Narration and pictures run in separate lanes.
The same inputs return the same job and reuse cached clips, frames, and chunks. refresh=true skips the cache.
Narration text is sent to the chosen provider: Microsoft (edge-tts) or ElevenLabs. Internal hosts, private IPs, emails, and token-like strings are rejected
unless allow_sensitive=true. The fallback voice is used only when allow_fallback_voice=true.
Run doctor when a job fails for reasons outside the work folder.
Before every render, ask the user how many logical CPU cores (workers) this render may use, and pass the answer as
workers; doctor reports the logical CPUs of this machine. draft=true renders a quick review copy (half resolution,
at most 15 fps) that never feeds a later range render; write it inside the work folder, not to the delivery path."""

WorkDir = Annotated[str, Field(description="Absolute path of the film's work folder (holds beats.json, scene.html, timing.js).")]
Refresh = Annotated[bool, Field(description="Ignore cached results for this call and produce them again.")]
Times = Annotated[list[float] | None, Field(description="Seconds on the timeline to inspect. Overrides mode.")]
Mode = Annotated[str | None, Field(description="'gate': start of every beat + 0.3 s, end of every sentence, end of every beat - 0.6 s.")]
JobId = Annotated[str, Field(description="job_id returned by narrate, stills, check_layout, or render.")]

EXPECTED = (ValueError, KeyError, FileNotFoundError, SensitiveText)


def _tool_errors(fn):
    """Expected failures reach the agent with their message. The SDK hides the text of anything else."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except EXPECTED as exc:
            message = exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)
            raise ToolError(message) from exc
    return wrapper


def build_server(service: Service) -> MCPServer:
    mcp = MCPServer(
        "explainer-media",
        title="Explainer Media Service",
        instructions=INSTRUCTIONS,
        version=service.versions.service,
    )

    @mcp.custom_route("/health", methods=["GET"], include_in_schema=False)
    async def health(_request: Request) -> Response:
        return JSONResponse(service.status())

    @mcp.custom_route("/fonts/{name}", methods=["GET"], include_in_schema=False)
    async def font(request: Request) -> Response:
        name = request.path_params["name"]
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
            return Response(status_code=404)
        path = (service.config.fonts_dir / name).resolve()
        if path.parent != service.config.fonts_dir.resolve() or not path.is_file():
            return Response(status_code=404)
        media = "text/css" if name.endswith(".css") else "font/woff2"
        return FileResponse(path, media_type=media)

    register_api(mcp, service)

    @mcp.tool(description="Write an estimated timing.js from beats.json at 2.6 words per second, so the scene can be "
                          "built before narration exists. Synchronous.")
    @_tool_errors
    def draft_timing(work_dir: WorkDir) -> dict:
        return service.draft_timing(work_dir)

    @mcp.tool(description="Record every missing narration clip with edge-tts, then write timing.js, narration.wav, and "
                          "narration.srt from the real clip lengths. Clips are cached by text, voice, and rate, so an "
                          "edited sentence is the only one recorded again. Returns a job_id. A partial result lists "
                          "empty clips; call again with the same arguments to continue them.")
    @_tool_errors
    def narrate(
        work_dir: WorkDir,
        voice: Annotated[str | None, Field(description="Microsoft voice name such as en-US-AndrewNeural, or an ElevenLabs voice_id. Default from Settings.")] = None,
        rate: Annotated[str | None, Field(description="Speaking rate such as +0%, +10%, -5%. Default from config.")] = None,
        allow_fallback_voice: Annotated[bool, Field(description="Record clips that keep failing with the fallback voice.")] = False,
        allow_sensitive: Annotated[bool, Field(description="Send text that the privacy scanner rejects anyway.")] = False,
        refresh: Refresh = False,
        provider: Annotated[str | None, Field(description="'edge' (Microsoft) or 'elevenlabs'. Default: the provider chosen in Settings.")] = None,
    ) -> dict:
        return service.narrate(work_dir, voice, rate, allow_fallback_voice, allow_sensitive, refresh, provider)

    @mcp.tool(description="State, progress, attempt count, last error, and the result of one job.")
    @_tool_errors
    def job_status(job_id: JobId) -> dict:
        return service.job_status(job_id)

    @mcp.tool(description="Recent jobs without their results, plus cache size and entry count.")
    @_tool_errors
    def jobs(
        work_dir: Annotated[str | None, Field(description="Only jobs for this work folder.")] = None,
        state: Annotated[str | None, Field(description="queued, running, stalled, succeeded, partial, failed, or cancelled.")] = None,
    ) -> dict:
        return service.jobs(work_dir, state)

    @mcp.tool(description="Stop a queued or running job and kill its child processes.")
    @_tool_errors
    def cancel(job_id: JobId) -> dict:
        return service.cancel(job_id)

    @mcp.tool(description="TTS attempts grouped by error class, failure time versus success time, and hour, with a "
                          "hint for each known error class.")
    @_tool_errors
    def failure_report(
        since: Annotated[str | None, Field(description="ISO time, or a span such as 2h or 1d.")] = None,
        voice: Annotated[str | None, Field(description="Only attempts with this voice.")] = None,
    ) -> dict:
        return service.failure_report(since, voice)

    @mcp.tool(description="PNG stills at the given times, or mode='gate', plus 2x3 contact sheets "
                          "(contact-01.jpg, ...) in the work folder. Returns a job_id.")
    @_tool_errors
    def stills(work_dir: WorkDir, times: Times = None, mode: Mode = None, refresh: Refresh = False) -> dict:
        return service.stills(work_dir, times, mode, refresh)

    @mcp.tool(description="Measure element boxes for collisions, the subtitle zone (y > 930), boxes cut by the frame "
                          "edge, clipped text, and page errors. Dimmed elements (effective opacity < 0.35), elements "
                          "fully off camera, and anything inside [data-layout-ignore] are skipped. Problems are grouped "
                          "with the times they occur; per-time detail goes to layout-report.json. Returns a job_id.")
    @_tool_errors
    def check_layout(work_dir: WorkDir, times: Times = None, mode: Mode = None, refresh: Refresh = False) -> dict:
        return service.check_layout(work_dir, times, mode, refresh)

    @mcp.tool(description="Render scene.html with narration.wav to an H.264/AAC MP4 and copy narration.srt beside it. "
                          "range re-renders only the 10 s chunks it overlaps and needs a previous full render; render "
                          "again without range before delivering when the result says range_patched. Returns a job_id.")
    @_tool_errors
    def render(
        work_dir: WorkDir,
        out: Annotated[str, Field(description="Absolute path of the .mp4 to write. Its folder is created if missing.")],
        fps: Annotated[int, Field(description="Frames per second, 1 to 60.")] = 30,
        range: Annotated[str | None, Field(description="'start-end' in seconds, such as '12.5-40'.")] = None,
        refresh: Refresh = False,
        workers: Annotated[int | None, Field(description="Parallel render workers, 1 to the logical CPUs of this machine. "
                                                         "Ask the user before each render; omitted uses the render_workers setting.")] = None,
        draft: Annotated[bool, Field(description="Quick review copy: half resolution, at most 15 fps, faster encode.")] = False,
    ) -> dict:
        return service.render(work_dir, out, fps=fps, range=range, refresh=refresh, workers=workers, draft=draft)

    @mcp.tool(description="Check this daemon's environment: edge-tts version, ffmpeg, ffprobe, Chromium, fonts, data "
                          "folder, and config. Each failed check names its fix.")
    @_tool_errors
    def doctor() -> dict:
        return run_checks(service.config, service)

    return mcp


def serve(config: Config | None = None) -> None:
    cfg = config or Config.load()
    cfg.require_loopback()
    service = Service(cfg, background=True)
    build_server(service).run(
        transport="streamable-http",
        host=cfg.host,
        port=cfg.port,
        stateless_http=True,
        json_response=True,
    )
