"""Tests for structured field weighting and list_library_overview in library_search."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.services import library_search as search, note_folders, note_library, note_storage


class LibrarySearchRankingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='library-search-ranking-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'notes'
        self.patches = [
            patch.object(note_storage, 'ROOT', self.root),
            patch.object(note_folders, 'STATE_PATH', Path(self.temp.name) / 'folders.json'),
            patch.object(note_library, 'STATE_PATH', Path(self.temp.name) / 'library.json'),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        with search._LOCK:
            search._CACHE.clear()
            search._CACHE_BYTES = 0

    def _save_structured_note(self, note_id, title, sections, *, tags=None, folder_id=None, archived=False):
        structured_doc = {
            'schema_version': 2,
            'title': title,
            'sections': sections,
        }
        md_lines = [f'# {title}']
        for sec in sections:
            md_lines.append(f"## {sec['title']}")
            for tk in sec.get('core_takeaways') or []:
                md_lines.append(''.join(s.get('text', '') for s in tk.get('spans') or []))
            for blk in sec.get('blocks') or []:
                if blk.get('type') == 'paragraph':
                    md_lines.append(''.join(s.get('text', '') for s in blk.get('spans') or []))
        note_storage.save_task({
            'id': note_id,
            'status': 'SUCCESS',
            'audioMeta': {'title': title},
            'markdown': [{'ver_id': 'v1', 'content': '\n\n'.join(md_lines), 'structured': structured_doc}],
            'transcript': {'segments': []},
        })
        if tags:
            note_library.update_entries([note_id], {'tags': list(tags)})
        if folder_id:
            note_folders.move_notes([note_id], folder_id)
        if archived:
            note_storage.set_archived(note_id, True)

    def test_title_and_takeaway_hit_outranks_body_only_hit(self):
        # ID 故意把正文重复堆砌的笔记排在字母前，避免靠 source_id 字典序侥幸通过
        self._save_structured_note(
            'note-z-hit',
            title='异步协程事件循环深度解析',
            sections=[{
                'id': 'sec-1',
                'title': '事件循环调度模型',
                'core_takeaways': [
                    {'spans': [{'type': 'plain', 'text': '掌握事件循环任务队列与协程让权机制'}]}
                ],
                'blocks': [
                    {'type': 'paragraph', 'spans': [{'type': 'plain', 'text': '本节总结单线程并发的关键步骤。'}]}
                ],
            }],
        )
        self._save_structured_note(
            'note-a-body',
            title='Web 服务部署杂记',
            sections=[{
                'id': 'sec-1',
                'title': '附录随笔',
                'core_takeaways': [
                    {'spans': [{'type': 'plain', 'text': '容器镜像体积控制要点'}]}
                ],
                'blocks': [
                    {
                        'type': 'paragraph',
                        'spans': [{
                            'type': 'plain',
                            'text': '顺便提一下事件循环，事件循环，事件循环，事件循环，事件循环，正文末尾偶发提到事件循环。',
                        }],
                    }
                ],
            }],
        )

        res = search.search_library('事件循环')
        ids = [r['note_id'] for r in res['results']]
        self.assertEqual(ids[:2], ['note-z-hit', 'note-a-body'])
        self.assertEqual(res['results'][0]['section_id'], 'sec-1')
        self.assertEqual(res['results'][0]['section_title'], '事件循环调度模型')
        self.assertNotIn('_takeaways_text', res['results'][0])

    def test_takeaway_hit_outranks_body_only_hit(self):
        self._save_structured_note(
            'note-a-body',
            title='笔记一',
            sections=[{
                'id': 'sec-1',
                'title': '背景',
                'core_takeaways': [],
                'blocks': [
                    {'type': 'paragraph', 'spans': [{'type': 'plain', 'text': '正文里顺带提到梯度裁剪。'}]}
                ],
            }],
        )
        self._save_structured_note(
            'note-z-takeaway',
            title='笔记二',
            sections=[{
                'id': 'sec-1',
                'title': '稳定训练要点',
                'core_takeaways': [
                    {'spans': [{'type': 'plain', 'text': '通过梯度裁剪避免反向传播爆炸'}]}
                ],
                'blocks': [
                    {'type': 'paragraph', 'spans': [{'type': 'plain', 'text': '常见于深层序列模型训练。'}]}
                ],
            }],
        )
        res = search.search_library('梯度裁剪')
        ids = [r['note_id'] for r in res['results']]
        self.assertEqual(ids[:2], ['note-z-takeaway', 'note-a-body'])

    def test_tag_hit_boosts_relevance(self):
        self._save_structured_note(
            'note-a-body',
            title='日常工程实践',
            sections=[{
                'id': 'sec-1',
                'title': '常规说明',
                'core_takeaways': [],
                'blocks': [
                    {'type': 'paragraph', 'spans': [{'type': 'plain', 'text': '文中提到了硬表面、硬表面、硬表面拓扑规范。'}]}
                ],
            }],
        )
        self._save_structured_note(
            'note-z-tagged',
            title='建模工作流整理',
            tags=['硬表面', 'Blender'],
            sections=[{
                'id': 'sec-1',
                'title': '流程概览',
                'core_takeaways': [],
                'blocks': [
                    {'type': 'paragraph', 'spans': [{'type': 'plain', 'text': '介绍基础建模规范。'}]}
                ],
            }],
        )

        res = search.search_library('硬表面')
        ids = [r['note_id'] for r in res['results']]
        self.assertEqual(ids[:2], ['note-z-tagged', 'note-a-body'])

    def test_chinese_bigram_recall_for_long_phrase(self):
        self._save_structured_note(
            'note-bigram',
            title='摄影棚布光与人像用光基础',
            sections=[{
                'id': 'sec-1',
                'title': '主光与轮廓光',
                'core_takeaways': [
                    {'spans': [{'type': 'plain', 'text': '通过棚拍布光控制主光与轮廓光比例'}]}
                ],
                'blocks': [
                    {'type': 'paragraph', 'spans': [{'type': 'plain', 'text': '适合人像与静物实拍。'}]}
                ],
            }],
        )
        res = search.search_library('人像布光技巧')
        self.assertGreaterEqual(res['total'], 1)
        self.assertEqual(res['results'][0]['note_id'], 'note-bigram')

    def test_list_library_overview_returns_bounded_summary(self):
        for i in range(5):
            self._save_structured_note(
                f'n{i:02}',
                title=f'主题笔记 {i}',
                tags=['AI', 'Python'] if i % 2 == 0 else ['Python'],
                folder_id='learn' if i < 3 else None,
                archived=(i == 2),
                sections=[{
                    'id': 'sec-1',
                    'title': '概览',
                    'core_takeaways': [],
                    'blocks': [{'type': 'paragraph', 'spans': [{'type': 'plain', 'text': '不应出现在概览中的长正文内容' * 40}]}],
                }],
            )
        # 标记一篇为 deletion_pending，确保被排除
        pending_folder = next(self.root.glob('*__n04'))
        manifest_path = pending_folder / '_meta' / 'manifest.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest['deletion_pending'] = True
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')

        overview = search.list_library_overview(limit=3)
        self.assertEqual(overview['total_notes'], 4)
        self.assertEqual(overview['returned_notes'], 3)
        self.assertTrue(overview['has_more'])
        self.assertEqual(len(overview['notes']), 3)
        self.assertNotIn('n04', [n['note_id'] for n in overview['notes']])
        self.assertTrue(all('text' not in n for n in overview['notes']))
        self.assertEqual(overview['top_tags'][0]['tag'], 'Python')
        self.assertEqual(overview['top_tags'][0]['count'], 4)
        self.assertTrue(any(f['id'] == 'learn' and f['note_count'] == 3 for f in overview['folders']))

        filtered = search.list_library_overview(folder_id='learn', limit=10)
        self.assertEqual(filtered['total_notes'], 3)
        self.assertFalse(filtered['has_more'])
        self.assertTrue(any(n['note_id'] == 'n02' and n['archived'] for n in filtered['notes']))


if __name__ == '__main__':
    unittest.main()
