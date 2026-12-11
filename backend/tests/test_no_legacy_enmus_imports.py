"""App code imports the canonical ``app.enums``; ``app.enmus`` stays only as a
re-export for old plugins and scripts (see docs/plans/2026-11-20-studio-0.3.0-design.md)."""
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
LEGACY = re.compile(r"\bapp\.enmus\b|from\s+app\s+import\s+enmus\b")


def test_application_code_does_not_import_the_legacy_package():
    offenders = []
    for path in sorted(BACKEND.glob("*.py")) + sorted((BACKEND / "app").rglob("*.py")):
        relative = path.relative_to(BACKEND).as_posix()
        if relative.startswith("app/enmus/"):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            if LEGACY.search(line) and not line.lstrip().startswith(("#", '"""')):
                offenders.append(f"{relative}:{number}: {line.strip()}")
    assert not offenders, "use app.enums instead of app.enmus:\n" + "\n".join(offenders)


def test_legacy_package_still_re_exports_the_same_objects():
    from app.enmus.exception import NoteErrorEnum, ProviderErrorEnum
    from app.enmus.note_enums import DownloadQuality
    from app.enmus.task_status_enums import TaskStatus
    import app.enums as enums

    assert (NoteErrorEnum, ProviderErrorEnum, DownloadQuality, TaskStatus) == (
        enums.NoteErrorEnum, enums.ProviderErrorEnum, enums.DownloadQuality, enums.TaskStatus)
