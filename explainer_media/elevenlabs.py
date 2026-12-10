"""ElevenLabs text-to-speech over HTTPS. One request per clip, like the edge-tts path.

Standard library only, so the provider adds no dependency.
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .tts import Attempt

DEFAULT_MODEL = "eleven_multilingual_v2"
# Shown before a key is set. With a key, the account's /v1/models list is used instead.
MODELS = [
    {"model_id": "eleven_multilingual_v2", "name": "Eleven Multilingual v2", "note": "Most stable for long-form narration"},
    {"model_id": "eleven_v4", "name": "Eleven v4", "note": "Flagship, most expressive"},
    {"model_id": "eleven_v3", "name": "Eleven v3", "note": "Expressive, 5,000 characters per request"},
    {"model_id": "eleven_flash_v2_5", "name": "Eleven Flash v2.5", "note": "Fast and cheaper"},
    {"model_id": "eleven_turbo_v2_5", "name": "Eleven Turbo v2.5", "note": "Fast, multilingual"},
]
# previous_text/next_text keep intonation continuous across sentence clips. Not sent to these model families.
NO_STITCHING = ("eleven_v3", "eleven_v4")
# Failures that another attempt cannot fix.
FATAL_CODES = {"missing_api_key", "invalid_api_key", "quota_exceeded", "missing_permissions", "voice_not_found",
               "payment_required", "detected_unusual_activity", "unauthorized"}


class ElevenLabsError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message
        super().__init__(f"ElevenLabs {status} {code}: {message}")

    @property
    def fatal(self) -> bool:
        return self.code in FATAL_CODES or self.status in {400, 401, 402, 403, 404, 422}

    @property
    def error_class(self) -> str:
        if self.code in {"quota_exceeded", "payment_required"} or self.status == 402:
            return "ElevenLabsQuota"
        if self.status in {401, 403}:
            return "ElevenLabsAuth"
        if self.code == "voice_not_found" or self.status == 404:
            return "ElevenLabsVoice"
        if self.status == 429:
            return "429"
        if self.status in {400, 422}:
            return "ElevenLabsRequest"
        if self.status == 0:
            return "Timeout" if self.code == "timeout" else "ClientConnectorError"
        return "503" if self.status >= 500 else "other"


def _detail(raw: bytes) -> tuple[str, str]:
    try:
        body = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return "unknown", raw.decode("utf-8", errors="replace")[:200]
    detail = body.get("detail", body) if isinstance(body, dict) else body
    if isinstance(detail, dict):
        return str(detail.get("status") or detail.get("code") or "unknown"), str(detail.get("message") or detail)[:300]
    if isinstance(detail, list) and detail:
        first = detail[0] if isinstance(detail[0], dict) else {"msg": str(detail[0])}
        where = ".".join(str(part) for part in first.get("loc", []))
        return "validation_error", f"{where}: {first.get('msg', '')}".strip(": ")[:300]
    return "unknown", str(detail)[:300]


def speed_of(rate: str) -> float:
    """edge-tts style rate (+10%) to ElevenLabs speed, which accepts 0.7 to 1.2."""
    try:
        value = 1 + int(rate.rstrip("%")) / 100
    except (ValueError, AttributeError):
        value = 1.0
    return round(min(1.2, max(0.7, value)), 2)


class ElevenLabsClient:
    def __init__(self, base_url: str, key_getter):
        self.base_url = base_url.rstrip("/")
        self.key_getter = key_getter

    def _key(self, key: str | None = None) -> str:
        value = key or self.key_getter()
        if not value:
            raise ElevenLabsError(401, "missing_api_key", "no ElevenLabs API key is set; add it in Settings")
        return value

    def request(self, method: str, path: str, *, body=None, params=None, timeout: float = 30,
                key: str | None = None, accept: str = "application/json") -> bytes:
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"xi-api-key": self._key(key), "Accept": accept}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            code, message = _detail(exc.read())
            raise ElevenLabsError(exc.code, code, message) from None
        except urllib.error.URLError as exc:
            raise ElevenLabsError(0, "connection", str(exc.reason)) from None
        except TimeoutError:
            raise ElevenLabsError(0, "timeout", f"no answer within {timeout:.0f} s") from None

    def _json(self, method: str, path: str, **kwargs):
        return json.loads(self.request(method, path, **kwargs).decode("utf-8"))

    def subscription(self, key: str | None = None) -> dict:
        data = self._json("GET", "/v1/user/subscription", key=key)
        reset = data.get("next_character_count_reset_unix")
        return {
            "tier": data.get("tier"),
            "status": data.get("status"),
            "character_count": data.get("character_count"),
            "character_limit": data.get("character_limit"),
            "next_reset": datetime.fromtimestamp(reset, timezone.utc).isoformat() if reset else None,
        }

    def voices(self, search: str | None = None, pages: int = 5) -> list[dict]:
        found, token = [], None
        for _ in range(pages):
            data = self._json("GET", "/v2/voices", params={"page_size": 100, "search": search, "next_page_token": token})
            for voice in data.get("voices", []):
                found.append({
                    "voice_id": voice.get("voice_id"),
                    "name": voice.get("name"),
                    "category": voice.get("category"),
                    "labels": voice.get("labels") or {},
                    "description": voice.get("description"),
                    "preview_url": voice.get("preview_url"),
                })
            token = data.get("next_page_token")
            if not data.get("has_more") or not token:
                break
        return found

    def models(self) -> list[dict]:
        data = self._json("GET", "/v1/models")
        rows = []
        for model in data if isinstance(data, list) else []:
            if model.get("can_do_text_to_speech") is False:
                continue
            rows.append({
                "model_id": model.get("model_id"),
                "name": model.get("name"),
                "note": model.get("description") or "",
                "languages": len(model.get("languages") or []),
            })
        return rows

    def speech(self, voice_id: str, body: dict, timeout: float) -> bytes:
        path = f"/v1/text-to-speech/{urllib.parse.quote(voice_id, safe='')}"
        return self.request("POST", path, body=body, params={"output_format": "mp3_44100_128"},
                            timeout=timeout, accept="audio/mpeg")


def speech_body(text: str, rate: str, options: dict) -> dict:
    model = options.get("model") or DEFAULT_MODEL
    body = {
        "text": text,
        "model_id": model,
        "voice_settings": {
            "stability": float(options.get("stability", 0.5)),
            "similarity_boost": float(options.get("similarity", 0.75)),
            "style": float(options.get("style", 0.0)),
            "speed": speed_of(rate),
            "use_speaker_boost": True,
        },
    }
    if options.get("language"):
        body["language_code"] = options["language"]
    if not model.startswith(NO_STITCHING):
        if options.get("previous_text"):
            body["previous_text"] = options["previous_text"]
        if options.get("next_text"):
            body["next_text"] = options["next_text"]
    return body


class ElevenLabsSynthesizer:
    def __init__(self, client: ElevenLabsClient):
        self.client = client

    def synthesize(self, *, text: str, voice: str, rate: str, dest: Path, timeout: float,
                   register=None, job_id: str = "", options: dict | None = None) -> Attempt:
        dest.parent.mkdir(parents=True, exist_ok=True)
        started = time.perf_counter()
        try:
            audio = self.client.speech(voice, speech_body(text, rate, options or {}), timeout=timeout)
        except ElevenLabsError as exc:
            return Attempt(
                ok=False, exit_code=str(exc.status), secs=round(time.perf_counter() - started, 3),
                error_class=exc.error_class, error_line=f"{exc.status} {exc.code}: {exc.message}"[:200],
                voice=voice, fatal=exc.fatal,
            )
        dest.write_bytes(audio)
        ok = len(audio) > 1000
        if not ok:
            dest.unlink(missing_ok=True)
        return Attempt(
            ok=ok, exit_code="200", secs=round(time.perf_counter() - started, 3),
            error_class="none" if ok else "NoAudioReceived", error_line="" if ok else "empty audio", voice=voice,
        )
