"""One edge-tts CLI process per clip. A long-lived Python session is what stalled."""

import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ERROR_PATTERNS = (
    "NoAudioReceived",
    "WSServerHandshakeError",
    "403",
    "429",
    "503",
    "Timeout",
    "ClientConnectorError",
    "ServerDisconnected",
    "ConnectionReset",
    "UnexpectedResponse",
    "SSL",
)

HINTS = {
    "WSServerHandshakeError": "Microsoft refused the websocket handshake. A 403 here usually means edge-tts is "
                              "too old: upgrade it in the daemon's environment and run `explainer-media doctor`.",
    "403": "Microsoft returned 403. Upgrade edge-tts in the daemon's environment.",
    "429": "Rate limited by the provider. Wait a few minutes, then call narrate again.",
    "NoAudioReceived": "The voice sometimes returns no audio. Calling narrate again continues the empty clips; "
                       "allow_fallback_voice=true uses the fallback voice for clips that keep failing.",
    "ClientConnectorError": "No connection to speech.platform.bing.com. Check the network or proxy.",
    "Timeout": "The provider did not answer within the timeout.",
    "ElevenLabsAuth": "ElevenLabs rejected the API key or it lacks text-to-speech permission. Set a valid key in Settings.",
    "ElevenLabsQuota": "The ElevenLabs character quota is used up. Wait for the reset, upgrade the plan, or switch provider.",
    "ElevenLabsVoice": "The ElevenLabs voice_id does not exist in this account. Pick a voice in Settings.",
    "ElevenLabsRequest": "ElevenLabs refused the request (bad model, language, or text). The error line names the field.",
    "503": "The provider had a server error. Calling narrate again usually works.",
}


def error_class(err: str) -> str:
    lowered = err.lower()
    for pattern in ERROR_PATTERNS:
        if pattern.lower() in lowered:
            return pattern
    return "other" if err.strip() else "none"


def edge_tts_command(exe: str | None = None) -> list[str]:
    """The edge-tts in this Python environment, unless a path is configured.

    PATH lookup found an older copy from another tool's venv, and that copy got 403 from Microsoft.
    """
    if exe:
        return [exe]
    return [sys.executable, "-m", "edge_tts"]


@dataclass
class Attempt:
    ok: bool
    exit_code: str
    secs: float
    error_class: str
    error_line: str
    voice: str
    # True when another attempt cannot help (bad key, quota, unknown voice).
    fatal: bool = False


class EdgeTtsSynthesizer:
    def __init__(self, exe: str | None = None):
        self.command = edge_tts_command(exe)

    def synthesize(self, *, text: str, voice: str, rate: str, dest: Path, timeout: float,
                   register=None, job_id: str = "", options: dict | None = None) -> Attempt:
        dest.parent.mkdir(parents=True, exist_ok=True)
        text_file = dest.with_suffix(".txt")
        text_file.write_text(text, encoding="utf-8")
        command = [*self.command, "--voice", voice, "--rate", rate, "--file", str(text_file), "--write-media", str(dest)]
        started = time.perf_counter()
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        if register is not None:
            register.add(job_id, proc)
        code = "timeout"
        err = "Timeout"
        try:
            out, err_text = proc.communicate(timeout=timeout)
            code = str(proc.returncode)
            err = f"{err_text or ''}{out or ''}"
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
        finally:
            if register is not None:
                register.discard(job_id, proc)
            text_file.unlink(missing_ok=True)
        secs = time.perf_counter() - started
        ok = dest.is_file() and dest.stat().st_size > 1000
        if not ok and dest.exists():
            dest.unlink()
        last = next((line for line in reversed(err.splitlines()) if line.strip()), "")
        return Attempt(
            ok=ok,
            exit_code=code,
            secs=round(secs, 3),
            error_class="none" if ok else error_class(err),
            error_line=re.sub(r"\s+", " ", last)[:200],
            voice=voice,
        )
