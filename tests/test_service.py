import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from explainer_media.config import Config
from explainer_media.hashing import canonical, key_of
from explainer_media.layout import classify
from explainer_media.render import chunk_spans, duration_ok, overlaps_frames, seconds_to_frames
from explainer_media.runner import CircuitBreaker
from explainer_media.sensitive import SensitiveText, scan_sentence
from explainer_media.server import build_server
from explainer_media.service import Service
from explainer_media.timeline import draft_timeline, estimate_seconds, gate_times, say_of
from explainer_media.tts import Attempt
from explainer_media.versions import Versions

VERSIONS = Versions("1.0.0", "test", "chromium-test", "ffmpeg-test")


def _box(**kwargs):
    base = {
        "id": "el", "cls": "", "tag": "DIV", "x": 0, "y": 0, "w": 80, "h": 30,
        "text": "label", "scrollW": 80, "clientW": 80, "scrollH": 30, "clientH": 30,
        "overflowX": "visible", "overflowY": "visible", "ancestors": [],
    }
    base.update(kwargs)
    return base


class FakeProc:
    def __init__(self):
        self.killed = False

    def kill(self):
        self.killed = True


class FakeSynth:
    def __init__(self):
        self.fail_text: set[str] = set()
        self.calls: list[tuple[str, str]] = []
        self._seed: Path | None = None

    def _seed_mp3(self, dest: Path) -> None:
        if self._seed and self._seed.is_file():
            shutil.copyfile(self._seed, dest)
            return
        self._seed = dest.parent / "seed.mp3"
        subprocess.check_call(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "lavfi", "-i", "aevalsrc=0:d=0.08",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=0.3",
                "-f", "lavfi", "-i", "aevalsrc=0:d=0.08",
                "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1",
                "-c:a", "libmp3lame", "-q:a", "9", str(self._seed),
            ],
            stdout=subprocess.DEVNULL,
        )
        shutil.copyfile(self._seed, dest)

    def synthesize(self, *, text, voice, rate, dest, timeout, register=None, job_id="", options=None):
        self.options = options
        self.calls.append((text, voice))
        if text in self.fail_text:
            return Attempt(False, "1", 0.02, "NoAudioReceived", "No audio was received.", voice)
        self._seed_mp3(dest)
        return Attempt(True, "0", 0.02, "none", "", voice)


@pytest.fixture
def synth():
    return FakeSynth()


@pytest.fixture
def svc(tmp_path, synth):
    cfg = Config(
        data_dir=tmp_path / "data",
        tts_attempts=2,
        backoff=(0, 0, 0),
        circuit_pause=0,
        circuit_failures=6,
        tts_watchdog=90,
        render_watchdog=120,
        render_workers=2,
        chunk_seconds=10,
        fonts_dir=Path(__file__).resolve().parents[1] / "explainer_media" / "fonts",
    )
    return Service(cfg, synthesizer=synth, versions=VERSIONS)


def _beats(work: Path, sentences=("Hello there friend.", "A second sentence here.")):
    work.mkdir(parents=True, exist_ok=True)
    payload = [{
        "id": "b0",
        "inherits": "",
        "leaves": "the next fact",
        "sense": "why the next picture exists",
        "s": [{"sub": text} for text in sentences],
    }]
    (work / "beats.json").write_text(json.dumps(payload), encoding="utf-8")


def test_canonical_key_ignores_dict_order():
    assert key_of({"b": 1, "a": "x"}) == key_of({"a": "x", "b": 1})
    assert canonical({"b": 1}) == '{"b":1}'


def test_say_of_splits_camel_case_and_estimates_words():
    assert say_of({"sub": "TodayScreen"}) == "Today Screen"
    assert estimate_seconds("one two three") == pytest.approx(3 / 2.6)


