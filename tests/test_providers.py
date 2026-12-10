import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from explainer_media import credentials
from explainer_media.config import Config
from explainer_media.elevenlabs import speech_body, speed_of
from explainer_media.server import build_server
from explainer_media.service import Service
from explainer_media.versions import Versions

from test_service import _beats

VERSIONS = Versions("1.2.0", "test", "chromium-test", "ffmpeg-test")
GOOD_KEY = "sk_test_0123456789abcdef0123456789abcdef"
VOICE = "21m00Tcm4TlvDq8ikWAM"


@pytest.fixture(scope="module")
def mp3(tmp_path_factory) -> bytes:
    path = tmp_path_factory.mktemp("audio") / "tone.mp3"
    subprocess.check_call(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0:d=0.1", "-f", "lavfi", "-i",
         "sine=frequency=330:duration=0.4", "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1",
         "-c:a", "libmp3lame", "-q:a", "9", str(path)],
        stdout=subprocess.DEVNULL,
    )
    return path.read_bytes()


class FakeEleven:
    """Just enough of the ElevenLabs API to exercise the client: auth, quota, voices, speech."""

    def __init__(self, audio: bytes):
        self.audio = audio
        self.requests: list[dict] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, body, kind="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _authorized(self):
                if self.headers.get("xi-api-key") != GOOD_KEY:
                    self._send(401, {"detail": {"status": "invalid_api_key", "message": "Invalid API key"}})
                    return False
                return True

            def do_GET(self):
                if not self._authorized():
                    return
                if self.path.startswith("/v1/user/subscription"):
                    self._send(200, {"tier": "creator", "status": "active", "character_count": 1200,
                                     "character_limit": 100000, "next_character_count_reset_unix": 1798761600})
                elif self.path.startswith("/v2/voices"):
                    self._send(200, {"voices": [{"voice_id": VOICE, "name": "Rachel", "category": "premade",
                                                 "labels": {"accent": "american"}, "preview_url": None}],
                                     "has_more": False, "next_page_token": None})
                else:
                    self._send(404, {"detail": {"status": "not_found", "message": self.path}})

            def do_POST(self):
                if not self._authorized():
                    return
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append({"path": self.path, "body": body})
                if VOICE not in self.path:
                    self._send(404, {"detail": {"status": "voice_not_found", "message": "voice not found"}})
                elif "QUOTA" in body["text"]:
                    self._send(401, {"detail": {"status": "quota_exceeded", "message": "quota used up"}})
                else:
                    self._send(200, fake.audio, "audio/mpeg")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


class MemoryKeyring:
    def __init__(self):
        self.store = {}

    def get_password(self, service, name):
        return self.store.get((service, name))

    def set_password(self, service, name, value):
        self.store[(service, name)] = value

    def delete_password(self, service, name):
        self.store.pop((service, name), None)


@pytest.fixture
def eleven(mp3):
    fake = FakeEleven(mp3)
    yield fake
    fake.close()


@pytest.fixture
def ring(monkeypatch):
    memory = MemoryKeyring()
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setattr(credentials, "_keyring", lambda: memory)
    return memory


@pytest.fixture
def svc(tmp_path, eleven, ring):
    cfg = Config(data_dir=tmp_path / "data", elevenlabs_base_url=eleven.url, tts_attempts=2, backoff=(0,), circuit_pause=0)
    return Service(cfg, versions=VERSIONS)


def test_speed_maps_rate_into_the_allowed_range():
    assert speed_of("+0%") == 1.0
    assert speed_of("+10%") == 1.1
    assert speed_of("+50%") == 1.2
    assert speed_of("-60%") == 0.7


def test_stitching_is_sent_only_to_models_that_take_it():
    options = {"model": "eleven_multilingual_v2", "previous_text": "A.", "next_text": "C."}
    assert speech_body("B.", "+0%", options)["previous_text"] == "A."
    assert "previous_text" not in speech_body("B.", "+0%", {**options, "model": "eleven_v3"})


def test_key_is_validated_then_kept_in_the_keyring(svc, ring):
    with pytest.raises(ValueError, match="refused the key"):
        svc.set_provider_key("elevenlabs", "sk_wrong_0000000000000000000000000000")
    saved = svc.set_provider_key("elevenlabs", GOOD_KEY)
    assert saved["account"]["tier"] == "creator"
    assert saved["key_hint"] == "…cdef"
    assert ring.store[("explainer-media", "elevenlabs")] == GOOD_KEY
    row = next(p for p in svc.providers()["providers"] if p["id"] == "elevenlabs")
    assert row["key_set"] and row["key_source"] == "keyring" and GOOD_KEY not in json.dumps(row)


def test_switching_provider_records_with_elevenlabs_and_persists(svc, eleven, tmp_path):
    svc.set_provider_key("elevenlabs", GOOD_KEY)
    svc.update_settings({"tts_provider": "elevenlabs", "elevenlabs_voice": VOICE, "elevenlabs_voice_name": "Rachel"})
    assert json.loads((svc.config.data_dir / "settings.json").read_text(encoding="utf-8"))["tts_provider"] == "elevenlabs"
    work = tmp_path / "film"
    _beats(work, ("First sentence here.", "Second sentence here."))
    job = svc.narrate(str(work))
    svc.drain()
    done = svc.job_status(job["job_id"])
    assert done["state"] == "succeeded", done
    assert [r["body"]["model_id"] for r in eleven.requests] == ["eleven_multilingual_v2"] * 2
    assert eleven.requests[0]["body"]["next_text"] == "Second sentence here."
    assert (work / "narration.wav").is_file()
    again = Config(data_dir=svc.config.data_dir)
    again.apply(json.loads(svc.config.settings_path().read_text(encoding="utf-8")), "settings")
    assert again.elevenlabs_voice == VOICE


