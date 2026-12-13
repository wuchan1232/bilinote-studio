"""Semantic layer for library search: index sync, querying, fusion and fallbacks.

A fake embedder stands in for the provider, so no network is used.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import semantic_search as semantic_router
from app.services import library_search as search, note_folders, note_library, note_storage
from app.services import semantic_search as semantic

GROUPS = (('猫', '喵', '小猫'), ('狗', '犬'), ('建模', '模型', '拓扑'), ('烘焙', '贴图'), ('预算', '花销', '开支'))
PROVIDER = {'id': 'p1', 'name': '测试服务商', 'protocol': 'openai-chat', 'api_key': 'k', 'base_url': 'https://embed.test/v1'}


def fake_vector(text):
    vector = [float(sum(text.count(word) for word in group)) for group in GROUPS]
    return vector + [0.05]


class SemanticSearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='semantic-search-test-')
        base = Path(self.temp.name)
        self.root = base / 'notes'
        self.calls = []
        self.providers = {'p1': dict(PROVIDER)}

        def make_embedder(settings, provider):
            def embed(texts):
                self.calls.append((settings['model'], list(texts)))
                return [fake_vector(text) for text in texts]
            return embed

        self.patches = [patch.object(note_storage, 'ROOT', self.root),
                        patch.object(note_folders, 'STATE_PATH', base / 'folders.json'),
                        patch.object(note_library, 'STATE_PATH', base / 'library.json'),
                        patch.object(semantic, 'STATE_DIR', base / 'state'),
                        patch.object(semantic, 'INDEXER', semantic.SemanticIndexer()),
                        patch.object(semantic, '_make_embedder', make_embedder),
                        patch.object(semantic, '_provider', lambda pid: self.providers.get(pid)),
                        patch.object(semantic, 'eligible_providers',
                                     lambda: [{'id': p['id'], 'name': p['name'], 'api_key_configured': True}
                                              for p in self.providers.values()])]
        for item in self.patches:
            item.start()
        with search._LOCK:
            search._CACHE.clear()
            search._CACHE_BYTES = 0
        semantic._QUERY_CACHE.clear()
        semantic._MATRIX.update(key=None, generation=-1, rows=[], matrix=None)

    def tearDown(self):
        semantic.INDEXER.cancel()
        semantic.INDEXER.wait(5)
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def note(self, note_id, text, title='笔记', version='v1'):
        note_storage.save_task({'id': note_id, 'status': 'SUCCESS', 'audioMeta': {'title': title},
                                'markdown': [{'ver_id': version, 'content': text}],
                                'transcript': {'segments': []}})

    def enable(self, model='embed-a'):
        semantic.save_settings(True, 'p1', model)

    def sync(self):
        self.assertTrue(semantic.INDEXER.start())
        semantic.INDEXER.wait(10)
        state = semantic.INDEXER.state()
        self.assertEqual(state['status'], 'done', state)

    def embedded_texts(self):
        return [text for _, texts in self.calls for text in texts]

    # ------------------------------------------------------------ settings

    def test_settings_validation_and_defaults(self):
        self.assertEqual(semantic.read_settings(), {'enabled': False, 'provider_id': '', 'model': ''})
        with self.assertRaises(ValueError):
            semantic.save_settings('yes', 'p1', 'm')
        with self.assertRaises(ValueError):
            semantic.save_settings(True, '', 'm')
        with self.assertRaises(ValueError):
            semantic.save_settings(True, 'missing', 'm')
        self.providers['p2'] = {**PROVIDER, 'id': 'p2', 'protocol': 'anthropic'}
        with self.assertRaises(ValueError):
            semantic.save_settings(True, 'p2', 'm')
        self.providers['p3'] = {**PROVIDER, 'id': 'p3', 'api_key': ''}
        with self.assertRaises(ValueError):
            semantic.save_settings(True, 'p3', 'm')
        self.assertFalse(semantic.is_enabled())
        self.enable()
        self.assertTrue(semantic.is_enabled())
        self.assertEqual(semantic.read_settings()['model'], 'embed-a')
        # Turning it off keeps the choice so it can be switched back on.
        semantic.save_settings(False, 'p1', 'embed-a')
        self.assertFalse(semantic.is_enabled())
        (Path(self.temp.name) / 'state' / semantic.SETTINGS_FILE).write_text('[1, 2]', encoding='utf-8')
        self.assertFalse(semantic.read_settings()['enabled'])

    def test_provider_without_key_disables_quietly(self):
        self.enable()
        self.providers['p1']['api_key'] = ''
        self.assertFalse(semantic.is_enabled())
        self.assertEqual(semantic.query_sections('猫'), [])

    # ------------------------------------------------------------ indexing

    def test_sync_is_incremental_and_follows_changes(self):
        self.note('a', '# 养猫\n小猫每天要喂两次')
        self.note('b', '# 养狗\n狗需要每天散步')
        self.enable()
        self.sync()
        self.assertEqual(semantic.index_stats()['notes'], 2)
        first = len(self.embedded_texts())
        self.assertGreaterEqual(first, 2)
        # Nothing changed: nothing is embedded again.
        self.sync()
        self.assertEqual(len(self.embedded_texts()), first)
        # Same text under a new version keeps the stored vector.
        self.note('a', '# 养猫\n小猫每天要喂两次', version='v2')
        self.sync()
        self.assertEqual(len(self.embedded_texts()), first)
        self.assertEqual(semantic.indexed_versions(semantic._active()[2])['a'], 'v2')
        # Changed text is embedded; removed sections leave the index.
        self.note('b', '# 犬类训练\n训练犬需要耐心', version='v2')
        self.sync()
        added = self.embedded_texts()[first:]
        self.assertTrue(added and all('犬' in text for text in added))
        tombstones = self.root / '_tombstones'  # what deleting a note leaves behind
        tombstones.mkdir(exist_ok=True)
        (tombstones / 'a.json').write_text('{}', encoding='utf-8')
        with search._LOCK:
            search._CACHE.clear()
        self.sync()
        self.assertEqual(semantic.index_stats()['notes'], 1)

    def test_changing_model_starts_a_fresh_index(self):
        self.note('a', '# 养猫\n小猫')
        self.enable('embed-a')
        self.sync()
        self.enable('embed-b')
        key = semantic._active()[2]
        self.assertEqual(semantic.index_stats(key)['sections'], 0)
        self.assertFalse(semantic.status()['ready'])
        self.sync()
        self.assertEqual(self.calls[-1][0], 'embed-b')
        self.assertTrue(semantic.status()['ready'])

    def test_provider_error_is_reported_and_not_retried_automatically(self):
        self.note('a', '# 养猫\n小猫')
        self.enable()

        def broken(settings, provider):
            def embed(texts):
                raise RuntimeError('401 invalid key')
            return embed
        with patch.object(semantic, '_make_embedder', broken):
            semantic.INDEXER.start()
            semantic.INDEXER.wait(10)
        state = semantic.INDEXER.state()
        self.assertEqual(state['status'], 'error')
        self.assertIn('401', state['message'])
        notes, _, _ = search._catalog()
        self.assertFalse(semantic.schedule_refresh(notes))

    def test_cancel_stops_between_batches(self):
        for index in range(40):
            self.note(f'n{index:02}', f'# 第{index}篇\n小猫 {index}')
        self.enable()
        semantic.INDEXER.cancel()
        with patch.object(semantic.INDEXER._cancel, 'clear'):
            semantic.INDEXER.start()
            semantic.INDEXER.wait(10)
        self.assertEqual(semantic.INDEXER.state()['status'], 'idle')
        self.assertEqual(self.calls, [])

    # ------------------------------------------------------------ querying

    def test_query_keeps_only_hits_near_the_best(self):
        self.note('a', '# 养猫\n小猫每天要喂两次')
        self.note('b', '# 养狗\n狗需要每天散步')
        self.enable()
        self.sync()
        hits = semantic.query_sections('喵')
        self.assertEqual([hit['note_id'] for hit in hits], ['a'])
        self.assertEqual(semantic.query_sections('喵', allowed=lambda note_id: note_id != 'a'), [])
        semantic.query_sections('喵')
        self.assertEqual(sum(1 for _, texts in self.calls if texts == ['喵']), 1, 'query vectors are cached')

    def test_reciprocal_rank_fusion(self):
        fused = semantic.reciprocal_rank_fusion(['x', 'y'], ['z', 'x'])
        self.assertEqual([item[0] for item in fused], ['x', 'z', 'y'])
        self.assertEqual({item[0]: item[2] for item in fused}, {'x': 'both', 'y': 'keyword', 'z': 'semantic'})

    # ------------------------------------------------------------ fusion in search_library

    def test_disabled_search_is_unchanged(self):
        self.note('a', '# 养猫\n小猫每天要喂两次')
        result = search.search_library('小猫')
        self.assertEqual([r['note_id'] for r in result['results']], ['a'])
        self.assertNotIn('retrieval', result['results'][0])
        self.assertEqual(search.search_library('喵')['total'], 0)
        self.assertEqual(self.calls, [])

    def test_semantic_hits_are_fused_into_keyword_results(self):
        self.note('a', '# 养猫\n小猫每天要喂两次')
        self.note('b', '# 养狗\n狗需要每天散步')
        self.note('c', '# 月度开支\n房租和花销记录')
        self.enable()
        self.sync()
        synonym = search.search_library('喵')
        self.assertEqual([r['note_id'] for r in synonym['results']], ['a'])
        self.assertEqual(synonym['results'][0]['retrieval'], 'semantic')
        both = search.search_library('小猫')
        self.assertEqual(both['results'][0]['note_id'], 'a')
        self.assertEqual(both['results'][0]['retrieval'], 'both')
        budget = search.search_library('预算', {'note_ids': ['a', 'b']})
        self.assertEqual(budget['total'], 0, 'filters apply to semantic hits too')
        self.assertEqual(search.search_library('预算')['results'][0]['note_id'], 'c')

    def test_semantic_failure_falls_back_to_keyword_results(self):
        self.note('a', '# 养猫\n小猫每天要喂两次')
        expected = search.search_library('小猫')
        self.enable()
        with patch.object(semantic, 'query_sections', side_effect=RuntimeError('timeout')):
            result = search.search_library('小猫')
        self.assertEqual(result, expected)
        with patch.object(semantic, 'is_enabled', side_effect=OSError('disk')):
            self.assertEqual(search.search_library('小猫'), expected)

    def test_search_starts_a_sync_when_notes_change(self):
        self.note('a', '# 养猫\n小猫')
        self.enable()
        self.sync()
        self.note('b', '# 养狗\n犬', title='狗')
        search.search_library('狗')
        semantic.INDEXER.wait(10)
        self.assertEqual(semantic.index_stats()['notes'], 2)

    # ------------------------------------------------------------ related notes + router

    def test_related_notes_dedupe_exclude_and_scope(self):
        self.note('a', '# 养猫\n小猫喂食\n\n# 猫砂\n小猫如厕')
        self.note('b', '# 猫的品种\n喵星人')
        self.note('c', '# 养狗\n狗')
        note_folders.move_notes(['b'], 'learn')
        self.assertEqual(search.semantic_related('喵'), {'enabled': False, 'results': []})
        self.enable()
        self.sync()
        result = search.semantic_related('喵')
        ids = [item['note_id'] for item in result['results']]
        self.assertEqual(sorted(ids), ['a', 'b'])
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(item['excerpt'] and item['folder_name'] for item in result['results']))
        self.assertEqual([i['note_id'] for i in search.semantic_related('喵', exclude=['a'])['results']], ['b'])
        self.assertEqual([i['note_id'] for i in search.semantic_related('喵', 'folder', 'learn')['results']], ['b'])
        with self.assertRaises(ValueError):
            search.semantic_related('喵', 'folder')
        with patch.object(semantic, 'query_sections', side_effect=RuntimeError('down')):
            self.assertIn('error', search.semantic_related('喵'))

    def test_router(self):
        self.note('a', '# 养猫\n小猫')
        app = FastAPI()
        app.include_router(semantic_router.router, prefix='/api')
        client = TestClient(app)
        status = client.get('/api/library/semantic').json()['data']
        self.assertFalse(status['enabled'])
        self.assertEqual(status['providers'][0]['id'], 'p1')
        self.assertEqual(client.post('/api/library/semantic/reindex', json={}).json()['code'], 400)
        bad = client.put('/api/library/semantic', json={'enabled': True, 'provider_id': 'nope', 'model': 'm'}).json()
        self.assertEqual(bad['code'], 400)
        saved = client.put('/api/library/semantic', json={'enabled': True, 'provider_id': 'p1', 'model': 'm'}).json()
        self.assertEqual(saved['code'], 0)
        semantic.INDEXER.wait(10)
        self.assertTrue(client.get('/api/library/semantic').json()['data']['ready'])
        related = client.get('/api/library/semantic/related', params={'query': '喵'}).json()['data']
        self.assertEqual(related['results'][0]['note_id'], 'a')
        rebuilt = client.post('/api/library/semantic/reindex', json={'rebuild': True}).json()
        self.assertEqual(rebuilt['code'], 0)
        semantic.INDEXER.wait(10)
        self.assertEqual(client.delete('/api/library/semantic/index').json()['data']['indexed_sections'], 0)
        off = client.put('/api/library/semantic', json={'enabled': False, 'provider_id': 'p1', 'model': 'm'}).json()
        self.assertFalse(off['data']['enabled'])
        self.assertEqual(client.get('/api/library/semantic/related', params={'query': '喵'}).json()['data'],
                         {'enabled': False, 'results': []})


if __name__ == '__main__':
    unittest.main()
