"""Per-task hints for transcribers, passed without changing their interface.

Transcriber instances are cached and shared between tasks, so a hint cannot
live on the instance. A ``ContextVar`` keeps it per thread / per task: the
note pipeline wraps transcription in ``transcription_hints(title=...)`` and a
transcriber that can use the hint reads ``current_hints()``.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator, Optional


@dataclass(frozen=True)
class TranscriptionHints:
    title: Optional[str] = None


_EMPTY = TranscriptionHints()
_current: ContextVar[TranscriptionHints] = ContextVar("transcription_hints", default=_EMPTY)


def current_hints() -> TranscriptionHints:
    return _current.get()


@contextmanager
def transcription_hints(title: Optional[str] = None) -> Iterator[TranscriptionHints]:
    hints = TranscriptionHints(title=(title or "").strip() or None)
    token = _current.set(hints)
    try:
        yield hints
    finally:
        _current.reset(token)
