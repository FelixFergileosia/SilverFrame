import json
import subprocess
from pathlib import Path

from explainer_media.config import Config
from explainer_media.service import Service
from explainer_media.versions import Versions

VERSIONS = Versions("1.0.0", "test", "chromium-test", "ffmpeg-test")
FONTS = Path(__file__).resolve().parents[1] / "explainer_media" / "fonts"


def _service(tmp_path, **overrides):
    cfg = Config(
        data_dir=tmp_path / "data",
        backoff=(0, 0, 0),
        circuit_pause=0,
        render_workers=2,
        chunk_seconds=overrides.pop("chunk_seconds", 10),
        fonts_dir=FONTS,
        **overrides,
    )
    return Service(cfg, versions=VERSIONS)


def _scene(work: Path, body: str, total: float = 1.0) -> None:
    work.mkdir(parents=True, exist_ok=True)
    (work / "scene.html").write_text(body, encoding="utf-8")
    (work / "timing.js").write_text(
        "window.TIMING = " + json.dumps({
            "total": total,
            "beats": [{"id": "b0", "start": 0.0, "end": total, "s": [{"start": 0.0, "end": total * 0.5, "sub": "Hello"}]}],
        }) + ";\n",
        encoding="utf-8",
    )


OVERLAP = """<!doctype html><html><head><meta charset="utf-8"></head>
<body style="margin:0;width:1920px;height:1080px;background:#10241c">
<div id="a" class="callout" style="position:absolute;left:100px;top:100px;width:220px;height:48px">one</div>
<div id="b" class="callout" style="position:absolute;left:140px;top:120px;width:220px;height:48px">two</div>
<div id="low" class="callout" style="position:absolute;left:100px;top:960px;width:220px;height:40px">low</div>
<script>window.READY = true; function seek(t) {}</script>
</body></html>
"""


def test_check_layout_reads_boxes(tmp_path):
    work = tmp_path / "film"
    _scene(work, OVERLAP, total=2.0)
    svc = _service(tmp_path)
    queued = svc.check_layout(str(work), times=[0.2])
    svc.drain()
    done = svc.job_status(queued["job_id"])
    assert done["state"] == "succeeded"
    kinds = {issue["kind"] for issue in done["result"]["issues"]}
    assert "collision" in kinds
    assert "subtitle_zone" in kinds
    assert "pacing" in done["result"]["not_checked"]
    again = svc.check_layout(str(work), times=[0.2])
    assert again["state"] == "succeeded"
    assert again["job_id"] == queued["job_id"]
    still = svc.stills(str(work), times=[0.2, 0.8])
    svc.drain()
    shown = svc.job_status(still["job_id"])
    assert shown["state"] == "succeeded", shown.get("last_error")
    assert Path(shown["result"]["stills"][0]).is_file()
    assert Path(shown["result"]["contact_sheets"][0]).is_file()


def test_render_range_reuses_untouched_chunks(tmp_path):
    work = tmp_path / "film"
    _scene(
        work,
        """<!doctype html><html><head><meta charset="utf-8"></head>
<body style="margin:0;width:1920px;height:1080px;background:#112233">
<script>
window.READY = true;
function seek(t) { document.body.style.background = t < 0.2 ? "#112233" : "#332211"; }
</script></body></html>
""",
        total=0.4,
    )
    wav = work / "narration.wav"
    subprocess.check_call(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.4", "-ar", "48000", str(wav)],
        stdout=subprocess.DEVNULL,
    )
    svc = _service(tmp_path, chunk_seconds=0.2)
    out = tmp_path / "film.mp4"
    queued = svc.render(str(work), str(out), fps=10)
    svc.drain()
    done = svc.job_status(queued["job_id"])
    assert done["state"] == "succeeded", done.get("last_error")
    assert done["result"]["chunks_rendered"] == 2
    assert Path(done["result"]["frames"][0]).is_file()
    assert out.with_suffix(".srt").is_file() or not (work / "narration.srt").is_file()

    # A one-character scene edit changes every chunk key. Range re-renders the overlap only.
    html = (work / "scene.html").read_text(encoding="utf-8").replace("#332211", "#334422")
    (work / "scene.html").write_text(html, encoding="utf-8")
    patched = tmp_path / "film-patched.mp4"
    second = svc.render(str(work), str(patched), fps=10, range="0.2-0.4")
    svc.drain()
    result = svc.job_status(second["job_id"])
    assert result["state"] == "succeeded", result.get("last_error")
    assert result["result"]["range_patched"] is True
    assert result["result"]["chunks_rendered"] == 1
    assert result["result"]["chunks_from_previous_render"] == 1


