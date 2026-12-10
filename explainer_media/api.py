"""HTTP API for the desktop control panel. Agents keep using /mcp.

The panel configures the daemon and watches it; it does not make films. Guards:
- Host must be the loopback address the daemon listens on (blocks DNS rebinding).
- /api/* needs the X-Explainer-Token header (the token file in the data folder). Browsers cannot send it
  cross-site without a CORS preflight, and only the desktop app's origins pass the preflight.
- /previews/* are signed URLs, so an <audio> element can play a voice sample without the token.
"""

import hashlib
import hmac
import logging
import urllib.parse

import anyio
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response

from .agents import agents
from .sensitive import SensitiveText
from .service import Service

log = logging.getLogger("explainer_media.api")

ALLOWED_ORIGINS = {
    "http://tauri.localhost", "https://tauri.localhost", "tauri://localhost",
    "http://localhost:1420", "http://127.0.0.1:1420",
}


def register(mcp, service: Service) -> None:
    port = service.config.port
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
    key = service.api_token.encode("utf-8")

    def sign(name: str) -> str:
        return hmac.new(key, f"preview:{name}".encode("utf-8"), hashlib.sha256).hexdigest()[:32]

    def cors(request: Request, response: Response) -> Response:
        origin = request.headers.get("origin")
        if origin in ALLOWED_ORIGINS:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
        return response

    def guard(request: Request, token: bool = True) -> Response | None:
        if request.headers.get("host") not in hosts:
            return JSONResponse({"error": "unexpected Host header"}, status_code=421)
        if request.method == "OPTIONS":
            origin = request.headers.get("origin")
            if origin not in ALLOWED_ORIGINS:
                return Response(status_code=403)
            return Response(status_code=204, headers={
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": "X-Explainer-Token, Content-Type",
                "Access-Control-Max-Age": "600",
                "Vary": "Origin",
            })
        if token and not hmac.compare_digest(request.headers.get("x-explainer-token", ""), service.api_token):
            return cors(request, JSONResponse({"error": "missing or wrong X-Explainer-Token"}, status_code=401))
        return None

    def route(path: str, methods: list[str]):
        def wrap(handler):
            async def endpoint(request: Request) -> Response:
                blocked = guard(request)
                if blocked is not None:
                    return blocked
                try:
                    body = await handler(request)
                    response = body if isinstance(body, Response) else JSONResponse(body)
                except (ValueError, KeyError, SensitiveText) as exc:
                    message = exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)
                    response = JSONResponse({"error": message}, status_code=400)
                except Exception:
                    log.exception("api %s %s", request.method, request.url.path)
                    response = JSONResponse({"error": "internal error; see the daemon log"}, status_code=500)
                return cors(request, response)
            mcp.custom_route(path, methods=[*methods, "OPTIONS"], include_in_schema=False)(endpoint)
            return handler
        return wrap

    async def json_body(request: Request) -> dict:
        if not (await request.body()):
            return {}
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError("request body must be a JSON object")
        return data

    def run(fn, *args, **kwargs):
        return anyio.to_thread.run_sync(lambda: fn(*args, **kwargs))

    @route("/api/status", ["GET"])
    async def status(request):
        return {**service.status(), "provider": service.config.tts_provider, "data_dir": str(service.config.data_dir)}

    @route("/api/doctor", ["POST"])
    async def doctor(request):
        from .doctor import run_checks

        return await run(run_checks, service.config, service)

    @route("/api/jobs", ["GET"])
    async def jobs(request):
        return service.jobs(request.query_params.get("work_dir") or None, request.query_params.get("state") or None)

    @route("/api/jobs/{job_id}", ["GET"])
    async def job(request):
        return service.job_status(request.path_params["job_id"])

    @route("/api/jobs/{job_id}/cancel", ["POST"])
    async def cancel(request):
        return service.cancel(request.path_params["job_id"])

    @route("/api/settings", ["GET", "PUT"])
    async def settings(request):
        if request.method == "PUT":
            return await run(service.update_settings, await json_body(request))
        return service.settings()

    @route("/api/agents", ["GET"])
    async def agent_list(request):
        return {"agents": await run(agents, port)}

    @route("/api/providers", ["GET"])
    async def providers(request):
        return await run(service.providers)

    @route("/api/providers/{provider}/key", ["PUT", "DELETE"])
    async def provider_key(request):
        provider = request.path_params["provider"]
        if request.method == "DELETE":
            return await run(service.delete_provider_key, provider)
        body = await json_body(request)
        return await run(service.set_provider_key, provider, body.get("api_key", ""))

    @route("/api/providers/elevenlabs/account", ["GET"])
    async def eleven_account(request):
        return await run(service.eleven_account)

    @route("/api/providers/elevenlabs/voices", ["GET"])
    async def eleven_voices(request):
        return {"voices": await run(service.eleven_voices, request.query_params.get("search") or None)}

    @route("/api/providers/elevenlabs/models", ["GET"])
    async def eleven_models(request):
        return {"models": await run(service.eleven_models)}

    edge_cache: dict[str, list] = {}

    @route("/api/providers/edge/voices", ["GET"])
    async def edge_voices(request):
        if "all" not in edge_cache:
            import edge_tts

            voices = await edge_tts.list_voices()
            edge_cache["all"] = sorted(
                ({"voice_id": v["ShortName"], "name": v.get("FriendlyName", v["ShortName"]),
                  "locale": v.get("Locale"), "gender": v.get("Gender")} for v in voices),
                key=lambda v: v["voice_id"],
            )
        locale = (request.query_params.get("locale") or "").lower()
        return {"voices": [v for v in edge_cache["all"] if not locale or (v["locale"] or "").lower().startswith(locale)]}

    @route("/api/providers/{provider}/preview", ["POST"])
    async def preview(request):
        body = await json_body(request)
        path = await run(service.preview_voice, request.path_params["provider"], body.get("voice"), body.get("text"))
        name = path.name
        return {"url": f"http://127.0.0.1:{port}/previews/{urllib.parse.quote(name)}?s={sign(name)}"}

    async def preview_file(request: Request) -> Response:
        blocked = guard(request, token=False)
        if blocked is not None:
            return blocked
        name = request.path_params["name"]
        if "/" in name or "\\" in name or not hmac.compare_digest(sign(name), request.query_params.get("s", "")):
            return Response(status_code=403)
        target = service.config.data_dir / "previews" / name
        if not target.is_file():
            return Response(status_code=404)
        return FileResponse(target, media_type="audio/mpeg", headers={"Cache-Control": "no-cache"})

    mcp.custom_route("/previews/{name}", methods=["GET"], include_in_schema=False)(preview_file)
