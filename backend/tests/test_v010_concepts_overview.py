"""Offline v0.10 concept index and overview contract."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.services import note_storage, collection_overview as overview, concept_index as ci
from app.domains.learning.router import router


class Concepts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "notes"
        self.root.mkdir()
        self.notes = {}
        for attr, val in (("ROOT", self.root), ("get_task", self.notes.get)):
            p = patch.object(note_storage, attr, val)
            p.start()
            self.addCleanup(p.stop)

    def save(self, tid, content, pending=False, **fields):
        task = dict(id=tid, audioMeta={"title": tid.upper()},
                    markdown=[dict(ver_id="v1", content=content)], **fields)
        self.notes[tid] = task
        path = self.root / ("course__" + tid) / "_meta" / "manifest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(task=task, deletion_pending=pending)), encoding="utf-8")
        return path

    def test_structure(self):
        sec = {"id": "sec-X", "title": "流程", "timestamp": 80,
               "blocks": [{"spans": [{"text": "FastAPI", "emphasis": "hl"},
                                     {"text": "HTTP", "emphasis": "code"},
                                     {"text": "接口", "emphasis": "ul"}]},
                          {"rows": [[{"spans": [{"text": "端口"}]}, "不提取"]]}],
               "core_takeaways": [{"spans": [{"text": "核心结论"}]}]}
        doc = {"sections": [sec]}
        rows = ci.extract_note_concepts("a", {}, doc, ["协议", "A", "123", "内容", "长"*37])
        self.assertEqual({x["term_key"] for x in rows}, {"流程","fastapi","http","接口","端口","核心结论","协议"})
        self.assertEqual(rows[0]["section_id"], "sec-X")
        digest = overview.episode_digest({"markdown": [{"structured": doc}]}, 1000)
        for key in ("流程 [01:20 t=80]", "端口", "FastAPI", "核心结论"):
            self.assertIn(key, digest)

    def test_markdown(self):
        self.save("a", "## 层次\n`Python` **加粗** ==高亮==\n### 实例\n| 速率 | 数据 |")
        rows = ci.extract_note_concepts("a", self.notes["a"])
        self.assertEqual({x["term_key"] for x in rows}, {"层次","python","加粗","高亮","实例","速率"})
        self.assertEqual(len(ci.extract_note_concepts("a", self.notes["a"], tags=[f"Tag{i}" for i in range(90)])), 40)

    def test_incremental(self):
        self.save("a", "`Python` **SQLite**")
        self.save("b", "`python` **SQLite**")
        c = self.save("c", "`sqlite`")
        ci.index_note("a")
        shared = ci.get_note_backlinks("a", limit_notes_per_concept=1)["concepts"]
        self.assertEqual((shared[0]["mention_count"], len(shared[0]["mentions"])), (2, 1))
        with patch.object(ci, "extract_note_concepts", wraps=ci.extract_note_concepts) as extract:
            self.assertEqual(len(ci.query_concept("yth")["items"]), 2)
            extract.assert_not_called()
            self.save("b", "`Java`")
            self.assertEqual(len(ci.query_concept("python")["items"]), 1)
            self.assertEqual(extract.call_count, 1)
        c.unlink()
        self.assertFalse(ci.get_note_backlinks("a")["concepts"])
        self.save("b", "`Java`", archived_at="now")
        self.assertFalse(ci.query_concept("java")["items"])
        self.save("b", "`Java`", pending=True)
        self.assertFalse(ci.query_concept("java")["items"])
        (self.root / "_tombstones").mkdir()
        (self.root / "_tombstones/a.json").touch()
        ci.index_note("a")
        self.assertFalse(ci.query_concept("python")["items"])
        with self.assertRaises(FileNotFoundError):
            ci.get_note_backlinks("a")

    def test_rollback(self):
        self.save("a", "`Alpha`")
        ci.index_note("a")
        with patch.object(ci, "extract_note_concepts", return_value=[{}]):
            with self.assertRaises(ci.sqlite3.ProgrammingError):
                ci.index_note("a")
        self.assertEqual(len(ci.query_concept("alpha")["items"]), 1)
        ci.remove_note("a")
        with ci._database() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM concepts").fetchone()[0], 0)

    def test_api(self):
        self.save("a", "`Alpha`")
        self.save("b", "`Alpha`")
        app = FastAPI()
        app.include_router(router, prefix="/api")
        with TestClient(app) as client:
            for prefix in ("/api/learning", "/api"):
                route = prefix + "/notes/a/concepts"
                self.assertIn("Alpha", client.get(route).text)
                self.assertIn("400", client.get(route + "?limit=0").text)
            self.assertIn("404", client.get("/api/notes/missing/concepts").text)
            search = "/api/learning/concepts/search?term=alp"
            self.assertIn("Alpha", client.get(search).text)
            self.assertEqual(client.get(search + "&limit=51").status_code, 422)

    def test_links_and_prompt(self):
        sources = [{"id": "abc123"}]
        prompt = overview.build_messages("Course", sources)[1]["content"]
        for text in ("跨集核心概念与参数对照表", "## 知识点依赖", "章节先后依赖脉络", "flowchart LR", "?t=SEC"):
            self.assertIn(text, prompt)
        keep = " ".join("[ok](#note/abc123" + x + ")" for x in ("", "#sec-1", "?t=75", "?t=1.5#sec-2"))
        bad = "[wrong](#note/nope) [minus](#note/abc123?t=-1) [web](https://example.org) [url](javascript:void(0))"
        result = overview.finalize_markdown(keep + " " + bad, "Course", sources)
        self.assertIn(keep + " wrong minus [web](https://example.org) url", result)

    def test_external_link_policy(self):
        sources = [{"id": "abc123"}]
        for target in ("https://docs.example.net:8443/a?q=1#r", "https://例子.中国/路径",
                       "HTTPS://example.org/wiki/Test_(example)", "https://[::1]/doc"):
            link = f"[资料]({target})"
            self.assertIn(link, overview.finalize_markdown(link, "Course", sources))
        for target in ("https://user:pass@example.net", "https://@example.net",
                       "http://example.net", "javascript:alert(1)", "//example.net",
                       "https://example.net:99999", "https:///oops", "https://foo\\@bar",
                       "https://example.net/x%0a", "https://exa\tmple.net", "https://example.net/\ncmd",
                       "#note/abc123?t=2&bad=x", "#note/abc123?t=NaN", "#note/other?t=9"):
            result = overview.finalize_markdown(f"[资料]({target})", "Course", sources)
            self.assertIn("\n\n资料\n\n", result)
