"""Backlog #1: exercise the original functions without starting the app or network."""
import ast
import json
import logging
import math
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from typing import List, Optional

BACKEND = Path(__file__).resolve().parents[1]


def load_definition(relpath, name):
    # Do not import note.py: its module setup reads runtime config and creates directories.
    path = BACKEND / relpath
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    [definition] = [node for node in tree.body if getattr(node, "name", None) == name]
    ns = dict(json=json, math=math, Path=Path, List=List, Optional=Optional,
              logger=logging.getLogger(__name__),
              TranscriptSegment=SimpleNamespace, TranscriptResult=SimpleNamespace)
    exec(compile(ast.Module([definition], []), str(path), "exec"), ns)
    return ns[name]


class SubtitleBacklog1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fetcher = load_definition("app/downloaders/youtube_subtitle.py", "YouTubeSubtitleFetcher")
        cls.read_cache = staticmethod(load_definition("app/services/note.py", "_read_transcript_cache"))

    def test_fetch_attribute_and_dictionary_tracks_without_repr(self):
        track = SimpleNamespace(language_code="en", language="English", is_generated=False)
        track.fetch = lambda: [
            SimpleNamespace(text=" first ", start=5.7, duration=3.239),
            SimpleNamespace(text=" ", start=0, duration=1),
            {"text": " second ", "start": 12.5, "duration": 0.25},
        ]

        class Tracks(list):
            def find_manually_created_transcript(self, langs):
                return self[0]

        fetcher = self.fetcher.__new__(self.fetcher)
        fetcher._api = Mock()
        fetcher._api.list.return_value = Tracks([track])
        result = fetcher.fetch_subtitles("offline")
        self.assertEqual(result.full_text, "first second")
        self.assertEqual([s.text for s in result.segments], ["first", "second"])
        self.assertAlmostEqual(result.segments[0].start, 5.7)
        self.assertAlmostEqual(result.segments[0].end, 8.939)
        self.assertEqual((result.segments[1].start, result.segments[1].end), (12.5, 12.75))

    def cached(self, *rows):
        path = Mock(spec=Path)
        path.read_text.return_value = json.dumps({"language": "zh", "segments": rows})
        return self.read_cache(path)

    def test_recovers_escaped_text_times_and_mixed_cache(self):
        text = "甲's \"台词\", start=9)\\路径\n下一行"
        old = f"FetchedTranscriptSnippet(text={text!r}, start=5.7, duration=3.239)"
        result = self.cached({"text": old, "start": 0, "end": 0},
                             {"text": "乙", "start": 10, "end": 11})
        self.assertEqual(result.full_text, text + " 乙")
        self.assertEqual(result.segments[0].text, text)
        self.assertEqual(result.segments[0].start, 5.7)
        self.assertAlmostEqual(result.segments[0].end, 8.939)
        self.assertEqual((result.segments[1].start, result.segments[1].end), (10, 11))

    def test_unrecoverable_markers_and_invalid_times_invalidate_entire_cache(self):
        for bad in (
            "prefix FetchedTranscriptSnippet(text='a', start=1, duration=2)",
            "FetchedTranscriptSnippet(text='a' + 'b', start=1, duration=2)",
            "FetchedTranscriptSnippet(text='FetchedTranscriptSnippet(', start=1, duration=2)",
            "FetchedTranscriptSnippet(text='a', start=1, duration=-1)",
            "FetchedTranscriptSnippet(text='a', start=1e999, duration=2)",
            "FetchedTranscriptSnippet(text='a', start=1e308, duration=1e308)",
            "FetchedTranscriptSnippet(text='a', start=1)",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.cached({"text": "正常", "start": 0, "end": 1},
                            {"text": bad, "start": 0, "end": 0})


if __name__ == "__main__":
    unittest.main()
