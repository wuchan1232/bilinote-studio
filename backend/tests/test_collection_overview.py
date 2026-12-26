"""Course overview notes: digests, prompt, link checks, manual and automatic generation.

Model calls and video processing are replaced by fakes; nothing goes to the network.
"""
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.domains.ingestion import collection
from app.jobs import manager as job_manager
from app.jobs.manager import JobManager
from app.services import collection_overview as overview, note_folders, note_library, note_storage

REAL_GENERATE = overview.generate_markdown
STRUCTURED = {'schema_version': 1, 'title': '变量', 'sections': [
    {'id': 'sec-1', 'title': '变量与赋值', 'core_takeaways': [{'spans': [{'text': '变量是名字'}, {'text': '不是盒子'}]}]},
    {'id': 'sec-2', 'title': '作用域', 'core_takeaways': []},
]}


def wait_for(predicate, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


class CollectionOverviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='collection-overview-test-')
        base = Path(self.temp.name)
        self.manager = JobManager(max_concurrency=1, state_file=base / 'jobs.json')
        self.previous_manager = job_manager._manager_instance
        job_manager.set_job_manager(self.manager)
        self.model_calls = []
        self.patches = [patch.object(note_storage, 'ROOT', base / 'notes'),
                        patch.object(note_folders, 'STATE_PATH', base / 'folders.json'),
                        patch.object(note_library, 'STATE_PATH', base / 'library.json'),
                        patch.object(overview, 'STATE_DIR', base / 'state'),
                        patch.object(overview, 'CHECK_DELAY_SECONDS', 0.05),
                        patch.object(overview, 'generate_markdown', self.fake_generate)]
        for item in self.patches:
            item.start()

    def tearDown(self):
        self.manager.shutdown(wait=True)
        job_manager.set_job_manager(self.previous_manager)
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def fake_generate(self, title, sources, provider_id, model_name, output_language='zh-CN', cancellation=None):
        self.model_calls.append({'title': title, 'ids': [task['id'] for task in sources], 'model': model_name})
        links = ''.join(f'### [第{i}集](#note/{task["id"]})\n' for i, task in enumerate(sources, start=1))
        return overview.finalize_markdown(f'## 课程概览\n讲 Python\n## 各集要点\n{links}', title, sources)

    def note(self, note_id, text='# 标题\n正文', title=None, structured=None, status='SUCCESS'):
        version = {'ver_id': 'v1', 'content': text}
        if structured:
            version['structured'] = structured
        note_storage.save_task({'id': note_id, 'status': status, 'audioMeta': {'title': title or note_id},
                                'markdown': [version] if status == 'SUCCESS' else []})

    # ------------------------------------------------------------ pure parts

    def test_digests_use_structure_and_respect_limits(self):
        digest = overview.episode_digest({'markdown': [{'content': '', 'structured': STRUCTURED}]}, 1000)
        self.assertEqual(digest, '- 变量与赋值\n  - 变量是名字不是盒子\n- 作用域')
        markdown = '# 第一章\n第一段很重要\n```\n代码不进提纲\n```\n![图](a.png)\n## 第二章\n' + '长' * 500
        digest = overview.episode_digest({'markdown': [{'content': markdown}]}, 1000)
        self.assertIn('- 第一章\n  - 第一段很重要', digest)
        self.assertNotIn('代码', digest)
        self.assertNotIn('a.png', digest)
        self.assertLessEqual(len(digest.split('- 第二章\n  - ')[1]), 240)
        short = overview.episode_digest({'markdown': [{'content': '\n'.join(f'# 节{i}' for i in range(200))}]}, 100)
        self.assertTrue(short.endswith('（后略）'))
        self.assertLess(len(short), 130)

    def test_collect_sources_skips_unusable_notes(self):
        self.note('a')
        self.note('b', status='PENDING')
        note_storage.save_task({'id': 'o', 'status': 'SUCCESS', 'formData': {'kind': overview.KIND},
                                'markdown': [{'ver_id': 'v1', 'content': '# 总览'}]})
        sources, skipped = overview.collect_sources(['a', 'b', 'o', 'missing', 'a'])
        self.assertEqual([task['id'] for task in sources], ['a'])
        self.assertEqual({item['task_id']: item['reason'] for item in skipped},
                         {'b': '笔记还没有生成完成', 'o': '已是课程总览', 'missing': '笔记不存在'})

    def test_prompt_carries_episode_ids_in_order(self):
        sources = [{'id': 'n1', 'audioMeta': {'title': '变量'}, 'markdown': [{'content': '', 'structured': STRUCTURED}]},
                   {'id': 'n2', 'audioMeta': {'title': '函数'}, 'markdown': [{'content': '# 定义函数\ndef 关键字'}]}]
        messages = overview.build_messages('Python 入门', sources)
        user = messages[1]['content']
        self.assertLess(user.index('第1集｜变量｜链接 #note/n1'), user.index('第2集｜函数｜链接 #note/n2'))
        for heading in ('## 课程概览', '## 各集要点', '## 知识点依赖', '## 跨集重复内容', '## 推荐复习顺序'):
            self.assertIn(heading, user)
        self.assertIn('简体中文', user)
        self.assertIn('各集笔记的主要语言', overview.build_messages('x', sources, 'source')[1]['content'])

    def test_finalize_drops_foreign_links_and_adds_index(self):
        sources = [{'id': 'n1', 'audioMeta': {'title': '变量'}}, {'id': 'n2', 'audioMeta': {'title': '函数'}}]
        raw = '```markdown\n## 各集要点\n### [第1集](#note/n1)\n见 [别的笔记](#note/zzz) 和 [官网](https://python.org)\n```'
        text = overview.finalize_markdown(raw, 'Python 入门', sources)
        self.assertTrue(text.startswith('# Python 入门 · 课程总览\n'))
        self.assertIn('[第1集](#note/n1)', text)
        self.assertIn('见 别的笔记 和 [官网](https://python.org)', text)
        self.assertNotIn('```', text)
        self.assertTrue(text.rstrip().endswith('1. [变量](#note/n1)\n2. [函数](#note/n2)'))

    def test_generate_markdown_calls_the_chosen_model(self):
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='## 课程概览\n好', tool_calls=None),
                                                            finish_reason='stop')])
        calls = []

        def fake_complete(client, model, messages, **options):
            calls.append((model, options['max_output_tokens']))
            return response, {}
        closed = []
        with patch('app.services.ai_client.get_client', return_value=SimpleNamespace(client='c')), \
                patch('app.services.ai_client.close_client', side_effect=closed.append), \
                patch('app.services.ai_runtime.complete', side_effect=fake_complete):
            text = REAL_GENERATE('课', [{'id': 'n1', 'audioMeta': {'title': 'a'}, 'markdown': [{'content': '# x'}]}],
                                              'p1', 'model-x')
        self.assertEqual(calls, [('model-x', overview.MAX_OUTPUT_TOKENS)])
        self.assertEqual(closed, ['c'])
        self.assertIn('## 各集目录', text)

    # ------------------------------------------------------------ manual generation

    def test_manual_overview_creates_then_updates_one_note(self):
        for note_id in ('a', 'b', 'c'):
            self.note(note_id, title=f'第{note_id}集')
        note_folders.move_notes(['a', 'b', 'c'], 'learn')
        with self.assertRaises(ValueError):
            overview.enqueue_overview(note_ids=['a'], collection_title='课', provider_id='p', model_name='m')
        first = overview.enqueue_overview(note_ids=['a', 'b', 'c'], collection_title='Python 入门',
                                          provider_id='p', model_name='m')
        self.assertTrue(wait_for(lambda: (note_storage.get_task(first['task_id']) or {}).get('status') == 'SUCCESS'))
        task = note_storage.get_task(first['task_id'])
        self.assertEqual(task['audioMeta']['title'], 'Python 入门 · 课程总览')
        self.assertEqual(task['formData']['source_note_ids'], ['a', 'b', 'c'])
        self.assertEqual(note_folders.list_folders()['assignments'][first['task_id']], 'learn')
        self.assertIn('[第1集](#note/a)', task['markdown'][0]['content'])
        self.assertTrue(wait_for(lambda: self.manager.get_active_job_for_task(first['task_id']) is None))
        again = overview.enqueue_overview(note_ids=['c', 'b', 'a'], collection_title='Python 入门',
                                          provider_id='p', model_name='m2')
        self.assertEqual(again['task_id'], first['task_id'])
        self.assertTrue(wait_for(lambda: len(note_storage.get_task(first['task_id'])['markdown']) == 2))
        self.assertEqual(self.model_calls[-1]['ids'], ['c', 'b', 'a'])

    def test_model_failure_marks_the_overview_failed(self):
        self.note('a')
        self.note('b')

        def broken(*args, **kwargs):
            raise RuntimeError('上游 429')
        with patch.object(overview, 'generate_markdown', broken):
            result = overview.enqueue_overview(note_ids=['a', 'b'], collection_title='课', provider_id='p', model_name='m')
            self.assertTrue(wait_for(lambda: note_storage.get_task(result['task_id'])['status'] == 'FAILED'))
        self.assertIn('429', note_storage.get_task(result['task_id'])['statusMessage'])

    # ------------------------------------------------------------ automatic follow-up of a batch

    def batch(self, outcomes, create_overview=True):
        def fake_run(*, task_id, **kwargs):
            outcome = outcomes[kwargs['title']]
            if outcome == 'ok':
                note_storage.save_task({'id': task_id, 'status': 'SUCCESS',
                                        'markdown': [{'ver_id': 'v1', 'content': f'# {kwargs["title"]}\n内容'}]})
                note_storage.write_status(task_id, 'SUCCESS', '完成')
            else:
                note_storage.write_status(task_id, 'FAILED', '下载失败')
        with patch.object(collection, '_run_single_batch_item', side_effect=fake_run):
            result = collection.enqueue_batch_items(
                items=[{'title': title, 'url': f'https://www.bilibili.com/video/BV1xx411c7m{i}'}
                       for i, title in enumerate(outcomes)],
                model_name='m', provider_id='p', create_folder=True, folder_name='Python 入门',
                create_overview=create_overview, collection_title='Python 入门')
            self.assertTrue(wait_for(lambda: all(self.manager.get_active_job_for_task(item['task_id']) is None
                                                 for item in result['enqueued'])))
        return result

    def overview_notes(self):
        return [task for task in note_storage.list_tasks() if overview.is_overview(task)]

    def test_batch_queues_overview_after_last_episode(self):
        result = self.batch({'第1集': 'ok', '第2集': 'fail', '第3集': 'ok'})
        self.assertEqual(result['overview'], {'pending': True})
        self.assertTrue(wait_for(lambda: any(t['status'] == 'SUCCESS' for t in self.overview_notes())))
        notes = self.overview_notes()
        self.assertEqual(len(notes), 1)
        ok_ids = [result['enqueued'][0]['task_id'], result['enqueued'][2]['task_id']]
        self.assertEqual(notes[0]['formData']['source_note_ids'], ok_ids)
        self.assertEqual(notes[0]['formData']['batch_id'], result['batch_id'])
        self.assertEqual(note_folders.list_folders()['assignments'][notes[0]['id']], result['folder']['id'])
        self.assertEqual(len(self.model_calls), 1)
        overview.check_batch(result['batch_id'])  # a late duplicate check does nothing
        time.sleep(0.2)
        self.assertEqual(len(self.model_calls), 1)

    def test_batch_without_option_or_enough_successes_writes_nothing(self):
        self.batch({'第1集': 'ok', '第2集': 'ok'}, create_overview=False)
        self.batch({'第3集': 'ok', '第4集': 'fail'})
        time.sleep(0.3)
        self.assertEqual(self.overview_notes(), [])
        self.assertEqual(self.model_calls, [])

    def test_cancelled_last_item_still_triggers_the_check(self):
        state = {}
        with patch.object(overview, 'enqueue_overview', side_effect=lambda **kw: state.setdefault('kw', kw) or {'task_id': 'x'}):
            self.note('a')
            self.note('b')
            overview.register_batch('batch-1', task_ids=['a', 'b'], collection_title='课', provider_id='p',
                                    model_name='m', output_language='zh-CN', folder_id=None)
            collection._cancel_item('a', 'r', 'batch-1')
            self.assertTrue(wait_for(lambda: 'kw' in state))
        self.assertEqual(state['kw']['note_ids'], ['a', 'b'])
        self.assertEqual(overview._read_state()['batch-1']['status'], 'queued')

    def restart(self, jobs):
        """Replace the manager by one that finds these jobs cut off by the previous exit."""
        self.manager.shutdown(wait=True)
        state = self.manager._state_file
        stamp = '2026-12-10T10:0{}:00+00:00'
        state.write_text(json.dumps({'schema_version': 1, 'jobs': [
            {'job_id': f'job-{note_id}', 'task_id': note_id, 'kind': 'batch_item', 'status': 'QUEUED',
             'batch_id': 'batch-1', 'payload': {'request_id': f'old-{note_id}', 'batch_id': 'batch-1'},
             'created_at': stamp.format(i), 'updated_at': stamp.format(i)}
            for i, note_id in enumerate(jobs)]}), encoding='utf-8')
        self.manager = JobManager(max_concurrency=1, state_file=state)
        job_manager.set_job_manager(self.manager)

    def interrupted_batch(self):
        self.note('a')
        for note_id in ('b', 'c'):
            note_storage.save_task({'id': note_id, 'status': 'PENDING', 'audioMeta': {'title': note_id}, 'formData': {
                'video_url': 'https://www.bilibili.com/video/BV1xx411c7mD', 'model_name': 'm', 'provider_id': 'p',
                'request_id': f'old-{note_id}', 'batch_id': 'batch-1'}})
        overview.register_batch('batch-1', task_ids=['a', 'b', 'c'], collection_title='课', provider_id='p',
                                model_name='m', output_language='zh-CN', folder_id=None)
        self.restart(['b', 'c'])

    def test_batch_continued_after_a_restart_still_gets_its_overview(self):
        self.interrupted_batch()

        def resumed(task_id, _request_id):
            self.note(task_id)
            note_storage.write_status(task_id, 'SUCCESS', '完成')
        with patch('app.routers.note.resume_note_task', side_effect=resumed):
            self.manager.resume_interrupted(['job-b'])
            time.sleep(0.4)
            self.assertEqual(self.overview_notes(), [])  # episode c still waits for the user
            self.manager.resume_interrupted()
            self.assertTrue(wait_for(lambda: any(t['status'] == 'SUCCESS' for t in self.overview_notes()), 5))
        self.assertEqual(self.overview_notes()[0]['formData']['source_note_ids'], ['a', 'b', 'c'])
        self.assertEqual(len(self.model_calls), 1)

    def test_dismissing_the_last_interrupted_episode_triggers_the_check(self):
        self.interrupted_batch()
        self.note('b')
        note_storage.write_status('b', 'SUCCESS', '完成')
        from app.routers import jobs
        with patch.object(overview, 'enqueue_overview', return_value={'task_id': 'x'}) as enqueue:
            jobs.dismiss_job('job-c')
            self.assertTrue(wait_for(lambda: enqueue.called, 3))
        self.assertEqual(enqueue.call_args.kwargs['note_ids'], ['a', 'b'])

    def test_router(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.routers import ingestion
        app = FastAPI()
        app.include_router(ingestion.router, prefix='/api')
        client = TestClient(app)
        self.note('a')
        self.note('b')
        bad = client.post('/api/collections/overview', json={'note_ids': ['a', 'zzz'], 'provider_id': 'p', 'model_name': 'm'})
        self.assertEqual(bad.json()['code'], 400)
        ok = client.post('/api/collections/overview', json={'note_ids': ['a', 'b'], 'collection_title': '课',
                                                             'provider_id': 'p', 'model_name': 'm'}).json()
        self.assertEqual(ok['code'], 0)
        self.assertEqual(ok['data']['source_count'], 2)
        self.assertTrue(wait_for(lambda: note_storage.get_task(ok['data']['task_id'])['status'] == 'SUCCESS'))


if __name__ == '__main__':
    unittest.main()
