"""Beat math shared by the draft estimate and the real assembler.

Gaps match template/tts.py: the lead-in, the gap after a sentence, the extra
gap at the end of a beat, and the tail after the last beat.
"""

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from .hashing import key_of

LEAD = 0.6
SENT_GAP = 0.2
BEAT_GAP = 0.55
TAIL = 1.6
WORDS_PER_SECOND = 2.6


def say_of(sentence: dict) -> str:
    text = sentence.get("say") or sentence["sub"]
    return re.sub(r"([a-z])([A-Z])", r"\1 \2", text)


def pause_after(sentence: dict, last: bool) -> float:
    gap = sentence.get("pause_after", SENT_GAP + (BEAT_GAP if last else 0))
    if isinstance(gap, bool) or not isinstance(gap, (int, float)) or not math.isfinite(gap) or gap < 0:
        raise ValueError("pause_after must be a finite, non-negative number of seconds")
    return float(gap)


def word_count(text: str) -> int:
    return len([part for part in text.split() if part])


def estimate_seconds(text: str) -> float:
    return word_count(text) / WORDS_PER_SECOND


def load_beats(path: Path) -> list[dict]:
    beats = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(beats, list) or not beats:
        raise ValueError("beats.json must be a non-empty list")
    for beat in beats:
        if "id" not in beat or not isinstance(beat.get("s"), list) or not beat["s"]:
            raise ValueError(f"beat {beat.get('id', '?')} needs an id and at least one sentence")
        for index, sentence in enumerate(beat["s"]):
            if "sub" not in sentence:
                raise ValueError(f"beat {beat['id']} sentence {index} needs sub")
            pause_after(sentence, index == len(beat["s"]) - 1)
    return beats


def spoken_payload(beats: list[dict]) -> list[dict]:
    payload = []
    for beat in beats:
        item = {"id": beat["id"], "s": []}
        for sentence in beat["s"]:
            spoken = {"sub": sentence["sub"]}
            for field in ("say", "pause_after", "step"):
                if field in sentence:
                    spoken[field] = sentence[field]
            item["s"].append(spoken)
        for field in ("flow", "steps"):
            if field in beat:
                item[field] = beat[field]
        payload.append(item)
    return payload


@dataclass
class ClipPlan:
    id: str
    beat_id: str
    index: int
    text: str
    sub: str
    pause_after: float
    step: object | None
    content_hash: str


def clip_key(text: str, voice: str, rate: str, extra: dict | None = None) -> str:
    """Cache key of one recorded sentence. Microsoft clips keep the original three-field key."""
    payload = {"text": text, "voice": voice, "rate": rate}
    if extra:
        payload.update(extra)
    return key_of(payload)


def plan_clips(beats: list[dict], voice: str, rate: str, extra: dict | None = None) -> list[ClipPlan]:
    clips = []
    for beat in beats:
        last_index = len(beat["s"]) - 1
        for index, sentence in enumerate(beat["s"]):
            text = say_of(sentence)
            clips.append(ClipPlan(
                id=f"{beat['id']}_{index}",
                beat_id=beat["id"],
                index=index,
                text=text,
                sub=sentence["sub"],
                pause_after=pause_after(sentence, index == last_index),
                step=sentence.get("step"),
                content_hash=clip_key(text, voice, rate, extra),
            ))
    return clips


def walk_timeline(beats: list[dict], durations: dict[str, float]) -> dict:
    clock = LEAD
    timing_beats = []
    for beat in beats:
        block = {"id": beat["id"], "start": round(clock, 3), "s": []}
        for field in ("flow", "steps"):
            if field in beat:
                block[field] = beat[field]
        last_index = len(beat["s"]) - 1
        for index, sentence in enumerate(beat["s"]):
            clip_id = f"{beat['id']}_{index}"
            duration = durations[clip_id]
            entry = {"start": round(clock, 3), "end": round(clock + duration, 3), "sub": sentence["sub"]}
            if "step" in sentence:
                entry["step"] = sentence["step"]
            block["s"].append(entry)
            clock += duration + pause_after(sentence, index == last_index)
        block["end"] = round(clock, 3)
        timing_beats.append(block)
    return {"total": round(clock + TAIL, 3), "beats": timing_beats}


def draft_timeline(beats: list[dict]) -> dict:
    durations = {}
    for beat in beats:
        for index, sentence in enumerate(beat["s"]):
            durations[f"{beat['id']}_{index}"] = estimate_seconds(say_of(sentence))
    return walk_timeline(beats, durations)


def timing_js(timing: dict) -> str:
    return "window.TIMING = " + json.dumps(timing, ensure_ascii=False, indent=1) + ";\n"


def srt_time(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    return f"{millis // 3600000:02}:{millis // 60000 % 60:02}:{millis // 1000 % 60:02},{millis % 1000:03}"


def srt_text(timing: dict) -> str:
    lines = []
    number = 0
    for beat in timing["beats"]:
        for sentence in beat["s"]:
            number += 1
            lines.append(f"{number}\n{srt_time(sentence['start'])} --> {srt_time(sentence['end'])}\n{sentence['sub']}\n")
    return "\n".join(lines) + ("\n" if lines else "")


def parse_timing_js(text: str) -> dict:
    body = re.sub(r"^window\.TIMING\s*=\s*|\s*;\s*$", "", text.strip())
    return json.loads(body)


def gate_times(timing: dict) -> list[float]:
    """Skill gate: beat start + 0.3s, each sentence end, beat end − 0.6s."""
    total = float(timing.get("total") or 0)
    ceiling = max(0.0, total - 0.001)
    found = []
    for beat in timing["beats"]:
        candidates = [float(beat["start"]) + 0.3]
        candidates.extend(float(sentence["end"]) for sentence in beat["s"])
        candidates.append(float(beat["end"]) - 0.6)
        for value in candidates:
            clamped = round(min(max(0.0, value), ceiling), 3)
            if clamped not in found:
                found.append(clamped)
    return found
