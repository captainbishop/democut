from __future__ import annotations

import io
import json
import shutil
import uuid
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import DATA_DIR, app
from app.models import ProjectEDL, SourceMedia, VideoStyle
from app.services.backdrops import ALL_IDS, BACKDROP_PRESETS, PRESET_IDS, build_backdrop

PRESETS_JSON = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "engine"
    / "backdrop-presets.json"
)


def _normalize(items: list[dict]) -> list[dict]:
    out = []
    for item in items:
        clean = dict(item)
        if "at" in clean:
            clean["at"] = [float(v) for v in clean["at"]]
        if "stops" in clean:
            clean["stops"] = [[float(pos), color.lower()] for pos, color in clean["stops"]]
        if "color" in clean:
            clean["color"] = clean["color"].lower()
        out.append(clean)
    return out


def test_preset_table_matches_frontend() -> None:
    frontend = json.loads(PRESETS_JSON.read_text(encoding="utf-8"))
    assert _normalize(BACKDROP_PRESETS) == _normalize(frontend)


def test_model_accepts_every_backdrop_id() -> None:
    for backdrop_id in ALL_IDS:
        assert VideoStyle(backdrop=backdrop_id).backdrop == backdrop_id
    assert len(PRESET_IDS) == len(set(PRESET_IDS)) == 18


def test_backdrop_image_name_rejects_path_traversal() -> None:
    with pytest.raises(ValueError):
        VideoStyle(backdropImage="../../edl.json")
    with pytest.raises(ValueError):
        VideoStyle(backdropColor="red")


@pytest.mark.parametrize("backdrop_id", PRESET_IDS)
def test_every_preset_renders(backdrop_id: str) -> None:
    canvas = build_backdrop(64, 36, VideoStyle(backdrop=backdrop_id))
    assert canvas.shape == (36, 64, 3)
    assert canvas.dtype == np.uint8


def test_solid_and_custom_backdrops_use_exact_colors() -> None:
    white = build_backdrop(32, 18, VideoStyle(backdrop="solid-white"))
    assert tuple(int(v) for v in white[5, 5]) == (0xF5, 0xF4, 0xF4)  # BGR of #f4f4f5

    custom = build_backdrop(32, 18, VideoStyle(backdrop="custom-color", backdropColor="#102030"))
    assert tuple(int(v) for v in custom[9, 16]) == (0x30, 0x20, 0x10)

    gradient = build_backdrop(
        200,
        20,
        VideoStyle(
            backdrop="custom-gradient",
            backdropColor="#000000",
            backdropColor2="#ffffff",
            backdropAngle=90,
        ),
    )
    # 90deg runs left to right.
    assert int(gradient[10, 1, 0]) < 10
    assert int(gradient[10, 198, 0]) > 245


def test_custom_image_is_cover_fitted_and_falls_back_when_missing(tmp_path: Path) -> None:
    img = np.zeros((100, 300, 3), dtype=np.uint8)
    img[:, :150] = (0, 0, 255)  # left half red (BGR)
    img[:, 150:] = (255, 0, 0)  # right half blue
    import cv2

    cv2.imwrite(str(tmp_path / "backdrop-abcdef12.jpg"), img)
    style = VideoStyle(backdrop="custom-image", backdropImage="backdrop-abcdef12.jpg")
    canvas = build_backdrop(160, 90, style, project_dir=tmp_path)
    assert canvas.shape == (90, 160, 3)
    assert canvas[45, 5, 2] > 200  # left edge is red
    assert canvas[45, 154, 0] > 200  # right edge is blue

    missing = VideoStyle(
        backdrop="custom-image",
        backdropImage="backdrop-00000000.jpg",
        backdropColor="#204060",
    )
    fallback = build_backdrop(16, 9, missing, project_dir=tmp_path)
    assert tuple(int(v) for v in fallback[4, 8]) == (0x60, 0x40, 0x20)


def _create_project() -> tuple[str, Path]:
    project_id = f"test_{uuid.uuid4().hex[:10]}"
    proj_dir = DATA_DIR / project_id
    proj_dir.mkdir(parents=True, exist_ok=True)
    edl = ProjectEDL(
        projectId=project_id,
        source=SourceMedia(filename="x.mp4", width=640, height=360, fps=30, duration=2.0),
        status="ready",
    )
    (proj_dir / "edl.json").write_text(edl.model_dump_json(indent=2), encoding="utf-8")
    return project_id, proj_dir


def _png_bytes(width: int = 400, height: int = 300) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (20, 120, 200)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_backdrop_image_upload_replace_and_delete() -> None:
    project_id, proj_dir = _create_project()
    client = TestClient(app)
    try:
        first = client.post(
            f"/api/projects/{project_id}/backdrop-image",
            files={"file": ("wallpaper.png", _png_bytes(), "image/png")},
        )
        assert first.status_code == 200, first.text
        style = first.json()["style"]
        assert style["backdrop"] == "custom-image"
        first_name = style["backdropImage"]
        assert (proj_dir / first_name).is_file()

        second = client.post(
            f"/api/projects/{project_id}/backdrop-image",
            files={"file": ("other.jpg", _png_bytes(3000, 2000), "image/jpeg")},
        )
        assert second.status_code == 200, second.text
        second_name = second.json()["style"]["backdropImage"]
        assert second_name != first_name
        assert not (proj_dir / first_name).exists()
        with Image.open(proj_dir / second_name) as saved:
            assert max(saved.size) <= 2560

        removed = client.delete(f"/api/projects/{project_id}/backdrop-image")
        assert removed.status_code == 200
        assert removed.json()["style"]["backdropImage"] is None
        assert removed.json()["style"]["backdrop"] == "custom-color"
        assert not list(proj_dir.glob("backdrop-*.jpg"))
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)


def test_backdrop_image_rejects_wrong_type_and_fake_images() -> None:
    project_id, proj_dir = _create_project()
    client = TestClient(app)
    try:
        gif = client.post(
            f"/api/projects/{project_id}/backdrop-image",
            files={"file": ("anim.gif", b"GIF89a", "image/gif")},
        )
        assert gif.status_code == 400
        assert gif.json()["code"] == "unsupported_file"

        fake = client.post(
            f"/api/projects/{project_id}/backdrop-image",
            files={"file": ("fake.png", b"not really an image", "image/png")},
        )
        assert fake.status_code == 400
        assert not list(proj_dir.glob("backdrop-*"))
    finally:
        shutil.rmtree(proj_dir, ignore_errors=True)
