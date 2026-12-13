from dataclasses import dataclass, field
from typing import Optional

from app.models.audio_model import AudioDownloadResult
from app.models.transcriber_model import TranscriptResult


@dataclass
class NoteResult:
    markdown: str                  # GPT 总结的 Markdown 内容
    transcript: TranscriptResult                # Whisper 转写结果
    audio_meta: AudioDownloadResult  # 音频下载的元信息（title、duration、封面等）
    evidence: dict = field(default_factory=dict)  # Selection provenance; paths relative to the task.
    # None with note_title_set=True clears an automatic name; a manual name is kept by storage.
    note_title: Optional[dict] = None
    note_title_set: bool = False
