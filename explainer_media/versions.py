import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import RENDER_VERSION, SERVICE_VERSION


@dataclass(frozen=True)
class Versions:
    service: str
    edge_tts: str
    chromium: str
    ffmpeg: str
    render: str = RENDER_VERSION

    def as_dict(self) -> dict:
        return {
            "service": self.service,
            "edge_tts": self.edge_tts,
            "chromium": self.chromium,
            "ffmpeg": self.ffmpeg,
        }


def edge_tts_version() -> str:
    try:
        from importlib.metadata import version
        return version("edge-tts")
    except Exception:
        return "unknown"


def playwright_browsers_dir() -> Path:
    custom = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if custom and custom != "0":
        return Path(custom)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "ms-playwright"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ms-playwright"


def chromium_version() -> str:
    root = playwright_browsers_dir()
    names = sorted(path.name for path in root.glob("chromium-*") if path.is_dir())
    return names[-1] if names else "unknown"


def tool_version(command: str) -> str:
    exe = shutil.which(command) or (command if Path(command).is_file() else None)
    if not exe:
        return "missing"
    try:
        out = subprocess.check_output([exe, "-version"], text=True, errors="replace", timeout=10)
    except Exception:
        return "unknown"
    return out.splitlines()[0].strip() if out else "unknown"


def detect_versions(ffmpeg: str = "ffmpeg") -> Versions:
    return Versions(SERVICE_VERSION, edge_tts_version(), chromium_version(), tool_version(ffmpeg))