def test_draft_timing_is_idempotent(svc, tmp_path):
    work = tmp_path / "film"
    _beats(work, ("Hello there friend.",))
    first = svc.draft_timing(str(work))
    second = svc.draft_timing(str(work))
    assert first["state"] == "succeeded"
    assert second["job_id"] == first["job_id"]
    timing = draft_timeline(json.loads((work / "beats.json").read_text(encoding="utf-8")))
    assert first["result"]["total"] == timing["total"]
    assert (work / "timing.js").read_text(encoding="utf-8").startswith("window.TIMING = ")


def test_gate_times_follow_the_skill_marks():
    timing = {"total": 10, "beats": [{"id": "b0", "start": 1.0, "end": 4.0, "s": [{"start": 1.0, "end": 2.5, "sub": "a"}, {"start": 2.7, "end": 3.4, "sub": "b"}]}]}
    assert gate_times(timing) == [1.3, 2.5, 3.4, 3.4] or gate_times(timing) == [1.3, 2.5, 3.4]


def test_sensitive_scanner_blocks_before_a_job(svc, synth, tmp_path):
    work = tmp_path / "film"
    _beats(work, ("The host is gitlab.example.lan today.",))
    with pytest.raises(SensitiveText):
        svc.narrate(str(work))
    assert synth.calls == []
    assert svc.jobs()["jobs"] == []
    assert scan_sentence("192.168.10.20")[0][0] == "private_ip"
    assert "internal_url" in {rule for rule, _ in scan_sentence("https://files.lan/a")}
    assert scan_sentence("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxIn0.dBjftJeZ4CVP")[0][0] == "token"


def test_narrate_caches_clips_and_partial_keeps_them(svc, synth, tmp_path):
    work = tmp_path / "film"
    _beats(work)
    synth.fail_text.add("A second sentence here.")
    queued = svc.narrate(str(work))
    assert queued["state"] == "queued"
    svc.drain()
    done = svc.job_status(queued["job_id"])
    assert done["state"] == "partial"
    assert done["result"]["clips_empty"][0]["id"] == "b0_1"
    assert not (work / "narration.wav").exists()
    assert any(path.suffix == ".mp3" for path in (svc.config.data_dir / "cache" / "clips").glob("*.mp3"))
    first_calls = len(synth.calls)

    synth.fail_text.clear()
    again = svc.narrate(str(work))
    assert again["job_id"] == queued["job_id"]
    assert again["state"] == "queued"
    svc.drain()
    finished = svc.job_status(queued["job_id"])
    assert finished["state"] == "succeeded"
    assert (work / "narration.wav").is_file()
    assert (work / "narration.srt").is_file()
    # The sentence that already existed is not sent again. The failed one is.
    assert len(synth.calls) == first_calls + 1
    third = svc.narrate(str(work))
    assert third["state"] == "succeeded"
    assert len(synth.calls) == first_calls + 1


def test_same_sentence_is_reused_in_another_film(svc, synth, tmp_path):
    first = tmp_path / "one"
    second = tmp_path / "two"
    _beats(first, ("Hello there friend.",))
    _beats(second, ("Hello there friend.",))
    svc.narrate(str(first))
    svc.drain()
    svc.narrate(str(second))
    svc.drain()
    assert len(synth.calls) == 1
    assert (second / "narration.wav").is_file()


def test_refresh_records_again(svc, synth, tmp_path):
    work = tmp_path / "film"
    _beats(work, ("Hello there friend.",))
    svc.narrate(str(work))
    svc.drain()
    svc.narrate(str(work), refresh=True)
    svc.drain()
    assert len(synth.calls) == 2


def test_watchdog_marks_stalled_and_kills_the_child(svc, tmp_path):
    work = tmp_path / "film"
    _beats(work, ("Hello there friend.",))
    queued = svc.narrate(str(work))
    old = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
    with svc.store._lock:
        svc.store._conn.execute(
            "UPDATE jobs SET state = 'running', last_progress_at = ? WHERE id = ?",
            (old, queued["job_id"]),
        )
        svc.store._conn.commit()
    proc = FakeProc()
    svc.children.add(queued["job_id"], proc)
    svc.watch_once()
    assert svc.store.get(queued["job_id"]).state == "stalled"
    assert proc.killed


