"""Tests for assistant SSE streaming, candidate_id anti-injection batch enqueue, and save-note APIs."""
import json
import tempfile
import types
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.domains.ingestion import collection
from app.routers import organizer as routes
from app.services import (
    model_context,
    note_folders as folders,
    note_library as library,
    note_storage as notes,
    organizer,
    organizer_sessions as sessions,
    video_search,
)


def _tool_call(call_id, name, args):
    return types.SimpleNamespace(
        id=call_id,
        function=types.SimpleNamespace(name=name, arguments=json.dumps(args, ensure_ascii=False)),
    )


def _parse_sse(raw_text: str) -> list[dict]:
    events = []
    for block in raw_text.split('\n\n'):
        for line in block.splitlines():
            if line.startswith('data: '):
                events.append(json.loads(line[6:]))
    return events


class AssistantStreamAndActionsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='assistant-actions-')
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for module, name, value in (
            (notes, 'ROOT', root / 'notes'),
            (folders, 'STATE_PATH', root / 'folders.json'),
            (library, 'STATE_PATH', root / 'library.json'),
            (organizer, 'JOURNAL_ROOT', root / 'plans'),
            (sessions, 'SESSION_ROOT', root / 'sessions'),
            (model_context, 'SETTINGS_PATH', root / 'model_context.json'),
        ):
            ctx = patch.object(module, name, value)
            ctx.start()
            self.addCleanup(ctx.stop)

        notes.save_task({
            'id': 'note-1',
            'status': 'SUCCESS',
            'audioMeta': {'title': 'Python 异步入门'},
            'markdown': [{'ver_id': 'v1', 'content': '# 事件循环\n使用 asyncio.run 启动协程。'}],
            'transcript': {'segments': []},
        })
        folders.create_folder('编程学习', 'coding')
        self.session = sessions.create({'kind': 'all', 'folder_id': None, 'task_ids': []})
        app = FastAPI()
        app.include_router(routes.router, prefix='/api')
        self.http = TestClient(app)

    def _seed_video_candidates(self, session_id: str) -> list[dict]:
        fake_search = {
            'query': 'Python asyncio',
            'candidates': [
                {
                    'platform': 'youtube',
                    'video_id': 'vidYT123456',
                    'url': 'https://www.youtube.com/watch?v=vidYT123456',
                    'title': 'Asyncio Core Concepts',
                    'author': 'PyChannel',
                    'duration_seconds': 540,
                    'published_at': '2026-11-12',
                    'thumbnail': 'https://i.ytimg.com/vi/vidYT123456/hqdefault.jpg',
                    'summary': '事件循环与任务调度核心讲解。',
                    'already_imported': False,
                    'existing_task_id': None,
                },
                {
                    'platform': 'bilibili',
                    'video_id': 'BV1xx411c7mD',
                    'url': 'https://www.bilibili.com/video/BV1xx411c7mD',
                    'title': 'B 站协程实战',
                    'author': 'UP主A',
                    'duration_seconds': 720,
                    'published_at': '2026-10-20',
                    'thumbnail': '',
                    'summary': '实战案例。',
                    'already_imported': False,
                    'existing_task_id': None,
                },
            ],
            'platform_status': {'youtube': {'status': 'ok', 'code': 'ok', 'count': 1, 'message': ''}},
            'warnings': [],
        }
        step = {'n': 0}

        def fake_complete(client, model, messages, **kwargs):
            step['n'] += 1
            if step['n'] == 1:
                return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                    content='',
                    tool_calls=[_tool_call('tc-v', 'search_videos', {'query': 'Python asyncio'})],
                ))]), {'input_tokens': 80}
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                content='已为你找到 2 条候选视频。',
            ))]), {'input_tokens': 120}

        client = types.SimpleNamespace(client=types.SimpleNamespace(protocol='openai-chat', close=lambda: None))
        with patch.object(organizer, 'get_client', return_value=client), \
                patch.object(video_search, 'search_videos', return_value=fake_search), \
                patch.object(organizer, '_complete_stream', side_effect=fake_complete):
            res = sessions.message(session_id, {
                'instruction': '帮我搜一下 Python asyncio 视频',
                'provider_id': 'fake',
                'model_name': 'fake',
                'scope': {'kind': 'all', 'folder_id': None, 'task_ids': []},
                'request_id': uuid.uuid4().hex,
                'expected_revision': sessions.get(session_id)['revision'],
            })
        return res['history'][-1]['video_candidates']

    def test_stream_endpoint_emits_sse_deltas_and_final_snapshot(self):
        def fake_complete(client, model, messages, **kwargs):
            sink = kwargs.get('event_sink')
            if sink:
                sink({'type': 'delta', 'text': '第一段'})
                sink({'type': 'delta', 'text': '，第二段'})
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                content='第一段，第二段',
            ))]), {'input_tokens': 95}

        client = types.SimpleNamespace(client=types.SimpleNamespace(protocol='openai-chat', close=lambda: None))
        with patch.object(organizer, 'get_client', return_value=client), \
                patch.object(organizer, '_complete_stream', side_effect=fake_complete):
            resp = self.http.post(
                f"/api/organizer/sessions/{self.session['session_id']}/messages/stream",
                json={
                    'instruction': '请简述一下软件功能',
                    'provider_id': 'fake',
                    'model_name': 'fake',
                    'request_id': uuid.uuid4().hex,
                    'expected_revision': self.session['revision'],
                },
            )
        self.assertEqual(resp.status_code, 200)
        self.assertIn('text/event-stream', resp.headers.get('content-type', ''))
        events = _parse_sse(resp.text)
        types_seen = [e.get('type') for e in events]
        self.assertIn('meta', types_seen)
        self.assertIn('delta', types_seen)
        self.assertEqual(events[-1]['type'], 'done')
        deltas = ''.join(e['text'] for e in events if e.get('type') == 'delta')
        self.assertEqual(deltas, '第一段，第二段')
        final_session = events[-1]['session']
        self.assertEqual(final_session['status'], 'completed')
        self.assertEqual(final_session['history'][-1]['content'], '第一段，第二段')
        reloaded = sessions.get(self.session['session_id'])
        self.assertEqual(reloaded['history'][-1]['content'], '第一段，第二段')

    def test_enqueue_candidates_rejects_unregistered_id_and_raw_url(self):
        sid = self.session['session_id']
        other_session = sessions.create({'kind': 'all', 'folder_id': None, 'task_ids': []})
        other_cands = self._seed_video_candidates(other_session['session_id'])
        other_cid = other_cands[0]['candidate_id']

        # 1. 客户端试图直接注入 url 字段 -> Pydantic extra="forbid" 直接 422 拒绝
        r_url = self.http.post(f'/api/organizer/sessions/{sid}/enqueue-candidates', json={
            'candidate_ids': ['vc_fake'],
            'url': 'https://evil.example.com/malicious',
            'provider_id': 'gen-provider',
            'model_name': 'gen-model',
        })
        self.assertEqual(r_url.status_code, 422)

        # 2. 缺少 provider_id 或 model_name -> 422 拒绝（2A：绝不静默回退助手模型）
        r_no_model = self.http.post(f'/api/organizer/sessions/{sid}/enqueue-candidates', json={
            'candidate_ids': ['vc_fake'],
        })
        self.assertEqual(r_no_model.status_code, 422)

        # 3. 不存在的 candidate_id -> 400 拒绝
        r_missing = self.http.post(f'/api/organizer/sessions/{sid}/enqueue-candidates', json={
            'candidate_ids': ['vc_not_registered'],
            'provider_id': 'gen-provider',
            'model_name': 'gen-model',
        })
        self.assertEqual(r_missing.status_code, 400)
        self.assertIn('不存在', r_missing.json()['msg'])

        # 4. 属于其他会话的 candidate_id -> 400 拒绝（跨会话隔离）
        r_cross = self.http.post(f'/api/organizer/sessions/{sid}/enqueue-candidates', json={
            'candidate_ids': [other_cid],
            'provider_id': 'gen-provider',
            'model_name': 'gen-model',
        })
        self.assertEqual(r_cross.status_code, 400)
        self.assertIn('不属于当前会话', r_cross.json()['msg'])

    def test_enqueue_candidates_forwards_server_url_to_batch_queue(self):
        sid = self.session['session_id']
        cands = self._seed_video_candidates(sid)
        chosen = cands[0]

        captured = {}

        def fake_enqueue(**kwargs):
            captured.update(kwargs)
            return {
                'batch_id': 'batch-test-01',
                'folder': {'id': 'coding', 'name': '编程学习'},
                'enqueued': [{
                    'task_id': 'task-new-01',
                    'job_id': 'job-new-01',
                    'title': kwargs['items'][0]['title'],
                    'url': kwargs['items'][0]['url'],
                    'platform': kwargs['items'][0]['platform'],
                }],
                'skipped': [],
            }

        with patch.object(collection, 'enqueue_batch_items', side_effect=fake_enqueue):
            resp = self.http.post(f'/api/organizer/sessions/{sid}/enqueue-candidates', json={
                'candidate_ids': [chosen['candidate_id']],
                'provider_id': 'gen-provider',
                'model_name': 'gen-model',
                'style': 'detailed',
                'output_language': 'zh-CN',
                'folder_id': 'coding',
            })

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['code'], 0)
        data = body['data']
        self.assertEqual(data['batch_id'], 'batch-test-01')
        self.assertEqual(len(data['enqueued']), 1)
        self.assertEqual(data['enqueued'][0]['candidate_id'], chosen['candidate_id'])
        self.assertEqual(data['enqueued'][0]['job_id'], 'job-new-01')
        self.assertEqual(data['enqueued'][0]['task_id'], 'task-new-01')
        # 确认传递给 batch queue 的是服务端权威登记 URL 与用户选定的生成模型
        self.assertEqual(captured['items'][0]['url'], 'https://www.youtube.com/watch?v=vidYT123456')
        self.assertEqual(captured['provider_id'], 'gen-provider')
        self.assertEqual(captured['model_name'], 'gen-model')
        self.assertEqual(captured['style'], 'detailed')
        self.assertEqual(captured['folder_id'], 'coding')
        # 回读会话确认候选卡持久化记录了入队 job_id / task_id
        reloaded = sessions.get(sid)
        self.assertEqual(reloaded['video_candidates'][chosen['candidate_id']]['enqueued_task_id'], 'task-new-01')

    def test_save_note_creates_valid_records_v2_note_with_sources(self):
        sid = self.session['session_id']
        step = {'n': 0}

        def fake_complete(client, model, messages, **kwargs):
            step['n'] += 1
            if step['n'] == 1:
                return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                    content='',
                    tool_calls=[_tool_call('tc-s', 'search_library', {'query': '事件循环'})],
                ))]), {'input_tokens': 80}
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                content='## 异步学习总结\n\n核心是使用 `asyncio.run` 启动事件循环。',
            ))]), {'input_tokens': 130}

        client = types.SimpleNamespace(client=types.SimpleNamespace(protocol='openai-chat', close=lambda: None))
        with patch.object(organizer, 'get_client', return_value=client), \
                patch.object(organizer, '_complete_stream', side_effect=fake_complete):
            updated = sessions.message(sid, {
                'instruction': '总结我笔记里的事件循环要点',
                'provider_id': 'fake',
                'model_name': 'fake',
                'scope': {'kind': 'all', 'folder_id': None, 'task_ids': []},
                'request_id': uuid.uuid4().hex,
                'expected_revision': self.session['revision'],
            })
        assistant_msg = updated['history'][-1]
        msg_id = assistant_msg['id']

        resp = self.http.post(f'/api/organizer/sessions/{sid}/save-note', json={
            'message_id': msg_id,
            'title': '异步学习精华汇总',
            'folder_id': 'coding',
        })
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['code'], 0)
        task_id = body['data']['task_id']
        self.assertEqual(body['data']['title'], '异步学习精华汇总')

        # 通过 note_storage.get_task 与 list_tasks 核实为合法 records-v2 合成笔记
        stored = notes.get_task(task_id)
        self.assertIsNotNone(stored)
        self.assertEqual(stored['status'], 'SUCCESS')
        self.assertEqual(stored['audioMeta']['platform'], 'assistant')
        self.assertEqual(stored['audioMeta']['title'], '异步学习精华汇总')
        md_content = stored['markdown'][0]['content']
        self.assertIn('异步学习总结', md_content)
        self.assertIn('Python 异步入门', md_content)
        self.assertTrue(any(t['id'] == task_id for t in notes.list_tasks()))
        self.assertEqual(folders.list_folders()['assignments'].get(task_id), 'coding')
        # 重复保存应幂等返回同一 task_id
        resp2 = self.http.post(f'/api/organizer/sessions/{sid}/save-note', json={'message_id': msg_id})
        self.assertEqual(resp2.json()['data']['task_id'], task_id)


if __name__ == '__main__':
    unittest.main()
