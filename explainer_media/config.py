"""Settings come from defaults, then config.toml, then EXPLAINER_MEDIA_* variables."""

import json
import os
import sys
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

LOOPBACK = {"127.0.0.1", "localhost", "::1"}
APP = "explainer-media"


def default_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP


def default_config_path() -> Path:
    if os.environ.get("EXPLAINER_MEDIA_CONFIG"):
        return Path(os.environ["EXPLAINER_MEDIA_CONFIG"]).expanduser()
    data = os.environ.get("EXPLAINER_MEDIA_DATA")
    return (Path(data).expanduser() if data else default_data_dir()) / "config.toml"


@dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = 3196
    data_dir: Path = field(default_factory=default_data_dir)
    cache_limit_bytes: int = 5 * 1024 ** 3
    tts_timeout: float = 40
    tts_attempts: int = 8
    backoff: tuple = (4, 10, 20)
    circuit_failures: int = 6
    circuit_pause: float = 60
    tts_watchdog: float = 90
    render_watchdog: float = 120
    render_workers: int = 2
    ready_timeout_ms: int = 30_000
    frame_timeout_ms: int = 10_000
    jpeg_quality: int = 93
    default_voice: str = "en-US-AndrewMultilingualNeural"
    fallback_voice: str = "en-US-AndrewNeural"
    default_rate: str = "+0%"
    chunk_seconds: float = 10
    fonts_dir: Path = Path(__file__).resolve().parent / "fonts"
    edge_tts_exe: str | None = None
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    block_patterns: tuple = ()
    max_times: int = 300
    log_retention_days: int = 30
    # "edge": Microsoft voices through edge-tts. "elevenlabs": the ElevenLabs API with the key in the OS keyring.
    tts_provider: str = "edge"
    elevenlabs_voice: str = ""
    elevenlabs_voice_name: str = ""
    elevenlabs_model: str = "eleven_multilingual_v2"
    elevenlabs_language: str = ""
    elevenlabs_stability: float = 0.5
    elevenlabs_similarity: float = 0.75
    elevenlabs_style: float = 0.0
    elevenlabs_base_url: str = "https://api.elevenlabs.io"
    # Where each value came from: default, config.toml path, settings, or environment.
    sources: dict = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        cfg = cls()
        source = Path(path) if path else default_config_path()
        if source.is_file():
            cfg.apply(tomllib.loads(source.read_text(encoding="utf-8")), str(source))
        env = _env_values()
        cfg.apply(env, "environment")
        stored = read_settings(cfg.settings_path())
        cfg.apply({key: value for key, value in stored.items() if key in EDITABLE and key not in env}, "settings")
        return cfg

    def settings_path(self) -> Path:
        return self.data_dir / "settings.json"

    @classmethod
    def from_env(cls) -> "Config":
        return cls.load()

    def apply(self, values: dict, origin: str) -> None:
        known = {item.name: item for item in fields(self) if item.name != "sources"}
        for name, value in values.items():
            name = TOML_ALIASES.get(name, name)
            if name not in known:
                raise SystemExit(f"{origin}: unknown setting '{name}'")
            setattr(self, name, _coerce(known[name].type, value, name, origin))
            self.sources[name] = origin

    def source_of(self, name: str) -> str:
        return self.sources.get(name, "default")

    def require_loopback(self) -> None:
        if self.host not in LOOPBACK:
            raise SystemExit(f"refusing to bind {self.host}; the daemon listens on loopback only")


# Settings the desktop app may change. Everything else stays in config.toml or the environment.
EDITABLE = (
    "tts_provider", "default_voice", "fallback_voice", "default_rate",
    "elevenlabs_voice", "elevenlabs_voice_name", "elevenlabs_model", "elevenlabs_language",
    "elevenlabs_stability", "elevenlabs_similarity", "elevenlabs_style",
    "render_workers", "block_patterns",
)

# Names people write in config.toml that differ from the field names.
TOML_ALIASES = {"voice": "default_voice", "rate": "default_rate", "edge_tts": "edge_tts_exe", "data": "data_dir"}

ENV = {
    "EXPLAINER_MEDIA_HOST": "host",
    "EXPLAINER_MEDIA_PORT": "port",
    "EXPLAINER_MEDIA_DATA": "data_dir",
    "EXPLAINER_MEDIA_CACHE_LIMIT_BYTES": "cache_limit_bytes",
    "EXPLAINER_MEDIA_TTS_TIMEOUT": "tts_timeout",
    "EXPLAINER_MEDIA_TTS_ATTEMPTS": "tts_attempts",
    "EXPLAINER_MEDIA_CIRCUIT_PAUSE": "circuit_pause",
    "EXPLAINER_MEDIA_RENDER_WORKERS": "render_workers",
    "EXPLAINER_MEDIA_JPEG_QUALITY": "jpeg_quality",
    "EXPLAINER_MEDIA_VOICE": "default_voice",
    "EXPLAINER_MEDIA_FALLBACK_VOICE": "fallback_voice",
    "EXPLAINER_MEDIA_RATE": "default_rate",
    "EXPLAINER_MEDIA_EDGE_TTS": "edge_tts_exe",
    "EXPLAINER_MEDIA_FFMPEG": "ffmpeg",
    "EXPLAINER_MEDIA_FFPROBE": "ffprobe",
    "EXPLAINER_MEDIA_FONTS": "fonts_dir",
    "EXPLAINER_MEDIA_TTS_PROVIDER": "tts_provider",
    "EXPLAINER_MEDIA_ELEVENLABS_VOICE": "elevenlabs_voice",
    "EXPLAINER_MEDIA_ELEVENLABS_MODEL": "elevenlabs_model",
    "EXPLAINER_MEDIA_ELEVENLABS_BASE_URL": "elevenlabs_base_url",
}


def read_settings(path: Path) -> dict:
    """settings.json holds what the desktop app saved. A broken file is ignored, not fatal."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _env_values() -> dict:
    return {name: os.environ[key] for key, name in ENV.items() if os.environ.get(key)}


def _coerce(kind, value, name: str, origin: str):
    try:
        if kind is Path:
            return Path(value).expanduser()
        if name == "edge_tts_exe":
            return str(value) if value else None
        if kind is tuple:
            if isinstance(value, str):
                raise TypeError("expected a list")
            if name == "backoff":
                return tuple(float(item) for item in value)
            return tuple(str(item) for item in value)
        if kind is int:
            return int(value)
        if kind is float:
            return float(value)
        return str(value)
    except (TypeError, ValueError) as exc:
        raise SystemExit(f"{origin}: bad value for '{name}': {exc}") from exc
