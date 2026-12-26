"""Library-wide reads that used to happen once per event, per note or per tool call."""
from collections import Counter

import pytest

from app.services import library_search, note_diagnostics, note_folders, note_library, note_storage, organizer


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(note_storage, "ROOT", tmp_path / "notes")
    monkeypatch.setattr(note_folders, "STATE_PATH", tmp_path / "folders.json")
    monkeypatch.setattr(note_library, "STATE_PATH", tmp_path / "library.json")
    monkeypatch.setattr(organizer, "JOURNAL_ROOT", tmp_path / "plans")
    for number in range(12):
        note_id = f"note{number}"
        note_storage.save_task({"id": note_id, "status": "SUCCESS", "audioMeta": {"title": f"标题{number}"},
                                "markdown": [{"ver_id": "v1", "content": f"# 标题\n正文 {number}"}]})
        note_storage.write_status(note_id, "SUCCESS", "完成")
    return note_storage.ROOT


def count(monkeypatch, module, name):
    calls = []
    original = getattr(module, name)
    monkeypatch.setattr(module, name, lambda *args, **kwargs: calls.append(args) or original(*args, **kwargs))
    return calls


def test_reading_one_note_opens_only_that_note(library, monkeypatch):
    loaded = count(monkeypatch, library_search, "_load")
    page = library_search.read_note_sections("note7")
    assert "正文 7" in page["results"][0]["text"]
    assert [args[1] for args in loaded] == ["note7"]

    broken = next(library.glob("*__note3")) / "_meta" / "manifest.json"
    broken.write_text("{", encoding="utf-8")
    assert library_search.read_note_sections("note7")["warnings"] == []
    for missing in ("note3", "note99"):
        with pytest.raises(FileNotFoundError):
            library_search.read_note_sections(missing)


def test_diagnostic_events_do_not_scan_every_note(library, monkeypatch):
    scans = count(monkeypatch, note_diagnostics, "_trace_files")
    note_diagnostics.start_run("note1")
    note_diagnostics.record_stage("note1", "SUMMARIZING")
    for _ in range(20):
        note_diagnostics.record_event("note1", "model_attempt_started", attempt=1)
    assert len(scans) == 1
    note_diagnostics.record_stage("note1", "SUCCESS")
    assert len(scans) == 2
    summary = note_diagnostics.get_summary("note1")
    assert summary["event_count"] == 23


def test_organizer_reads_each_note_once_per_check(library, monkeypatch):
    archived = "2026-01-01T00:00:00+00:00"
    note_storage.set_archived("note5", True, archived_at=archived)
    reads = Counter()
    original = note_storage.read_text
    monkeypatch.setattr(note_storage, "read_text", lambda path: reads.update([path.parent.parent.name]) or original(path))

    def most_reads(action):
        reads.clear()
        result = action()
        return result, reads[next(library.glob("*__note9")).name]

    plan, seen = most_reads(lambda: organizer.create_plan_from_proposal("整理", [
        {"type": "set_tags", "task_ids": ["note1"], "tags": ["数学"]},
        {"type": "archive", "task_ids": ["note2"]},
        {"type": "restore", "task_ids": ["note5"]}]))
    assert seen == 1
    done, seen = most_reads(lambda: organizer.execute(plan["plan_id"]))
    assert (done["status"], seen) == ("executed", 2)  # before and after the change
    assert note_storage.get_task("note2")["archived_at"] and not note_storage.get_task("note5")["archived_at"]
    undone, seen = most_reads(lambda: organizer.undo(plan["plan_id"]))
    assert (undone["status"], seen) == ("undone", 2)
    assert not note_storage.get_task("note2")["archived_at"]
    assert note_storage.get_task("note5")["archived_at"] == archived
    assert note_library.list_entries()["entries"].get("note1", {}).get("tags", []) == []
