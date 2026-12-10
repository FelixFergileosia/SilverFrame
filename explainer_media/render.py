"""Frame chunks are pure functions of seek(t). Range edits re-render the overlap only."""

import json
import os
import subprocess
from pathlib import Path

from .hashing import key_of, sha256_file
from .media_tools import ffmpeg, ffprobe

SCENE_NAMES = ("scene.html", "common.js", "common.css", "timing.js")


def scene_files(work: Path) -> dict[str, str]:
    files = {}
    work = work.resolve()
    for name in SCENE_NAMES:
        path = work / name
        if path.is_file():
            files[name] = sha256_file(path)
    html_path = work / "scene.html"
    if not html_path.is_file():
        return files
    html = html_path.read_text(encoding="utf-8")
    import re
    for ref in re.findall(r"""(?:src|href)=["']([^"']+)["']""", html):
        if ref.startswith(("http://", "https://", "data:", "#")):
            continue
        path = (work / ref.split("?")[0].split("#")[0]).resolve()
        if not path.is_file() or work not in path.parents:
            continue
        name = path.relative_to(work).as_posix()
        if name not in files:
            files[name] = sha256_file(path)
    return files


def frame_count(total: float, fps: int) -> int:
    return int(total * fps)


def chunk_spans(total_frames: int, frames_per_chunk: int) -> list[tuple[int, int]]:
    spans = []
    cursor = 0
    step = max(1, frames_per_chunk)
    while cursor < total_frames:
        end = min(total_frames, cursor + step)
        spans.append((cursor, end))
        cursor = end
    return spans


def overlaps_frames(span: tuple[int, int], start_frame: int, end_frame: int) -> bool:
    return span[0] < end_frame and span[1] > start_frame


def seconds_to_frames(start: float, end: float, fps: int, total_frames: int) -> tuple[int, int]:
    i0 = max(0, int(start * fps))
    i1 = min(total_frames, int(round(end * fps)))
    return i0, max(i0 + 1, i1)


def chunk_key(payload_base: dict, span: tuple[int, int]) -> str:
    return key_of({**payload_base, "i0": span[0], "i1": span[1]})


def probe_media(path: Path) -> dict:
    raw = subprocess.check_output(
        [ffprobe(), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        text=True,
    )
    data = json.loads(raw)
    videos = [stream for stream in data["streams"] if stream.get("codec_type") == "video"]
    audios = [stream for stream in data["streams"] if stream.get("codec_type") == "audio"]
    return {
        "video_codecs": [stream.get("codec_name") for stream in videos],
        "audio_codecs": [stream.get("codec_name") for stream in audios],
        "duration": float(data["format"]["duration"]),
    }


def duration_ok(actual: float, expected: float, tolerance: float = 0.05) -> bool:
    return abs(actual - expected) <= tolerance


def write_concat_list(paths: list[Path], dest: Path) -> None:
    lines = []
    for path in paths:
        escaped = path.resolve().as_posix().replace("'", r"'\''")
        lines.append(f"file '{escaped}'")
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")


def concat_and_mux(chunks: list[Path], narration: Path, total: float, dest: Path) -> None:
    list_path = dest.with_suffix(".concat.txt")
    video_only = dest.with_suffix(".video.mp4")
    write_concat_list(chunks, list_path)
    subprocess.check_call(
        [ffmpeg(), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(list_path), "-c", "copy", str(video_only)],
        stdout=subprocess.DEVNULL,
    )
    tmp = dest.with_suffix(".tmp.mp4")
    subprocess.check_call(
        [
            ffmpeg(), "-y", "-v", "error",
            "-i", str(video_only), "-i", str(narration),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
            "-t", f"{total:.3f}", "-movflags", "+faststart",
            str(tmp),
        ],
        stdout=subprocess.DEVNULL,
    )
    os.replace(tmp, dest)
    list_path.unlink(missing_ok=True)
    video_only.unlink(missing_ok=True)


def extract_frames(video: Path, total: float) -> list[str]:
    written = []
    for index, frac in enumerate((0.25, 0.75), start=1):
        dest = video.with_name(f"{video.stem}.frame-{index}.jpg")
        stamp = max(0.0, total * frac)
        subprocess.check_call(
            [ffmpeg(), "-y", "-v", "error", "-ss", f"{stamp:.3f}", "-i", str(video), "-frames:v", "1", str(dest)],
            stdout=subprocess.DEVNULL,
        )
        written.append(str(dest))
    return written


def contact_sheet(pngs: list[Path], dest: Path) -> None:
    if not pngs:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    if len(pngs) == 1:
        subprocess.check_call(
            [ffmpeg(), "-y", "-v", "error", "-i", str(pngs[0]), "-vf", "scale=640:360", str(dest)],
            stdout=subprocess.DEVNULL,
        )
        return
    args = [ffmpeg(), "-y", "-v", "error"]
    for path in pngs:
        args += ["-i", str(path)]
    filters = []
    for index in range(len(pngs)):
        filters.append(f"[{index}:v]scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2[s{index}]")
    cols = 2
    layout = "|".join(f"{(index % cols) * 640}_{(index // cols) * 360}" for index in range(len(pngs)))
    filters.append("".join(f"[s{index}]" for index in range(len(pngs))) + f"xstack=inputs={len(pngs)}:layout={layout}[out]")
    args += ["-filter_complex", ";".join(filters), "-map", "[out]", str(dest)]
    subprocess.check_call(args, stdout=subprocess.DEVNULL)
