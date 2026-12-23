import struct
import tempfile
import unittest
from pathlib import Path

from app.services import note_storage


def _make_png(width: int, height: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


def _make_jpeg(width: int, height: int, *, exif_pad: int = 32, sof_marker: int = 0xC0) -> bytes:
    app1_body = b"Exif\x00\x00" + (b"\x00" * exif_pad)
    app1 = b"\xff\xe1" + struct.pack(">H", len(app1_body) + 2) + app1_body
    sof_body = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    sof = bytes([0xFF, sof_marker]) + struct.pack(">H", len(sof_body) + 2) + sof_body
    return b"\xff\xd8" + app1 + b"\xff\xff" + sof + b"\xff\xda\x00\x02\xff\xd9"


def _make_gif(width: int, height: int) -> bytes:
    return b"GIF89a" + struct.pack("<HH", width, height) + b"\x00\x00\x00"


def _make_webp_vp8x(width: int, height: int) -> bytes:
    w_bytes = (width - 1).to_bytes(3, "little")
    h_bytes = (height - 1).to_bytes(3, "little")
    payload = b"\x00\x00\x00\x00" + w_bytes + h_bytes
    return b"RIFF" + struct.pack("<I", 4 + 8 + len(payload)) + b"WEBP" + b"VP8X" + struct.pack("<I", len(payload)) + payload


def _make_webp_vp8l(width: int, height: int) -> bytes:
    bits = ((width - 1) & 0x3FFF) | (((height - 1) & 0x3FFF) << 14)
    payload = b"\x2f" + struct.pack("<I", bits)
    return b"RIFF" + struct.pack("<I", 4 + 8 + len(payload)) + b"WEBP" + b"VP8L" + struct.pack("<I", len(payload)) + payload


class NoteImageDimensionsTests(unittest.TestCase):
    def setUp(self):
        self._orig_root = note_storage.ROOT
        self._tmp = tempfile.TemporaryDirectory()
        note_storage.ROOT = Path(self._tmp.name)
        note_storage._IMAGE_DIM_CACHE.clear()

    def tearDown(self):
        note_storage.ROOT = self._orig_root
        note_storage._IMAGE_DIM_CACHE.clear()
        self._tmp.cleanup()

    def test_parse_all_supported_image_headers(self):
        root = Path(self._tmp.name)
        cases = [
            ("a.png", _make_png(1862, 1168), (1862, 1168)),
            ("b.jpg", _make_jpeg(1280, 720, exif_pad=128, sof_marker=0xC0), (1280, 720)),
            ("c.jpeg", _make_jpeg(1080, 1920, exif_pad=16, sof_marker=0xC2), (1080, 1920)),
            ("d.gif", _make_gif(640, 360), (640, 360)),
            ("e.webp", _make_webp_vp8x(1920, 1080), (1920, 1080)),
            ("f.webp", _make_webp_vp8l(1200, 480), (1200, 480)),
            ("broken.jpg", b"not-an-image", None),
        ]
        for name, data, expected in cases:
            p = root / name
            p.write_bytes(data)
            self.assertEqual(note_storage._parse_image_dimensions(p), expected, name)

    def test_get_task_and_list_tasks_expose_image_dimensions(self):
        task_id = "task-img-dims-01"
        note_dir = note_storage.ROOT / f"demo__{task_id}"
        (note_dir / "_meta").mkdir(parents=True)
        (note_dir / "images").mkdir(parents=True)
        (note_dir / "images" / "shot_001.jpg").write_bytes(_make_jpeg(1862, 1168))
        (note_dir / "images" / "shot_002.png").write_bytes(_make_png(640, 360))
        (note_dir / "images" / "ignore.txt").write_text("hello", encoding="utf-8")
        (note_dir / "_meta" / "manifest.json").write_text(
            '{"task":{"id":"task-img-dims-01","status":"SUCCESS","markdown":[],"audioMeta":{"title":"demo"}}}',
            encoding="utf-8",
        )

        task = note_storage.get_task(task_id)
        self.assertIsNotNone(task)
        self.assertEqual(
            task.get("image_dimensions"),
            {"shot_001.jpg": [1862, 1168], "shot_002.png": [640, 360]},
        )

        listed = note_storage.list_tasks()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0].get("image_dimensions"), {"shot_001.jpg": [1862, 1168], "shot_002.png": [640, 360]})

        # Overwrite with different size to verify cache invalidates on size/mtime change.
        (note_dir / "images" / "shot_002.png").write_bytes(_make_png(1280, 720) + b"\x00\x00")
        refreshed = note_storage.get_task(task_id)
        self.assertEqual(refreshed["image_dimensions"]["shot_002.png"], [1280, 720])

    def test_task_without_images_omits_image_dimensions(self):
        task_id = "task-no-imgs-01"
        note_dir = note_storage.ROOT / f"empty__{task_id}"
        (note_dir / "_meta").mkdir(parents=True)
        (note_dir / "_meta" / "manifest.json").write_text(
            '{"task":{"id":"task-no-imgs-01","status":"SUCCESS","markdown":[],"audioMeta":{"title":"empty"}}}',
            encoding="utf-8",
        )
        task = note_storage.get_task(task_id)
        self.assertIsNotNone(task)
        self.assertNotIn("image_dimensions", task)


if __name__ == "__main__":
    unittest.main()