def test_render_creates_a_missing_output_folder(tmp_path):
    work = tmp_path / "film"
    _scene(work, "<script>window.READY = true; function seek(t) {}</script>", total=0.3)
    subprocess.check_call(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", "0.3", str(work / "narration.wav")],
        stdout=subprocess.DEVNULL,
    )
    svc = _service(tmp_path)
    out = tmp_path / "not" / "yet" / "there.mp4"
    job = svc.render(str(work), str(out), fps=10)
    svc.drain()
    done = svc.job_status(job["job_id"])
    assert done["state"] == "succeeded", done.get("last_error")
    assert out.is_file()


def test_scene_edited_after_queue_fails_and_caches_nothing(tmp_path):
    work = tmp_path / "film"
    _scene(work, OVERLAP, total=2.0)
    svc = _service(tmp_path)
    queued = svc.stills(str(work), times=[0.2])
    (work / "scene.html").write_text(OVERLAP.replace("one", "uno"), encoding="utf-8")
    svc.drain()
    done = svc.job_status(queued["job_id"])
    assert done["state"] == "failed"
    assert "scene files changed" in done["last_error"]
    assert not list((svc.config.data_dir / "cache" / "frames").glob("*.png"))


def test_layout_ignore_attribute_and_report_file(tmp_path):
    work = tmp_path / "film"
    marked = OVERLAP.replace('<div id="b" class="callout"', '<div id="b" class="callout" data-layout-ignore')
    _scene(work, marked, total=2.0)
    svc = _service(tmp_path)
    queued = svc.check_layout(str(work), times=[0.2])
    svc.drain()
    result = svc.job_status(queued["job_id"])["result"]
    assert "collision" not in result["by_kind"]
    assert Path(result["detail"]).is_file()


def test_scene_without_seek_is_named(tmp_path):
    work = tmp_path / "film"
    _scene(work, "<script>window.READY = true;</script>", total=1.0)
    svc = _service(tmp_path)
    queued = svc.stills(str(work), times=[0.2])
    svc.drain()
    done = svc.job_status(queued["job_id"])
    assert done["state"] == "failed"
    assert "seek(t)" in done["last_error"]


def test_doctor_smoke_renders_the_bundled_example(tmp_path):
    from explainer_media.doctor import smoke

    outcome = smoke(Config(data_dir=tmp_path / "unused", fonts_dir=FONTS))
    assert outcome["ok"], outcome
    assert [row["step"] for row in outcome["steps"]] == ["draft_timing", "check_layout", "stills", "render"]


def test_render_takes_workers_per_call_and_draft_renders_small(tmp_path):
    import os

    import pytest

    work = tmp_path / "film"
    _scene(work, "<script>window.READY = true; function seek(t) {}</script>", total=0.4)
    subprocess.check_call(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", "0.4", str(work / "narration.wav")],
        stdout=subprocess.DEVNULL,
    )
    svc = _service(tmp_path, chunk_seconds=0.2)
    cpus = os.cpu_count() or 1
    with pytest.raises(ValueError, match="logical CPUs"):
        svc.render(str(work), str(tmp_path / "x.mp4"), fps=10, workers=cpus + 1)
    final = svc.render(str(work), str(tmp_path / "final.mp4"), fps=10, workers=1)
    svc.drain()
    done = svc.job_status(final["job_id"])
    assert done["state"] == "succeeded", done.get("last_error")
    assert done["result"]["workers"] == 1
    # The worker count changes speed, not the film: asking again with other workers is the same job.
    assert svc.render(str(work), str(tmp_path / "final.mp4"), fps=10, workers=2)["job_id"] == final["job_id"]

    with pytest.raises(ValueError, match="draft"):
        svc.render(str(work), str(tmp_path / "draft.mp4"), draft=True, range="0-0.2")
    draft = svc.render(str(work), str(tmp_path / "draft.mp4"), fps=30, draft=True)
    svc.drain()
    shown = svc.job_status(draft["job_id"])
    assert shown["state"] == "succeeded", shown.get("last_error")
    assert shown["result"]["draft"] is True
    probe = json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,r_frame_rate", "-of", "json",
         str(tmp_path / "draft.mp4")], text=True))["streams"][0]
    assert probe["width"] == 960 and probe["r_frame_rate"] == "15/1"
    assert svc.status()["logical_cpus"] == cpus
