import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from explainer_media import launcher
from explainer_media.agents import agents
from explainer_media.config import Config


def test_parse_sse_keeps_one_message_per_event():
    body = 'event: message\ndata: {"a":1}\n\ndata: {"b":\ndata: 2}\n\n'
    assert launcher.parse_sse(body) == ['{"a":1}', '{"b":\n2}']


class _Daemon(BaseHTTPRequestHandler):
    seen: list = []

    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Daemon.seen.append((message.get("method"), self.headers.get("MCP-Protocol-Version")))
        if "id" not in message:
            self.send_response(202)
            self.end_headers()
            return
        result = {"protocolVersion": "2025-06-18"} if message["method"] == "initialize" else {"tools": []}
        body = f"event: message\ndata: {json.dumps({'jsonrpc': '2.0', 'id': message['id'], 'result': result})}\n\n".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_relay_forwards_replies_and_sends_the_negotiated_protocol(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Daemon)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    out: list[str] = []
    relay = launcher.Relay(Config(port=server.server_address[1], data_dir=tmp_path), None, out.append)
    try:
        relay.handle(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}))
        relay.handle(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        relay.handle(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}))
    finally:
        server.shutdown()
    assert [json.loads(line)["id"] for line in out] == [1, 2]
    assert _Daemon.seen[-1] == ("tools/list", "2025-06-18")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_relay_turns_an_unreachable_daemon_into_a_json_rpc_error(tmp_path, monkeypatch):
    def cannot_start(*_args, **_kwargs):
        raise RuntimeError("the daemon did not answer")

    monkeypatch.setattr(launcher, "ensure_daemon", cannot_start)
    out: list[str] = []
    relay = launcher.Relay(Config(port=_free_port(), data_dir=tmp_path), None, out.append)
    relay.handle(json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/list"}))
    relay.handle(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))
    assert len(out) == 1
    reply = json.loads(out[0])
    assert reply["id"] == 7 and "did not answer" in reply["error"]["message"]


def test_ensure_daemon_starts_it_once_and_waits_for_health(tmp_path, monkeypatch):
    answers = iter([None, None, None, {"version": "9.9.9"}])
    started = []
    monkeypatch.setattr(launcher, "health", lambda port, timeout=1.5: next(answers))
    monkeypatch.setattr(launcher, "start_detached", lambda config, path: started.append(path) or 4242)
    monkeypatch.setattr(launcher.time, "sleep", lambda seconds: None)
    found = launcher.ensure_daemon(Config(port=1, data_dir=tmp_path), wait=5)
    assert found == {"version": "9.9.9"}
    assert started == [None]
    assert not (tmp_path / launcher.LOCK_NAME).exists()


def test_a_second_client_waits_instead_of_starting_another_daemon(tmp_path, monkeypatch):
    (tmp_path / launcher.LOCK_NAME).write_text("1")
    answers = iter([None, None, {"version": "9.9.9"}])
    monkeypatch.setattr(launcher, "health", lambda port, timeout=1.5: next(answers))
    monkeypatch.setattr(launcher, "start_detached", lambda config, path: (_ for _ in ()).throw(AssertionError("started twice")))
    monkeypatch.setattr(launcher.time, "sleep", lambda seconds: None)
    assert launcher.ensure_daemon(Config(port=1, data_dir=tmp_path), wait=5) == {"version": "9.9.9"}


def test_the_login_task_runs_the_daemon_under_python_not_pythonw(tmp_path, monkeypatch):
    (tmp_path / "python.exe").write_text("")
    monkeypatch.setattr(launcher.sys, "executable", str(tmp_path / "pythonw.exe"))
    command = launcher.serve_command(tmp_path / "config.toml")
    assert Path(command[0]).name == "python.exe"
    assert command[-3:] == ["--config", str(tmp_path / "config.toml"), "serve"]


def test_agents_accept_the_stdio_connect_registration(tmp_path):
    (tmp_path / ".claude.json").write_text(json.dumps({"mcpServers": {"explainer-media": {
        "type": "stdio", "command": "C:/venv/python.exe", "args": ["-m", "explainer_media", "connect"]}}}), encoding="utf-8")
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "config.toml").write_text(
        "[mcp_servers.explainer-media]\ncommand = 'C:/venv/python.exe'\nargs = [\"-m\", \"other_tool\"]\n", encoding="utf-8")
    rows = {row["id"]: row for row in agents(3196, home=tmp_path)}
    assert rows["claude"]["registered"] and "problem" not in rows["claude"]
    assert rows["codex"]["problem_kind"] == "command_mismatch"
    assert "explainer_media connect" in rows["claude"]["snippet"]
    assert 'args = ["-m", "explainer_media", "connect"]' in rows["codex"]["snippet"]
