"""Work the backend repeats while the app is idle must stay cheap."""
import logging
import os
from logging.handlers import RotatingFileHandler

import ffmpeg_helper
from app.utils import logger as logger_module


def test_health_poll_starts_ffmpeg_once(tmp_path, monkeypatch):
    suffix = ".exe" if os.name == "nt" else ""
    for name in ("ffmpeg", "ffprobe"):
        (tmp_path / (name + suffix)).write_bytes(b"one")
    monkeypatch.setenv("FFMPEG_BIN_PATH", str(tmp_path))
    monkeypatch.setattr(ffmpeg_helper, "_verified", None, raising=False)
    started = []
    monkeypatch.setattr(ffmpeg_helper.subprocess, "run", lambda command, **_kwargs: started.append(command[0]))

    assert all(ffmpeg_helper.check_ffmpeg_exists() for _ in range(5))
    assert len(started) == 2

    # A replaced program is checked again, and a broken one is not remembered.
    (tmp_path / ("ffmpeg" + suffix)).write_bytes(b"another")

    def broken(command, **_kwargs):
        started.append(command[0])
        raise OSError("not a valid program")
    monkeypatch.setattr(ffmpeg_helper.subprocess, "run", broken)
    assert not ffmpeg_helper.check_ffmpeg_exists()
    assert not ffmpeg_helper.check_ffmpeg_exists()
    assert len(started) == 4


def test_log_file_has_a_size_limit():
    handlers = [handler for handler in logger_module.get_logger("size-limit").handlers
                if isinstance(handler, logging.FileHandler)]
    assert [type(handler) for handler in handlers] == [RotatingFileHandler]
    assert handlers[0].maxBytes and handlers[0].backupCount


def test_responses_are_not_compressed_on_the_event_loop():
    import main

    assert not [item for item in main.app.user_middleware if "GZip" in item.cls.__name__]
