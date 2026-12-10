import os
import subprocess
from pathlib import Path

from .atomic import atomic_write_text
from .media_tools import ffmpeg, ffprobe
from .timeline import srt_text, timing_js, walk_timeline

SILENCE = (
    "silenceremove=start_periods=1:start_threshold=-50dB,areverse,"
    "silenceremove=start_periods=1:start_threshold=-50dB,areverse"
)


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [ffprobe(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        text=True,
    )
    return float(out.strip())


def trim_clip(src: Path, dst: Path) -> None:
    if dst.is_file() and dst.stat().st_size > 1000 and dst.stat().st_mtime >= src.stat().st_mtime:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".tmp.wav")
    subprocess.check_call(
        [ffmpeg(), "-y", "-v", "error", "-i", str(src), "-af", SILENCE, "-ar", "48000", str(tmp)],
        stdout=subprocess.DEVNULL,
    )
    os.replace(tmp, dst)


def mix_narration(wavs: list[tuple[Path, float]], total: float, dest: Path) -> None:
    """Place each trimmed clip at its start time. Matches template/tts.py."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    args = [ffmpeg(), "-y", "-v", "error"]
    for path, _start in wavs:
        args += ["-i", str(path)]
    chains = [f"[{index}:a]adelay={int(start * 1000)}:all=1[a{index}]" for index, (_path, start) in enumerate(wavs)]
    mix = "".join(f"[a{index}]" for index in range(len(wavs)))
    graph = ";".join(chains) + f";{mix}amix=inputs={len(wavs)}:normalize=0,apad=whole_dur={total}[out]"
    tmp = dest.with_suffix(".tmp.wav")
    args += ["-filter_complex", graph, "-map", "[out]", "-t", str(total), "-ar", "48000", str(tmp)]
    subprocess.check_call(args, stdout=subprocess.DEVNULL)
    os.replace(tmp, dest)


def publish_narration(work: Path, beats: list[dict], clip_wavs: dict[str, Path]) -> dict:
    durations = {clip_id: probe_duration(path) for clip_id, path in clip_wavs.items()}
    timing = walk_timeline(beats, durations)
    ordered = []
    for beat in timing["beats"]:
        for index, sentence in enumerate(beat["s"]):
            clip_id = f"{beat['id']}_{index}"
            ordered.append((clip_wavs[clip_id], sentence["start"]))
    wav_path = work / "narration.wav"
    mix_narration(ordered, timing["total"], wav_path)
    atomic_write_text(work / "timing.js", timing_js(timing))
    atomic_write_text(work / "narration.srt", srt_text(timing))
    return {"total": timing["total"], "sentences": len(ordered), "timing": timing}