def test_quota_error_fails_fast_with_a_hint(svc, eleven, tmp_path):
    svc.set_provider_key("elevenlabs", GOOD_KEY)
    work = tmp_path / "film"
    _beats(work, ("QUOTA will run out here.",))
    job = svc.narrate(str(work), provider="elevenlabs", voice=VOICE)
    svc.drain()
    done = svc.job_status(job["job_id"])
    assert done["state"] == "failed"
    assert "quota" in done["last_error"].lower()
    assert len(eleven.requests) == 1  # no retries on a fatal error


def test_narrate_with_elevenlabs_needs_key_and_voice(svc, tmp_path):
    work = tmp_path / "film"
    _beats(work, ("Hello there friend.",))
    with pytest.raises(ValueError, match="no ElevenLabs voice"):
        svc.narrate(str(work), provider="elevenlabs")
    with pytest.raises(ValueError, match="API key"):
        svc.narrate(str(work), provider="elevenlabs", voice=VOICE)


def test_settings_reject_bad_values_and_env_locked_keys(svc, monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="tts_provider"):
        svc.update_settings({"tts_provider": "polly"})
    with pytest.raises(ValueError, match="between 0 and 1"):
        svc.update_settings({"elevenlabs_stability": 2})
    with pytest.raises(ValueError, match="not editable"):
        svc.update_settings({"port": 9999})
    monkeypatch.setenv("EXPLAINER_MEDIA_TTS_PROVIDER", "edge")
    monkeypatch.setenv("EXPLAINER_MEDIA_DATA", str(tmp_path / "data"))
    locked = Config.load(tmp_path / "none.toml")
    assert locked.source_of("tts_provider") == "environment"


def test_microsoft_clip_keys_are_unchanged_by_providers():
    from explainer_media.hashing import key_of
    from explainer_media.timeline import clip_key

    assert clip_key("Hi.", "en-US-AndrewNeural", "+0%") == key_of({"text": "Hi.", "voice": "en-US-AndrewNeural", "rate": "+0%"})


# ---- HTTP API -----------------------------------------------------------------------------

@pytest.fixture
def api(svc):
    app = build_server(svc).streamable_http_app()
    client = TestClient(app, base_url="http://127.0.0.1:3196")
    client.headers["host"] = "127.0.0.1:3196"
    return client


def test_api_needs_the_token_and_the_loopback_host(api, svc):
    assert api.get("/api/status").status_code == 401
    ok = api.get("/api/status", headers={"x-explainer-token": svc.api_token})
    assert ok.status_code == 200 and ok.json()["provider"] == "edge"
    rebound = api.get("/api/status", headers={"x-explainer-token": svc.api_token, "host": "evil.example:3196"})
    assert rebound.status_code == 421


def test_api_preflight_only_for_the_desktop_origins(api):
    allowed = api.options("/api/settings", headers={"origin": "http://tauri.localhost", "access-control-request-method": "PUT"})
    assert allowed.status_code == 204
    assert allowed.headers["access-control-allow-origin"] == "http://tauri.localhost"
    assert api.options("/api/settings", headers={"origin": "https://evil.example"}).status_code == 403


def test_api_settings_and_errors_round_trip(api, svc):
    headers = {"x-explainer-token": svc.api_token}
    bad = api.put("/api/settings", json={"tts_provider": "polly"}, headers=headers)
    assert bad.status_code == 400 and "tts_provider" in bad.json()["error"]
    good = api.put("/api/settings", json={"default_rate": "+5%"}, headers=headers)
    assert good.json()["values"]["default_rate"] == "+5%"
    assert good.json()["sources"]["default_rate"] == "settings"


def test_voice_preview_is_served_by_signed_url(api, svc, eleven):
    svc.set_provider_key("elevenlabs", GOOD_KEY)
    headers = {"x-explainer-token": svc.api_token}
    made = api.post("/api/providers/elevenlabs/preview", json={"voice": VOICE}, headers=headers)
    assert made.status_code == 200, made.text
    url = made.json()["url"].replace("http://127.0.0.1:3196", "")
    audio = api.get(url)
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/mpeg"
    assert api.get(url.split("?")[0] + "?s=0000").status_code == 403


def test_api_cancel_and_no_production_routes(api, svc, tmp_path):
    work = tmp_path / "film"
    _beats(work, ("Hello there friend.",))
    queued = svc.narrate(str(work))
    headers = {"x-explainer-token": svc.api_token}
    cancelled = api.post(f"/api/jobs/{queued['job_id']}/cancel", headers=headers)
    assert cancelled.json()["state"] == "cancelled"
    assert api.get("/api/jobs/nope", headers=headers).status_code == 400
    assert api.post("/api/tools/render", json={}, headers=headers).status_code in {404, 405}


def test_agents_report_registration_without_editing(tmp_path):
    from explainer_media.agents import agents

    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "config.toml").write_text(
        '[mcp_servers.explainer-media]\nurl = "http://127.0.0.1:3196/mcp"\nenabled = true\n', encoding="utf-8")
    (tmp_path / ".grok").mkdir()
    (tmp_path / ".grok" / "config.toml").write_text(
        '[mcp_servers.explainer-media]\nurl = "http://127.0.0.1:4000/mcp"\n', encoding="utf-8")
    (tmp_path / ".claude.json").write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    rows = {row["id"]: row for row in agents(3196, home=tmp_path)}
    assert rows["codex"]["registered"] and "problem" not in rows["codex"]
    assert rows["grok"]["registered"] and "4000" in rows["grok"]["problem"]
    assert rows["claude"]["installed"] and not rows["claude"]["registered"]
    assert "claude mcp add" in rows["claude"]["snippet"]
    assert before == {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
