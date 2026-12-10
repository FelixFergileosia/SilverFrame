import json
import sys
from pathlib import Path

import anyio
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from explainer_media.config import Config, default_data_dir
from explainer_media.layout import classify, report
from explainer_media.sensitive import SensitiveText
from explainer_media.server import _tool_errors, build_server
from explainer_media.service import LANES, Service
from explainer_media.tts import edge_tts_command
from explainer_media.versions import Versions

from test_service import FakeSynth, _beats, _box

VERSIONS = Versions("1.1.0", "test", "chromium-test", "ffmpeg-test")


@pytest.fixture
def svc(tmp_path):
    cfg = Config(data_dir=tmp_path / "data", tts_attempts=1, backoff=(0,), circuit_pause=0)
    return Service(cfg, synthesizer=FakeSynth(), versions=VERSIONS)


def test_edge_tts_runs_from_this_python_unless_configured():
    assert edge_tts_command() == [sys.executable, "-m", "edge_tts"]
    assert edge_tts_command(r"C:\tools\edge-tts.exe") == [r"C:\tools\edge-tts.exe"]


def test_expected_errors_reach_the_agent_with_their_text():
    @_tool_errors
    def broken():
        raise ValueError("timing.js is missing; call draft_timing or narrate first")

    with pytest.raises(ToolError, match="timing.js is missing"):
        broken()


def test_sensitive_rejection_names_the_sentence_through_mcp(svc, tmp_path):
    work = tmp_path / "film"
    _beats(work, ("Open auth.example.lan now.",))
    server = build_server(svc)
    with pytest.raises(ToolError, match=r"beat b0 sentence 0: internal_host 'auth.example.lan'"):
        anyio.run(server.call_tool, "narrate", {"work_dir": str(work)})


def test_custom_block_pattern_from_config(tmp_path):
    cfg = Config(data_dir=tmp_path / "data", block_patterns=(r"(?i)\bproject falcon\b",))
    svc = Service(cfg, synthesizer=FakeSynth(), versions=VERSIONS)
    work = tmp_path / "film"
    _beats(work, ("Project Falcon ships in May.",))
    with pytest.raises(SensitiveText, match="custom_1"):
        svc.narrate(str(work))


def test_bad_block_pattern_is_reported(tmp_path):
    with pytest.raises(ValueError, match=r"block_patterns\[0\]"):
        Service(Config(data_dir=tmp_path / "data", block_patterns=("(",)), synthesizer=FakeSynth(), versions=VERSIONS)


def test_picture_lane_does_not_wait_behind_narration(svc, tmp_path):
    work = tmp_path / "film"
    _beats(work, ("Hello there friend.",))
    narrate = svc.narrate(str(work))
    svc.draft_timing(str(work))
    (work / "scene.html").write_text("<script>window.READY=true;function seek(t){}</script>", encoding="utf-8")
    stills = svc.stills(str(work), times=[0.1])
    picked = svc.store.claim_next(LANES["picture"])
    assert picked.id == stills["job_id"]
    assert svc.store.claim_next(LANES["voice"]).id == narrate["job_id"]


def test_inputs_are_validated_with_readable_messages(svc, tmp_path):
    work = tmp_path / "film"
    _beats(work, ("Hello there friend.",))
    with pytest.raises(ValueError, match="rate"):
        svc.narrate(str(work), rate="fast")
    with pytest.raises(ValueError, match="voice"):
        svc.narrate(str(work), voice="--write-media")
    with pytest.raises(ValueError, match="absolute"):
        svc.narrate("relative/film")
    svc.draft_timing(str(work))
    (work / "scene.html").write_text("<p>", encoding="utf-8")
    with pytest.raises(ValueError, match="mode"):
        svc.stills(str(work), mode="all")
    with pytest.raises(ValueError, match="narration.wav"):
        svc.render(str(work), str(tmp_path / "x.mp4"))
    (work / "narration.wav").write_bytes(b"RIFF")
    with pytest.raises(ValueError, match="absolute"):
        svc.render(str(work), "x.mp4")
    with pytest.raises(ValueError, match=".mp4"):
        svc.render(str(work), str(tmp_path / "x.mov"))
    with pytest.raises(ValueError, match="range"):
        svc.render(str(work), str(tmp_path / "x.mp4"), range="end")
    with pytest.raises(ValueError, match="unknown job_id"):
        svc.job_status("nope")


def test_partial_narration_names_the_next_step(tmp_path):
    synth = FakeSynth()
    svc = Service(Config(data_dir=tmp_path / "data", tts_attempts=1, backoff=(0,), circuit_pause=0),
                  synthesizer=synth, versions=VERSIONS)
    work = tmp_path / "film"
    _beats(work, ("Hello there friend.",))
    synth.fail_text.add("Hello there friend.")
    job = svc.narrate(str(work))
    svc.drain()
    result = svc.job_status(job["job_id"])["result"]
    assert result["clips_empty"][0]["error_class"] == "NoAudioReceived"
    assert "narrate again" in result["next"]
    assert "fallback" in result["hint"]


def test_layout_skips_dimmed_and_off_camera_boxes():
    dimmed = classify([
        _box(id="head", x=100, y=100, w=600, h=120, text="Headline"),
        _box(id="node", x=150, y=120, w=300, h=100, text="Dimmed node", opacity=0.06),
    ])
    assert dimmed == []
    off_camera = classify([_box(id="far", x=2400, y=500, w=600, h=200, text="Off camera")])
    assert off_camera == []
    cut = classify([_box(id="edge", x=1572, y=600, w=629, h=190, text="MIS backe")])
    assert [issue["kind"] for issue in cut] == ["out_of_frame"]


def test_layout_report_groups_one_problem_across_times():
    issue = {"kind": "collision", "a": "#a", "b": "#b", "text_a": "one", "text_b": "two"}
    body = report([1.0, 2.0, 3.0], {1.0: [issue], 2.0: [dict(issue)], 3.0: []})
    assert body["problems"] == 1
    assert body["issues"][0]["times"] == [1.0, 2.0]
    assert body["by_kind"] == {"collision": 1}


def test_config_reads_toml_then_environment(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    path.write_text(
        'voice = "en-GB-RyanNeural"\nffmpeg = "/opt/ffmpeg/bin/ffmpeg"\nblock_patterns = ["acme"]\ntts_timeout = 25\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("EXPLAINER_MEDIA_PORT", "4100")
    monkeypatch.setenv("EXPLAINER_MEDIA_DATA", str(tmp_path / "data"))  # keep the real settings.json out of it
    cfg = Config.load(path)
    assert cfg.default_voice == "en-GB-RyanNeural"
    assert cfg.ffmpeg == "/opt/ffmpeg/bin/ffmpeg"
    assert cfg.block_patterns == ("acme",)
    assert cfg.tts_timeout == 25.0
    assert cfg.port == 4100


def test_config_rejects_unknown_settings(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('voise = "typo"\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="unknown setting 'voise'"):
        Config.load(path)


def test_data_dir_follows_the_platform(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert default_data_dir() == tmp_path / "xdg" / "explainer-media"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert default_data_dir() == Path.home() / "Library" / "Application Support" / "explainer-media"


def test_jobs_listing_leaves_results_out(svc, tmp_path):
    work = tmp_path / "film"
    _beats(work, ("Hello there friend.",))
    svc.draft_timing(str(work))
    listed = svc.jobs(str(work))["jobs"]
    assert listed and "result" not in listed[0] and listed[0]["has_result"]
    assert json.dumps(listed)
