"""Adjacent identical frames are stored once; the evidence keeps only surviving files."""
from pathlib import Path
from types import SimpleNamespace

from app.utils import video_reader


def test_extract_frames_skips_adjacent_duplicates_when_enabled(tmp_path, monkeypatch):
    colours = [b"frame-a", b"frame-a", b"frame-b", b"frame-b"]

    def fake_ffmpeg(cmd, **_kwargs):
        output = Path(next(arg for arg in cmd if str(arg).endswith(".jpg")))
        output.write_bytes(colours[int(output.stem.split("_")[2])])
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(video_reader.ffmpeg, "probe", lambda *_a, **_k: {"format": {"duration": "4"}})
    monkeypatch.setattr(video_reader.subprocess, "run", fake_ffmpeg)
    reader = video_reader.VideoReader(
        video_path="dummy.mp4", frame_interval=1, frame_mode="fixed",
        frame_dir=str(tmp_path / "frames"), grid_dir=str(tmp_path / "grids"))

    names = [Path(path).name for path in reader.extract_frames(max_frames=10)]

    assert names == ["frame_00_00_000.jpg", "frame_00_02_000.jpg"]
    assert [item["time"] for item in reader.evidence] == [0, 2]
    assert sorted(p.name for p in (tmp_path / "frames").iterdir()) == names
