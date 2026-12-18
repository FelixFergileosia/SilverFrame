"""Which AI agents on this machine are registered to use the daemon. Read-only: nothing here edits their config."""

import json
import sys
import tomllib
from pathlib import Path

NAME = "explainer-media"


def _url(port: int) -> str:
    return f"http://127.0.0.1:{port}/mcp"


def _python() -> str:
    """The interpreter running the daemon; `connect` under it starts the daemon when a client needs it."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").is_file():
        exe = exe.parent / "python.exe"
    return str(exe)


def _toml_snippet(port: int) -> str:
    return (
        f"[mcp_servers.{NAME}]\n"
        f"command = '{_python()}'\n"
        'args = ["-m", "explainer_media", "connect"]\n'
        "enabled = true\n"
        "startup_timeout_sec = 45\n"
        "tool_timeout_sec = 60\n"
    )


def _is_connect(entry: dict) -> bool:
    args = [str(arg) for arg in entry.get("args") or []]
    return "connect" in args and ("explainer_media" in args or Path(str(entry.get("command", ""))).stem == "explainer-media")


def _claude(home: Path, port: int) -> dict:
    path = home / ".claude.json"
    row = {
        "id": "claude", "name": "Claude Code", "config": str(path),
        "how": "Run this in a terminal (user scope, all projects):", "kind": "command",
        "snippet": f'claude mcp add --scope user {NAME} -- "{_python()}" -m explainer_media connect',
    }
    if not path.is_file():
        return {**row, "installed": False, "registered": False}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {**row, "installed": True, "registered": False, "problem": f"cannot read {path.name}: {exc}",
                "problem_kind": "unreadable"}
    entry = (data.get("mcpServers") or {}).get(NAME)
    return _verdict(row, entry, port)


def _toml_agent(agent_id: str, name: str, home: Path, folder: str, port: int) -> dict:
    path = home / folder / "config.toml"
    row = {
        "id": agent_id, "name": name, "config": str(path),
        "how": f"Add this block to {path}:", "kind": "toml", "snippet": _toml_snippet(port),
    }
    if not (home / folder).is_dir():
        return {**row, "installed": False, "registered": False}
    if not path.is_file():
        return {**row, "installed": True, "registered": False}
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {**row, "installed": True, "registered": False, "problem": f"cannot read {path.name}: {exc}",
                "problem_kind": "unreadable"}
    entry = (data.get("mcp_servers") or {}).get(NAME)
    return _verdict(row, entry, port)


def _verdict(row: dict, entry, port: int) -> dict:
    if not isinstance(entry, dict):
        return {**row, "installed": True, "registered": False}
    if entry.get("command"):
        verdict = {**row, "installed": True, "registered": True, "url": "stdio · explainer_media connect",
                   "enabled": entry.get("enabled", True) is not False}
        if not _is_connect(entry):
            verdict["problem"] = "registered with a command other than `python -m explainer_media connect`"
            verdict["problem_kind"] = "command_mismatch"
        elif not verdict["enabled"]:
            verdict["problem"] = "registered but disabled"
            verdict["problem_kind"] = "disabled"
        return verdict
    url = entry.get("url")
    verdict = {**row, "installed": True, "registered": True, "url": url, "enabled": entry.get("enabled", True) is not False}
    if url != _url(port):
        verdict["problem"] = f"registered with {url}, but the daemon listens on {_url(port)}"
        verdict["problem_kind"] = "url_mismatch"
    elif not verdict["enabled"]:
        verdict["problem"] = "registered but disabled"
        verdict["problem_kind"] = "disabled"
    return verdict


def agents(port: int, home: Path | None = None) -> list[dict]:
    home = home or Path.home()
    return [
        _claude(home, port),
        _toml_agent("codex", "Codex", home, ".codex", port),
        _toml_agent("grok", "Grok", home, ".grok", port),
    ]
