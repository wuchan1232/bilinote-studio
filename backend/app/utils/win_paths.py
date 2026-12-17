"""Windows path compatibility helpers for non-ASCII / space-containing directories."""
from __future__ import annotations

import os
from pathlib import Path


def _get_windows_short_path(path_str: str) -> str | None:
    if os.name != "nt" or not path_str:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        get_short = kernel32.GetShortPathNameW
        get_short.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        get_short.restype = wintypes.DWORD

        needed = get_short(path_str, None, 0)
        if not needed:
            return None
        buf = ctypes.create_unicode_buffer(needed)
        written = get_short(path_str, buf, needed)
        if written and written < needed:
            return buf.value
    except Exception:
        return None
    return None


def to_ascii_safe_path(path: Path | str) -> str:
    """Prefer Windows 8.3 short path when a path contains non-ASCII characters.

    Falls back cleanly to the original Unicode path if 8.3 short names are disabled
    on the target volume or on non-Windows platforms.
    """
    resolved = Path(path).resolve()
    text = str(resolved)
    if os.name != "nt" or text.isascii():
        return text

    if resolved.exists():
        short = _get_windows_short_path(text)
        if short:
            return short
        return text

    # Target may not exist yet: try shortening the deepest existing ancestor.
    tail: list[str] = []
    cur = resolved
    while not cur.exists() and cur.parent != cur:
        tail.append(cur.name)
        cur = cur.parent
    if cur.exists():
        short_parent = _get_windows_short_path(str(cur))
        if short_parent:
            return str(Path(short_parent, *reversed(tail)))
    return text