def test_cancel_drops_a_queued_job(svc, synth, tmp_path):
    work = tmp_path / "film"
    _beats(work, ("Hello there friend.",))
    queued = svc.narrate(str(work))
    assert svc.cancel(queued["job_id"])["state"] == "cancelled"
    assert svc.drain() == 0
    assert synth.calls == []


def test_failure_report_groups_attempts(svc):
    svc.store.add_attempt("job", "a.mp3", 4, "en-US-AndrewMultilingualNeural", 1.2, "0", "ok", "none", "")
    svc.store.add_attempt("job", "b.mp3", 4, "en-US-AndrewMultilingualNeural", 3.4, "1", "FAIL", "NoAudioReceived", "no audio")
    report = svc.failure_report(voice="en-US-AndrewMultilingualNeural")
    assert report["ok"] == 1
    assert report["fail"] == 1
    assert report["by_class"]["NoAudioReceived"]["count"] == 1
    assert report["fail_secs"] == pytest.approx(3.4)


def test_circuit_breaker_pauses_on_the_sixth_failure():
    breaker = CircuitBreaker(6, 60)
    sleeps = [breaker.record(False) for _ in range(6)]
    assert sleeps[:5] == [0, 0, 0, 0, 0]
    assert sleeps[5] == 60
    assert breaker.record(True) == 0


def test_layout_classifier_reports_measurable_problems_only():
    parent = _box(id="card", x=0, y=0, w=400, h=200, text="card")
    child = _box(id="badge", x=20, y=20, w=60, h=24, text="ok", ancestors=["card"])
    assert classify([parent, child]) == []
    overlap = classify([
        _box(id="a", x=0, y=0, w=120, h=80, text="one"),
        _box(id="b", x=40, y=20, w=120, h=80, text="two"),
    ])
    assert overlap[0]["kind"] == "collision"
    low = classify([_box(id="low", x=100, y=960, w=200, h=40, text="under")])
    assert low[0]["kind"] == "subtitle_zone"
    outside = classify([_box(id="off", x=1900, y=10, w=80, h=30, text="edge")])
    assert outside[0]["kind"] == "out_of_frame"
    clipped = classify([_box(overflowX="hidden", scrollW=400, clientW=80, text="cut off")])
    assert clipped[0]["kind"] == "clipped_text"
    errors = classify([], [{"message": "seek is not defined", "line": 12}])
    assert errors[0]["kind"] == "pageerror"
    assert errors[0]["line"] == 12


def test_chunk_range_overlaps_only_the_touched_span():
    spans = chunk_spans(90, 30)
    start, end = seconds_to_frames(1.0, 1.5, 30, 90)
    assert [overlaps_frames(span, start, end) for span in spans] == [False, True, False]
    assert duration_ok(10.0, 10.04)
    assert not duration_ok(10.0, 10.06)


def test_ten_tools_are_registered_with_parameter_docs(svc):
    server = build_server(svc)
    import anyio
    tools = anyio.run(server.list_tools)
    assert sorted(tool.name for tool in tools) == [
        "cancel", "check_layout", "doctor", "draft_timing", "failure_report", "job_status", "jobs", "narrate", "render", "stills",
    ]
    render = next(tool for tool in tools if tool.name == "render")
    assert "description" in render.input_schema["properties"]["out"]


def test_import_attempts_tsv(svc, tmp_path):
    path = tmp_path / "attempts.tsv"
    path.write_text(
        "time\tround\tclip\twords\tsecs\texit\toutcome\terror_class\terror_line\n"
        "10:59:33\t0\tverify_2.mp3\t17\t3.5\t1\tFAIL\tNoAudioReceived\tno audio\n",
        encoding="utf-8",
    )
    assert svc.store.import_attempts_tsv(path, voice="en-US-AndrewMultilingualNeural") == 1
    assert svc.failure_report()["fail"] == 1
