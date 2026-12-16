from __future__ import annotations

import re
import shutil

from fastapi.testclient import TestClient

from app.main import DATA_DIR, app
from app.models import (
    CutSegment,
    ProjectEDL,
    SourceMedia,
    TranscriptWord,
    VideoStyle,
)
from app.services.analyzer import compute_playback_spans
from app.services.subtitles import export_subtitles, remap_source_time

SRT_TIMING_RE = re.compile(
    r"^\d{2}:\d{2}:\d{2},\d{3} --> \d{2}:\d{2}:\d{2},\d{3}$"
)
VTT_TIMING_RE = re.compile(
    r"^\d{2}:\d{2}:\d{2}\.\d{3} --> \d{2}:\d{2}:\d{2}\.\d{3}$"
)


def _edl(
    words: list[tuple[str, float, float]],
    cuts: list[CutSegment] | None = None,
    duration: float = 12.0,
    silence_mode: str = "cut",
    silence_speed: float = 2.5,
) -> ProjectEDL:
    return ProjectEDL(
        projectId="test-subtitles",
        source=SourceMedia(
            filename="test.mp4",
            width=1280,
            height=720,
            fps=30.0,
            duration=duration,
        ),
        words=[
            TranscriptWord(id=f"w_{i}", text=text, start=start, end=end)
            for i, (text, start, end) in enumerate(words)
        ],
        cuts=cuts or [],
        style=VideoStyle(
            silenceMode=silence_mode,  # type: ignore[arg-type]
            silenceSpeed=silence_speed,
        ),
    )


def test_srt_and_vtt_formatting() -> None:
    edl = _edl(
        [
            ("Hello", 0.0, 0.4),
            ("world.", 0.5, 0.9),
            ("Next", 2.0, 2.3),
            ("cue", 2.4, 2.7),
        ]
    )

    srt = export_subtitles(edl, fmt="srt")
    blocks = [block for block in srt.strip().split("\n\n") if block]
    assert len(blocks) == 2
    assert blocks[0].splitlines() == [
        "1",
        "00:00:00,000 --> 00:00:00,900",
        "Hello world.",
    ]
    assert blocks[1].splitlines() == [
        "2",
        "00:00:02,000 --> 00:00:02,700",
        "Next cue",
    ]
    for line in srt.splitlines():
        if "-->" in line:
            assert SRT_TIMING_RE.match(line), line

    vtt = export_subtitles(edl, fmt="vtt")
    assert vtt.startswith("WEBVTT\n\n")
    vtt_blocks = [block for block in vtt[len("WEBVTT\n\n") :].strip().split("\n\n")]
    assert len(vtt_blocks) == 2
    assert vtt_blocks[0].splitlines() == [
        "00:00:00.000 --> 00:00:00.900",
        "Hello world.",
    ]
    assert vtt_blocks[1].splitlines() == [
        "00:00:02.000 --> 00:00:02.700",
        "Next cue",
    ]
    for line in vtt.splitlines():
        if "-->" in line:
            assert VTT_TIMING_RE.match(line), line
    assert not re.search(r"^\d+$", vtt, flags=re.MULTILINE)


def test_timestamp_shift_after_leading_silence_cut() -> None:
    cut = CutSegment(id="cut_0", start=0.0, end=2.0, reason="silence")
    edl = _edl(
        [("After", 3.0, 3.5), ("cut.", 3.6, 4.0)],
        cuts=[cut],
        duration=10.0,
        silence_mode="cut",
    )

    spans = compute_playback_spans(
        edl.source.duration, edl.cuts, edl.style.silenceMode, edl.style.silenceSpeed
    )
    assert remap_source_time(3.0, spans) == 1.0
    assert remap_source_time(1.0, spans) is None

    srt = export_subtitles(edl, fmt="srt")
    # Cue spans source 3.0–4.0s, shifted by the 2.0s cut -> output 1.0–2.0s.
    assert "00:00:01,000 --> 00:00:02,000" in srt
    assert "After cut." in srt


def test_timestamp_shift_across_fast_forward_span() -> None:
    cut = CutSegment(id="cut_0", start=0.0, end=2.0, reason="silence")
    edl = _edl(
        [("Fast", 3.0, 3.5), ("forward.", 3.6, 4.0)],
        cuts=[cut],
        duration=10.0,
        silence_mode="speedup",
        silence_speed=2.5,
    )

    spans = compute_playback_spans(
        edl.source.duration, edl.cuts, edl.style.silenceMode, edl.style.silenceSpeed
    )
    # 2.0s muted at 2.5x -> 0.8s, then 1.0s at 1x -> output 1.8s.
    assert abs((remap_source_time(3.0, spans) or 0.0) - 1.8) < 1e-6
    assert abs((remap_source_time(3.5, spans) or 0.0) - 2.3) < 1e-6
    assert remap_source_time(1.0, spans) is None

    srt = export_subtitles(edl, fmt="srt")
    # Cue spans source 3.0–4.0s: 1.8s–2.8s in edited output time.
    assert "00:00:01,800 --> 00:00:02,800" in srt
    assert "Fast forward." in srt

    vtt = export_subtitles(edl, fmt="vtt")
    assert "00:00:01.800 --> 00:00:02.800" in vtt


def test_empty_transcript_handling() -> None:
    edl = _edl([])
    assert export_subtitles(edl, fmt="srt") == ""
    assert export_subtitles(edl, fmt="vtt") == "WEBVTT\n"

    # Cut-only words produce no spoken output either.
    edl_cut = _edl([("gone", 1.0, 1.5)])
    edl_cut.words[0].cut = True
    assert export_subtitles(edl_cut, fmt="srt") == ""
    assert export_subtitles(edl_cut, fmt="vtt") == "WEBVTT\n"


def test_subtitles_endpoint_on_sample_project() -> None:
    client = TestClient(app)
    created = client.post("/api/projects/sample")
    assert created.status_code == 200
    project_id = created.json()["projectId"]

    try:
        srt_resp = client.get(f"/api/projects/{project_id}/subtitles?format=srt")
        assert srt_resp.status_code == 200
        assert srt_resp.headers["content-type"].startswith("application/x-subrip")
        assert (
            srt_resp.headers["content-disposition"]
            == 'attachment; filename="democut-subtitles.srt"'
        )
        assert " --> " in srt_resp.text
        assert "WEBVTT" not in srt_resp.text

        vtt_resp = client.get(f"/api/projects/{project_id}/subtitles?format=vtt")
        assert vtt_resp.status_code == 200
        assert vtt_resp.headers["content-type"].startswith("text/vtt")
        assert (
            vtt_resp.headers["content-disposition"]
            == 'attachment; filename="democut-subtitles.vtt"'
        )
        assert vtt_resp.text.startswith("WEBVTT")

        default_resp = client.get(f"/api/projects/{project_id}/subtitles")
        assert default_resp.status_code == 200
        assert default_resp.headers["content-type"].startswith("application/x-subrip")
    finally:
        shutil.rmtree(DATA_DIR / project_id, ignore_errors=True)
