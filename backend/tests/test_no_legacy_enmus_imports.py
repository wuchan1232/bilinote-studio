"""App code imports the canonical ``app.enums``; ``app.enmus`` stays only as a
re-export for old plugins and scripts (see docs/plans/2026-11-20-studio-0.3.0-design.md)."""
import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def _legacy_import_lines(source: str) -> list[tuple[int, str]]:
    tree = ast.parse(source)
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "app.enmus" or alias.name.startswith("app.enmus."):
                    hits.append((node.lineno, f"import {alias.name}"))
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod == "app.enmus" or mod.startswith("app.enmus."):
                hits.append((node.lineno, f"from {mod} import ..."))
            elif mod == "app" and any(alias.name == "enmus" for alias in node.names):
                hits.append((node.lineno, "from app import enmus"))
    return hits


def test_application_code_does_not_import_the_legacy_package():
    offenders = []
    for path in sorted(BACKEND.glob("*.py")) + sorted((BACKEND / "app").rglob("*.py")):
        relative = path.relative_to(BACKEND).as_posix()
        if relative.startswith("app/enmus/"):
            continue
        for number, desc in _legacy_import_lines(path.read_text(encoding="utf-8-sig")):
            offenders.append(f"{relative}:{number}: {desc}")
    assert not offenders, "use app.enums instead of app.enmus:\n" + "\n".join(offenders)


def test_legacy_package_still_re_exports_the_same_objects():
    from app.enmus.exception import NoteErrorEnum, ProviderErrorEnum
    from app.enmus.note_enums import DownloadQuality
    from app.enmus.task_status_enums import TaskStatus
    import app.enums as enums

    assert (NoteErrorEnum, ProviderErrorEnum, DownloadQuality, TaskStatus) == (
        enums.NoteErrorEnum, enums.ProviderErrorEnum, enums.DownloadQuality, enums.TaskStatus)
