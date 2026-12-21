from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import DATA_DIR, app
from app.services.sample_demo import create_sample_walkthrough


def test_the_sample_opens_as_a_finished_walkthrough_film(tmp_path: Path) -> None:
    edl = create_sample_walkthrough(tmp_path)
    proj_dir = tmp_path / edl.projectId

    assert (proj_dir / "normalized.mp4").stat().st_size > 100_000
    assert (proj_dir / "edl.json").is_file()
    assert edl.source.mediaUrl == f"/media/{edl.projectId}/normalized.mp4"
    assert 30 < edl.source.duration < 45
    assert edl.status == "ready"

    # It carries what a generated film carries: cards from start to finish, a pointer and zooms.
    kinds = [card.kind for card in edl.cards]
    assert kinds[0] == "title" and kinds[-1] == "end" and "section" in kinds
    assert edl.cards[0].start < 0.5
    assert abs(edl.cards[-1].start + edl.cards[-1].duration - edl.source.duration) < 0.2
    assert edl.cards[-1].duration < 5
    assert edl.pointer is not None
    assert sum(1 for event in edl.pointer.events if event.kind == "click") >= 3
    assert len(edl.zoomKeyframes) >= 3
    assert edl.generation is not None and edl.generation.format == "film"
    # A film plays without a voice-over, over music.
    assert edl.sound is not None and edl.sound.voice.muted and not edl.sound.music.muted
    assert edl.waveform is not None and edl.waveform.peaks

    # Two samples are two separate projects.
    again = create_sample_walkthrough(tmp_path)
    assert again.projectId != edl.projectId


def test_the_sample_button_gets_the_film() -> None:
    client = TestClient(app)
    response = client.post("/api/projects/sample", params={"kind": "film"})
    assert response.status_code == 200, response.text
    body = response.json()
    try:
        assert body["source"]["filename"] == "brightdesk-walkthrough.mp4"
        assert [card["kind"] for card in body["cards"]][0] == "title"
        media = client.get(body["source"]["mediaUrl"], headers={"Range": "bytes=0-1023"})
        assert media.status_code in (200, 206)
    finally:
        shutil.rmtree(DATA_DIR / body["projectId"], ignore_errors=True)
