"""Offline tests for related_notes lexical & tag ranking without broken vector hooks."""
from __future__ import annotations

import inspect
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
if "app" not in sys.modules:
    app_pkg = types.ModuleType("app")
    app_pkg.__path__ = [str(BACKEND / "app")]
    sys.modules["app"] = app_pkg

from app.services import note_library, note_storage, related_notes


def _write_note(root: Path, task_id: str, title: str, section_title: str, takeaway: str, platform: str = "bilibili") -> None:
    folder = root / f"note__{task_id}"
    (folder / "_meta").mkdir(parents=True, exist_ok=True)
    (folder / "versions").mkdir(parents=True, exist_ok=True)
    ver_id = f"ver-{task_id}"
    structured = {
        "schema_version": 1,
        "note_style": "knowledge",
        "title": title,
        "sections": [
            {
                "id": "sec-1",
                "title": section_title,
                "level": 2,
                "core_takeaways": [{"spans": [{"text": takeaway, "emphasis": "hl"}]}],
                "blocks": [],
                "annotations": [],
            }
        ],
    }
    (folder / "versions" / f"{ver_id}.json").write_text(json.dumps(structured, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "task": {
            "id": task_id,
            "createdAt": "2026-12-02T00:00:00Z",
            "audioMeta": {"title": title, "platform": platform},
            "markdown": [{"ver_id": ver_id, "content": f"## {section_title}\n{takeaway}"}],
        }
    }
    (folder / "_meta" / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


class RelatedNotesTests(unittest.TestCase):
    def test_find_related_notes_ranks_by_tags_and_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "note_results"
            root.mkdir(parents=True, exist_ok=True)
            _write_note(root, "note-target", "PostgreSQL 连接池架构与性能调优", "HikariCP 参数与最大连接数", "控制最大连接数避免上下文切换雪崩")
            _write_note(root, "note-strong", "HikariCP 连接池高并发压测实践", "连接池超时与连接数公式", "合理配置最大连接数显著提升 PostgreSQL 吞吐")
            _write_note(root, "note-medium", "MySQL 慢查询与索引优化", "连接数监控", "观察数据库连接状态排查阻塞")
            _write_note(root, "note-unrelated", "古典油画光影与颜料调色技巧", "伦勃朗布光法", "使用冷暖色对比塑造立体感")

            entries = {
                "note-target": {"tags": ["数据库", "连接池", "后端"]},
                "note-strong": {"tags": ["数据库", "连接池", "后端"]},
                "note-medium": {"tags": ["数据库"]},
                "note-unrelated": {"tags": ["艺术", "绘画"]},
            }
            with patch.object(note_storage, "ROOT", root), patch.object(
                note_library, "list_entries", return_value={"entries": entries}
            ):
                results = related_notes.find_related_notes("note-target", limit=3)

            ids = [item["task_id"] for item in results]
            self.assertGreaterEqual(len(ids), 1)
            self.assertEqual(ids[0], "note-strong")
            self.assertNotIn("note-unrelated", ids)
            self.assertIn("共同标签", results[0]["reason"])
            self.assertGreater(results[0]["score"], related_notes.MIN_RELATED_SCORE)
            if len(results) >= 2:
                self.assertGreaterEqual(results[0]["score"], results[1]["score"])

    def test_related_notes_module_has_no_broken_vector_import(self):
        self.assertFalse(hasattr(related_notes, "_optional_vector_scores"))
        source = inspect.getsource(related_notes)
        self.assertNotIn("get_vector_store", source)
        self.assertNotIn("_optional_vector_scores", source)
        self.assertNotIn("VECTOR_DB_DIR", source)


if __name__ == "__main__":
    unittest.main()
