"""ffmpeg and ffprobe commands. Service sets them once from Config."""

_FFMPEG = "ffmpeg"
_FFPROBE = "ffprobe"


def configure(ffmpeg: str, ffprobe: str) -> None:
    global _FFMPEG, _FFPROBE
    _FFMPEG = ffmpeg or "ffmpeg"
    _FFPROBE = ffprobe or "ffprobe"


def ffmpeg() -> str:
    return _FFMPEG


def ffprobe() -> str:
    return _FFPROBE
