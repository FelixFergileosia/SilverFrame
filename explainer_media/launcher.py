"""Keep the daemon reachable for MCP clients.

`start` runs the daemon in the background (no window, output to daemon.log) unless it already answers.
`connect` is an MCP stdio server for clients: it starts the daemon when needed and relays every JSON-RPC
message to http://127.0.0.1:<port>/mcp. The daemon is stateless over HTTP, so a daemon restart in the
middle of a client session only costs one retried request.
"""

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import Config

LOG_NAME = "daemon.log"
LOG_ROTATE_BYTES = 5 * 1024 ** 2
LOCK_NAME = "start.lock"
LOCK_STALE_SECS = 90

# Windows process creation flags
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def _log(message: str) -> None:
    print(f"explainer-media: {message}", file=sys.stderr, flush=True)


def health(port: int, timeout: float = 1.5) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError):
        return None


def serve_command(config_path: Path | None) -> list[str]:
    """The daemon runs under python.exe even when this process is pythonw.exe (the login task)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").is_file():
        exe = exe.parent / "python.exe"
    command = [str(exe), "-m", "explainer_media"]
    if config_path:
        command += ["--config", str(config_path)]
    return command + ["serve"]


def _rotate(log: Path) -> None:
    try:
        if log.stat().st_size > LOG_ROTATE_BYTES:
            os.replace(log, log.with_suffix(".log.1"))
    except OSError:
        pass


def start_detached(config: Config, config_path: Path | None) -> int:
    """Spawn `serve` so it outlives the caller: no console, own process group, outside the caller's job object."""
    config.data_dir.mkdir(parents=True, exist_ok=True)
    log = config.data_dir / LOG_NAME
    _rotate(log)
    out = open(log, "ab")
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": out, "stderr": subprocess.STDOUT, "close_fds": True}
    try:
        if os.name == "nt":
            flags = CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
            try:
                proc = subprocess.Popen(serve_command(config_path), creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, **kwargs)
            except OSError:
                # The caller's job object does not allow breakaway; the daemon then lives as long as that job.
                proc = subprocess.Popen(serve_command(config_path), creationflags=flags, **kwargs)
        else:
            proc = subprocess.Popen(serve_command(config_path), start_new_session=True, **kwargs)
    finally:
        out.close()
    return proc.pid


def _take_lock(path: Path) -> bool:
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            if time.time() - path.stat().st_mtime > LOCK_STALE_SECS:
                path.unlink(missing_ok=True)
                return _take_lock(path)
        except OSError:
            pass
        return False
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return True


def ensure_daemon(config: Config, config_path: Path | None = None, wait: float = 40.0) -> dict:
    """Return the daemon's /health, starting it first when nothing answers on the port."""
    found = health(config.port)
    if found:
        return found
    config.data_dir.mkdir(parents=True, exist_ok=True)
    lock = config.data_dir / LOCK_NAME
    owner = _take_lock(lock)  # several clients starting at once launch one daemon
    try:
        if owner:
            pid = start_detached(config, config_path)
            _log(f"started the daemon (pid {pid}); log: {config.data_dir / LOG_NAME}")
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            found = health(config.port)
            if found:
                return found
            time.sleep(0.25)
    finally:
        if owner:
            lock.unlink(missing_ok=True)
    raise RuntimeError(f"the daemon did not answer on port {config.port} within {wait:.0f} s; "
                       f"see {config.data_dir / LOG_NAME}")


def parse_sse(text: str) -> list[str]:
    """JSON-RPC messages carried in a text/event-stream body: one per event, data lines joined."""
    messages, data = [], []
    for line in text.splitlines():
        if line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
        elif not line.strip():
            if data:
                messages.append("\n".join(data))
            data = []
    if data:
        messages.append("\n".join(data))
    return [message for message in messages if message.strip()]


class Relay:
    """Forward stdio JSON-RPC lines to the daemon's streamable HTTP endpoint and write the replies back."""

    def __init__(self, config: Config, config_path: Path | None, write) -> None:
        self.config, self.config_path, self.write = config, config_path, write
        self.url = f"http://127.0.0.1:{config.port}/mcp"
        self.protocol: str | None = None

    def _post(self, raw: bytes) -> list[str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.protocol:
            headers["MCP-Protocol-Version"] = self.protocol
        request = urllib.request.Request(self.url, data=raw, headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=900) as response:
            body = response.read().decode("utf-8")
            kind = response.headers.get("Content-Type") or ""
        if not body.strip():
            return []
        return parse_sse(body) if "text/event-stream" in kind else [body]

    def handle(self, line: str) -> None:
        try:
            message = json.loads(line)
        except ValueError:
            self._error(None, -32700, "parse error: not JSON")
            return
        ids = [m.get("id") for m in (message if isinstance(message, list) else [message]) if isinstance(m, dict) and "id" in m]
        raw = line.encode("utf-8")
        for attempt in (1, 2):
            try:
                replies = self._post(raw)
                break
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:400]
                for msg_id in ids:
                    self._error(msg_id, -32603, f"daemon answered HTTP {exc.code}: {detail}")
                return
            except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as exc:
                if attempt == 2:
                    for msg_id in ids:
                        self._error(msg_id, -32603, f"daemon unreachable: {exc}")
                    return
                try:
                    ensure_daemon(self.config, self.config_path)
                except RuntimeError as start_error:
                    for msg_id in ids:
                        self._error(msg_id, -32603, str(start_error))
                    return
        for reply in replies:
            self._remember_protocol(message, reply)
            self.write(reply)

    def _remember_protocol(self, message, reply: str) -> None:
        if isinstance(message, dict) and message.get("method") == "initialize":
            try:
                self.protocol = json.loads(reply)["result"]["protocolVersion"]
            except (ValueError, KeyError, TypeError):
                pass

    def _error(self, msg_id, code: int, text: str) -> None:
        if msg_id is not None:
            self.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": text}}))


def connect(config: Config, config_path: Path | None = None) -> int:
    try:
        ensure_daemon(config, config_path)
    except RuntimeError as exc:
        _log(str(exc))  # keep serving: each request retries the start and reports this as a JSON-RPC error
    lock = threading.Lock()
    out = sys.stdout.buffer

    def write(text: str) -> None:
        line = (" ".join(text.splitlines()) + "\n").encode("utf-8")
        with lock:
            out.write(line)
            out.flush()

    relay = Relay(config, config_path, write)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for raw in sys.stdin.buffer:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            if '"initialize"' in line and '"method"' in line:
                relay.handle(line)  # the protocol version must be known before later requests go out
            else:
                pool.submit(relay.handle, line)
    return 0


def start(config: Config, config_path: Path | None = None) -> int:
    try:
        found = ensure_daemon(config, config_path)
    except RuntimeError as exc:
        _log(str(exc))
        return 1
    _log(f"daemon {found.get('version', '?')} answers on port {config.port}")
    return 0
