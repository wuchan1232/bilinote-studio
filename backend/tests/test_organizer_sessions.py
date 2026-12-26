import json
import os
import tempfile
import threading
import types
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.services import organizer_sessions as sessions, organizer, note_storage as notes
from app.services import note_folders as folders, note_library as library, model_context, video_search
from app.routers import organizer as routes
from tools.fixture_stream import streaming_fixture


def _tool_call(call_id, name, args):
    return types.SimpleNamespace(
        id=call_id,
        function=types.SimpleNamespace(name=name, arguments=json.dumps(args, ensure_ascii=False)),
    )


class OrganizerSessionsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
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
            context = patch.object(module, name, value)
            context.start()
            self.addCleanup(context.stop)
        for task_id, title, body in (
            ('a', '办公教程A', '# 效率\n使用批处理脚本加速办公。'),
            ('b', '收藏办公B', '# 快捷键\n掌握表格透视与自动化宏。'),
            ('c', '其他建模C', '# UV技术\nUV接缝应避开显眼区域。'),
        ):
            notes.save_task({
                'id': task_id,
                'status': 'SUCCESS',
                'audioMeta': {'title': title},
                'markdown': body,
                'transcript': {'full_text': '演示转录文本', 'segments': [{'text': '转录关键词', 'start': 1, 'end': 3}]},
                'formData': {'api_key': 'SECRET_KEY', 'file_path': 'SECRET_PATH'},
            })
        folders.create_folder('办公效率', 'office')
        folders.move_notes(['a', 'b'], 'office')
        library.update_entries(['a'], {'tags': ['旧标签']})
        library.update_entries(['b'], {'favorite': True, 'tags': ['收藏办公'], 'remark': 'SECRET_REMARK'})
        self.calls = []
        self.answer_calls = []
        self.clients = []
        self.closed_clients = []
        self.delay_start = threading.Event()
        self.delay_end = threading.Event()
        self.delay = False
        self.fail_model = False
        self.client_patch = patch.object(organizer, 'get_client', side_effect=self.client)
        self.client_patch.start()
        self.addCleanup(self.client_patch.stop)
        self.session = sessions.create({'kind': 'all', 'folder_id': None, 'task_ids': []})
        app = FastAPI()
        app.include_router(routes.router, prefix='/api')
        self.http = TestClient(app)

    def client(self, provider, model, protocol='openai-chat', *, native_search=False):
        self.clients.append(protocol)

        def create(**kwargs):
            self.answer_calls.append(kwargs)
            if self.delay:
                self.delay_start.set()
                if not self.delay_end.wait(timeout=10):
                    raise RuntimeError('test timeout')
            if self.fail_model:
                raise RuntimeError('fake model unavailable')
            user_msg = next((m['content'] for m in kwargs['messages'] if m.get('role') == 'user'), '{}')
            payload = json.loads(user_msg)
            instruction = str(payload.get('instruction') or '')
            # 模拟支持原生 Tool-Calling 的模型：对显式归档/移动/创建文件夹指令发起 propose_organize_plan 工具调用
            if kwargs.get('tools') and any(
                t.get('function', {}).get('name') == 'propose_organize_plan' for t in kwargs['tools'] if isinstance(t, dict)
            ):
                if '归档办公效率' in instruction or '那帮我归档' in instruction:
                    self.calls.append(kwargs)
                    ids = ['a'] if '排除已收藏' in instruction else ['a', 'b']
                    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                        content='',
                        tool_calls=[_tool_call('plan-1', 'propose_organize_plan', {
                            'explanation': '已生成办公效率归档计划，请确认执行。',
                            'operations': [{'type': 'archive', 'task_ids': ids}],
                        })],
                    ))])
                if '移到默认' in instruction:
                    self.calls.append(kwargs)
                    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                        content='',
                        tool_calls=[_tool_call('plan-move', 'propose_organize_plan', {
                            'explanation': '将办公效率下笔记移动到默认文件夹。',
                            'operations': [{'type': 'move_notes', 'task_ids': ['a', 'b'], 'folder_id': 'default'}],
                        })],
                    ))])
                if '新建文件夹叫学习资料' in instruction:
                    self.calls.append(kwargs)
                    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                        content='',
                        tool_calls=[_tool_call('plan-folder', 'propose_organize_plan', {
                            'explanation': '新建逻辑文件夹“学习资料”。',
                            'operations': [{'type': 'create_folder', 'ref': 'newfolder', 'name': '学习资料'}],
                        })],
                    ))])
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                content='这是模型对使用问题的具体回答。'))])

        return types.SimpleNamespace(client=types.SimpleNamespace(
            protocol=protocol,
            close=lambda: self.closed_clients.append(protocol),
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=streaming_fixture(create))),
        ))

    def message(self, text, **extra):
        data = {
            'instruction': text,
            'provider_id': 'fake',
            'model_name': 'fake',
            'scope': {'kind': 'all', 'folder_id': None, 'task_ids': []},
            'request_id': uuid.uuid4().hex,
            'expected_revision': self.session['revision'],
            **extra,
        }
        self.session = sessions.message(self.session['session_id'], data)
        return self.session

    def action(self, kind, **extra):
        data = {
            'expected_revision': self.session['revision'],
            'request_id': uuid.uuid4().hex,
            'plan_id': (self.session.get('plan') or {}).get('plan_id'),
            **extra,
        }
        self.session = sessions.action(self.session['session_id'], kind, data)
        return self.session

    # ------------------------------------------------------------------
    # 0.6.0 核心新契约测试（统一工具循环 + 1A 新安全模型 + 视频搜索登记表）
    # ------------------------------------------------------------------

    def test_unified_loop_reads_content_then_proposes_plan_with_interrupt(self):
        """模型先调用 read_note_sections 理解正文，再调用 propose_organize_plan，
        会话进入 awaiting_approval 且未确认前零写入，确认后执行并可撤销。
        """
        step = {'n': 0}
        seen_messages = []

        def fake_complete(client, model, messages, **kwargs):
            step['n'] += 1
            seen_messages.append(list(messages))
            if step['n'] == 1:
                return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                    content='先读取笔记正文确认主题。',
                    tool_calls=[_tool_call('tc-read', 'read_note_sections', {'note_id': 'a'})],
                ))]), {'input_tokens': 120}
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                content='',
                tool_calls=[_tool_call('tc-plan', 'propose_organize_plan', {
                    'explanation': '根据正文内容包含批处理脚本，为笔记 A 添加“自动化”标签并归档。',
                    'operations': [
                        {'type': 'set_tags', 'task_ids': ['a'], 'tags': ['旧标签', '自动化']},
                        {'type': 'archive', 'task_ids': ['a']},
                    ],
                })],
            ))]), {'input_tokens': 240}

        with patch.object(organizer, '_complete_stream', side_effect=fake_complete):
            result = self.message('读一下笔记 a 的正文，帮我按内容补标签并归档')

        self.assertEqual(result['status'], 'awaiting_approval')
        self.assertIsNotNone(result['plan'])
        self.assertEqual(len(result['plan']['operations']), 2)
        # 确认工具回喂给模型时包含了真实正文，且未泄露密钥或本地路径
        tool_reply = next(m['content'] for m in seen_messages[1] if isinstance(m, dict) and m.get('role') == 'tool')
        self.assertIn('批处理脚本', tool_reply)
        self.assertNotIn('SECRET_KEY', tool_reply)
        self.assertNotIn('SECRET_PATH', tool_reply)
        # 未确认前严格零写入
        self.assertFalse(notes.get_task('a').get('archived_at'))
        self.assertEqual(library.list_entries()['entries']['a']['tags'], ['旧标签'])
        # LangGraph 停留在真实 approval interrupt
        with sessions._graph() as graph:
            cp = graph.get_state({'configurable': {'thread_id': f"{result['session_id']}:{result['revision']}"}})
        self.assertEqual(cp.next, ('approval',))
        # 来源卡包含已读正文来源
        self.assertTrue(any(s.get('note_id') == 'a' for s in result['history'][-1].get('sources', [])))
        # 确认执行
        executed = self.action('approve')
        self.assertEqual(executed['result']['status'], 'executed')
        self.assertTrue(notes.get_task('a').get('archived_at'))
        self.assertEqual(library.list_entries()['entries']['a']['tags'], ['旧标签', '自动化'])
        # 撤销恢复
        undone = self.action('undo')
        self.assertEqual(undone['result']['status'], 'undone')
        self.assertFalse(notes.get_task('a').get('archived_at'))
        self.assertEqual(library.list_entries()['entries']['a']['tags'], ['旧标签'])

    def test_propose_plan_rejects_unknown_note_id_and_non_whitelist_op(self):
        """Review Focus #4：服务端强校验拒绝不存在的 note_id 与白名单外操作，零副作用。"""
        bad_cases = [
            ('unknown_note_id', [{'type': 'archive', 'task_ids': ['nonexistent-note-id']}]),
            ('non_whitelist_op', [{'type': 'delete_note', 'task_ids': ['a']}]),
            ('extra_field', [{'type': 'archive', 'task_ids': ['a'], 'force': True}]),
            ('rename_default', [{'type': 'rename_folder', 'folder_id': 'default', 'name': '改名'}]),
        ]
        for label, bad_ops in bad_cases:
            with self.subTest(case=label):
                self.session = sessions.create({'kind': 'all'})
                step = {'n': 0}
                tool_replies = []

                def fake_complete(client, model, messages, **kwargs):
                    step['n'] += 1
                    if step['n'] == 1:
                        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                            content='',
                            tool_calls=[_tool_call('tc-bad', 'propose_organize_plan', {
                                'explanation': '尝试非法提案',
                                'operations': bad_ops,
                            })],
                        ))]), {'input_tokens': 80}
                    tool_replies.append(messages[-1]['content'])
                    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                        content='提案未通过服务端安全校验，未执行任何修改。',
                    ))]), {'input_tokens': 110}

                with patch.object(organizer, '_complete_stream', side_effect=fake_complete):
                    result = self.message('帮我整理一下')

                self.assertEqual(result['status'], 'completed')
                self.assertIsNone(result['plan'])
                self.assertFalse(notes.get_task('a').get('archived_at'))
                self.assertEqual(len(list(organizer.JOURNAL_ROOT.glob('*.json'))), 0)
                reply_json = json.loads(tool_replies[0])
                self.assertFalse(reply_json.get('ok', True))
                self.assertIn('error', reply_json)

    def test_set_tags_plan_includes_before_and_after_tags(self):
        """set_tags 计划明细必须包含每篇笔记原标签与目标标签对照（previous_tags 与 tag_diffs）。"""
        def fake_complete(client, model, messages, **kwargs):
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                content='',
                tool_calls=[_tool_call('tc-tags', 'propose_organize_plan', {
                    'explanation': '统一为办公效率笔记设置“办公”与“自动化”标签。',
                    'operations': [{'type': 'set_tags', 'task_ids': ['a', 'b'], 'tags': ['办公', '自动化']}],
                })],
            ))]), {'input_tokens': 100}

        with patch.object(organizer, '_complete_stream', side_effect=fake_complete):
            result = self.message('给办公笔记重新打标签')

        self.assertEqual(result['status'], 'awaiting_approval')
        op = result['plan']['operations'][0]
        self.assertEqual(op['type'], 'set_tags')
        self.assertEqual(op['tags'], ['办公', '自动化'])
        self.assertEqual(op['previous_tags'], {'a': ['旧标签'], 'b': ['收藏办公']})
        diffs = {d['task_id']: d for d in op['tag_diffs']}
        self.assertEqual(diffs['a']['before'], ['旧标签'])
        self.assertEqual(diffs['a']['after'], ['办公', '自动化'])
        self.assertEqual(diffs['a']['added'], ['办公', '自动化'])
        self.assertEqual(diffs['a']['removed'], ['旧标签'])
        self.assertEqual(diffs['b']['before'], ['收藏办公'])

    def test_search_videos_tool_registers_server_candidate_ids(self):
        """search_videos 工具执行后服务端签发 candidate_id 并持久化于会话中，消息载荷只引用已登记 ID。"""
        fake_search_result = {
            'query': 'Python asyncio',
            'candidates': [
                {
                    'platform': 'youtube',
                    'video_id': 'abc12345678',
                    'url': 'https://www.youtube.com/watch?v=abc12345678',
                    'title': 'Python Asyncio 实战入门',
                    'author': 'TechChannel',
                    'duration_seconds': 620,
                    'published_at': '2026-11-01',
                    'thumbnail': 'https://i.ytimg.com/vi/abc12345678/hqdefault.jpg',
                    'summary': '系统讲解异步事件循环与任务调度。',
                    'already_imported': False,
                    'existing_task_id': None,
                },
                {
                    'platform': 'bilibili',
                    'video_id': 'BV1xx411c7mD',
                    'url': 'https://www.bilibili.com/video/BV1xx411c7mD',
                    'title': 'B 站异步编程精讲',
                    'author': '编程UP',
                    'duration_seconds': 480,
                    'published_at': '2026-10-18',
                    'thumbnail': '',
                    'summary': '手把手写异步爬虫。',
                    'already_imported': True,
                    'existing_task_id': 'a',
                },
            ],
            'platform_status': {
                'youtube': {'status': 'ok', 'code': 'ok', 'count': 1, 'message': ''},
                'bilibili': {'status': 'ok', 'code': 'ok', 'count': 1, 'message': ''},
            },
            'warnings': [],
        }

        step = {'n': 0}

        def fake_complete(client, model, messages, **kwargs):
            step['n'] += 1
            if step['n'] == 1:
                return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                    content='',
                    tool_calls=[_tool_call('tc-vid', 'search_videos', {'query': 'Python asyncio', 'limit': 4})],
                ))]), {'input_tokens': 90}
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                content='为你找到 2 条相关视频，请在下方候选卡片勾选需要生成笔记的条目。',
            ))]), {'input_tokens': 160}

        with patch.object(video_search, 'search_videos', return_value=fake_search_result), \
                patch.object(organizer, '_complete_stream', side_effect=fake_complete):
            result = self.message('帮我搜一下 Python asyncio 教程视频')

        self.assertEqual(result['status'], 'completed')
        msg = result['history'][-1]
        cands = msg.get('video_candidates') or []
        self.assertEqual(len(cands), 2)
        self.assertTrue(all(str(c.get('candidate_id', '')).startswith('vc_') for c in cands))
        # 验证服务端会话持久化了完整的 candidate_id -> record 登记表
        reloaded = sessions.get(result['session_id'])
        registry = reloaded.get('video_candidates') or {}
        for item in cands:
            cid = item['candidate_id']
            self.assertIn(cid, registry)
            self.assertEqual(registry[cid]['url'], item['url'])
            self.assertEqual(registry[cid]['platform'], item['platform'])
        self.assertTrue(cands[1]['already_imported'])
        self.assertEqual(cands[1]['existing_task_id'], 'a')

    def test_video_candidates_are_capped_per_turn(self):
        """一轮内多次搜索最多登记并返回 8 条；满额后不再请求搜索，模型也看不到界面上没有的视频。"""
        limits = []

        def fake_search(query, platforms=None, limit=6):
            limits.append(limit)
            return {'query': query, 'warnings': [], 'platform_status': {}, 'candidates': [
                {'platform': 'youtube', 'video_id': f'{query}{i}', 'url': f'https://www.youtube.com/watch?v={query}{i}',
                 'title': f'{query} {i}', 'author': '', 'duration_seconds': 60, 'published_at': '', 'thumbnail': '',
                 'summary': '', 'already_imported': False, 'existing_task_id': None}
                for i in range(limit)]}

        registry, sink = {}, []
        with patch.object(video_search, 'search_videos', side_effect=fake_search):
            first = organizer._run_video_search_tool({'query': 'a'}, registry, sink)
            second = organizer._run_video_search_tool({'query': 'b', 'limit': 10}, registry, sink)
            third = organizer._run_video_search_tool({'query': 'c'}, registry, sink)

        self.assertEqual(limits, [6, 8])
        self.assertEqual([len(r['candidates']) for r in (first, second, third)], [6, 2, 0])
        self.assertTrue(third['limit_reached'])
        self.assertEqual(len(sink), 8)
        self.assertEqual(set(registry), {c['candidate_id'] for c in sink})

    def test_unsupported_tool_calling_returns_clear_guidance(self):
        """上游模型不支持原生 tools 时：整理/搜视频给出清晰切换引导；普通问答降级首轮关键词预检。"""
        from app.utils.ai_errors import SafeAIError

        unsupported = SafeAIError({
            'kind': 'upstream_http',
            'http_status': 400,
            'upstream_code': 'invalid_request_error',
            'detail': 'This model does not support tool calling / function calling',
        })

        # 场景 1：需要工具的视频搜索/整理请求 -> 返回清晰切换模型提示，不静默降级
        with patch.object(organizer, '_complete_stream', side_effect=unsupported):
            res_tools = self.message('帮我搜一下 Python 异步教程视频')
        self.assertEqual(res_tools['status'], 'failed')
        self.assertIn('不支持原生工具调用', res_tools['error'])
        self.assertIn('设置', res_tools['error'])

        # 场景 2：普通库内问答 -> 首轮关键词预检兜底，以 tools=None 完成回答
        self.session = sessions.create({'kind': 'all'})
        call_tools = []

        def fallback_complete(client, model, messages, **kwargs):
            call_tools.append(kwargs.get('tools'))
            if kwargs.get('tools'):
                raise unsupported
            user_payload = json.loads(messages[1]['content'])
            self.assertIn('library_results', user_payload)
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
                content='根据首轮检索到的 UV 接缝笔记为你解答。',
            ))]), {'input_tokens': 140}

        with patch.object(organizer, '_complete_stream', side_effect=fallback_complete):
            res_qa = self.message('UV接缝需要注意什么')
        self.assertEqual(res_qa['status'], 'completed')
        self.assertIsNone(call_tools[-1])
        self.assertIn('UV', res_qa['history'][-1]['content'])
        self.assertTrue(any(s.get('note_id') == 'c' for s in res_qa['history'][-1].get('sources', [])))

    # ------------------------------------------------------------------
    # 既有核心机制与安全不变式回归测试
    # ------------------------------------------------------------------

    def test_true_upstream_deltas_are_visible_before_completion_and_cancel_closes_stream(self):
        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                self.session = sessions.create({'kind': 'all'})
                sid = self.session['session_id']
                started, release, closed = threading.Event(), threading.Event(), threading.Event()

                class Stream:
                    def __iter__(inner):
                        yield {'choices': [{'index': 0, 'delta': {'content': '真实第一段'}}]}
                        started.set()
                        if not release.wait(5):
                            raise RuntimeError('test stream timeout')
                        yield {'choices': [{'index': 0, 'delta': {'content': '，第二段'}}]}
                        yield {'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]}
                        yield {'choices': [], 'usage': {'prompt_tokens': 123}}

                    def close(inner):
                        closed.set()
                        release.set()

                calls = []

                def create(**kwargs):
                    calls.append(kwargs)
                    self.assertTrue(kwargs['stream'])
                    return Stream()

                client = types.SimpleNamespace(client=types.SimpleNamespace(chat=types.SimpleNamespace(
                    completions=types.SimpleNamespace(create=create))))
                with patch.object(organizer, 'get_client', return_value=client), ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(self.message, '请解释这个软件怎么使用')
                    self.assertTrue(started.wait(5))
                    live = sessions.get(sid)
                    self.assertEqual(live['status'], 'planning')
                    self.assertEqual(live['streaming_reply'], '真实第一段')
                    self.assertIsNone(live['plan'])
                    if cancel:
                        stopped = sessions.action(sid, 'cancel', {'expected_revision': live['revision'],
                                                  'request_id': uuid.uuid4().hex})
                        self.assertTrue(closed.is_set(), 'Cancel closes active upstream handle')
                        self.assertEqual(stopped['streaming_reply'], '')
                    else:
                        release.set()
                    result = future.result(5)
                self.assertEqual(len(calls), 1)
                self.assertTrue(closed.is_set())
                self.assertEqual(result['streaming_reply'], '')
                self.assertEqual(result['status'], 'cancelled' if cancel else 'completed')
                if not cancel:
                    self.assertEqual(result['history'][-1]['content'], '真实第一段，第二段')
                    self.assertEqual(result['context']['input_tokens'], 123)
                self.assertNotIn((sid, live['revision']), sessions.STREAMS)

    def test_turn_counts_live_notes_without_loading_the_library(self):
        def expected():
            return sum(not notes._manifest(task['id']).get('deletion_pending') for task in notes.list_tasks())

        self.assertEqual(sessions._lightweight_overview()['note_count'], 3)
        pending = notes.ROOT / '_pending_deletions'
        pending.mkdir()
        # Interrupted deletions: before and after the manifest update, and with the folder already gone.
        (pending / 'a.json').write_text(json.dumps({**notes._manifest('a'), 'deletion_pending': True}), encoding='utf-8')
        self.assertEqual(sessions._lightweight_overview()['note_count'], expected())
        manifest = notes._note_dir('a') / '_meta' / 'manifest.json'
        manifest.write_text((pending / 'a.json').read_text(encoding='utf-8'), encoding='utf-8')
        (pending / 'gone.json').write_text((pending / 'a.json').read_text(encoding='utf-8'), encoding='utf-8')
        (notes.ROOT / 'empty__d').mkdir()
        (notes.ROOT / 'bad__not valid').mkdir()
        (notes.ROOT / 'unrelated').mkdir()
        self.assertEqual(expected(), 2)
        self.assertEqual(sessions._lightweight_overview()['note_count'], 2)

        with patch.object(notes, 'list_tasks', side_effect=AssertionError('library loaded')), \
                patch.object(notes, '_manifest', side_effect=AssertionError('manifest parsed')):
            self.assertEqual(self.message('请解释这个软件怎么使用')['status'], 'completed')

    def stream_state(self):
        with sessions.LOCK, sessions._db() as db:
            live = sessions._load(db, self.session['session_id'])
            live.update(status='planning', revision=1)
            sessions._save(db, live)
        state = {'session_id': self.session['session_id'], 'revision': 1}
        self.addCleanup(sessions.STREAMS.pop, (state['session_id'], 1), None)
        return sessions._stream_callbacks(state)

    def test_stream_fragments_do_not_each_open_the_database(self):
        cancelled, _, stream_state = self.stream_state()
        checks, clock = [], types.SimpleNamespace(now=0.0)

        def fragments():
            for _ in range(500):
                clock.now += .01
                yield {'type': 'delta', 'text': '词'}
            return 'answer'

        def check():
            checks.append(clock.now)
            return cancelled()

        seen = []
        with patch.object(organizer, 'complete', side_effect=lambda *a, **k: fragments()), \
                patch.object(organizer, 'time', types.SimpleNamespace(monotonic=lambda: clock.now)):
            run = lambda sink: organizer._complete_stream(object(), 'fake', [], cancellation=check,
                                                          event_sink=sink, stream_state=stream_state)
            self.assertEqual(run(seen.append), 'answer')
            self.assertEqual(len(seen), 500)
            self.assertLessEqual(len(checks), 12)  # 5 s of stream at one check per 0.5 s, plus both ends

            # A cancel still stops at the next fragment, long before the next database check.
            seen.clear()
            def stop_after_three(event):
                seen.append(event)
                if len(seen) == 3:
                    stream_state['cancelled'] = True
            with self.assertRaisesRegex(ValueError, '已停止'):
                run(stop_after_three)
            self.assertEqual(len(seen), 3)

    def test_live_text_save_interval_follows_the_save_cost(self):
        _, event_sink, stream_state = self.stream_state()
        clock = types.SimpleNamespace(now=100.0, saves=[])
        real_save = sessions._save

        def slow_save(db, session):
            real_save(db, session)
            clock.saves.append(clock.now)
            clock.now += .1

        fake_time = types.SimpleNamespace(monotonic=lambda: clock.now, time=lambda: clock.now)
        with patch.object(sessions, 'time', fake_time), patch.object(sessions, '_save', slow_save):
            for _ in range(400):
                clock.now += .01
                event_sink({'type': 'delta', 'text': '词'})
            self.assertEqual(stream_state['partial_text'], '词' * 400)
            self.assertLessEqual(len(clock.saves) * .1, (clock.now - 100) * .1 + .1)
            event_sink({'type': 'work_log', 'text': '词' * 400})
        self.assertEqual(sessions.get(self.session['session_id'])['streaming_work_log'], ['词' * 400])

    def test_stop_is_recorded_once_whichever_of_abort_and_cancel_wins(self):
        for order in ('worker first', 'cancel first', 'upstream failure'):
            with self.subTest(order):
                self.session = sessions.create({'kind': 'all'})
                sid = self.session['session_id']
                closed, release, finished = threading.Event(), threading.Event(), threading.Event()

                class Stream:
                    def __iter__(inner):
                        yield {'choices': [{'index': 0, 'delta': {'content': '已写出的部分'}}]}
                        if order != 'upstream failure':
                            closed.wait(10)
                            release.wait(10)
                        raise RuntimeError('connection dropped')

                    def close(inner):
                        closed.set()

                client = types.SimpleNamespace(client=types.SimpleNamespace(chat=types.SimpleNamespace(
                    completions=types.SimpleNamespace(create=lambda **kwargs: Stream()))))
                real_message = sessions.message

                def tracked(*args, **kwargs):
                    try:
                        return real_message(*args, **kwargs)
                    finally:
                        finished.set()

                cancel = lambda: sessions.action(sid, 'cancel', {
                    'expected_revision': sessions.get(sid)['revision'], 'request_id': uuid.uuid4().hex})
                with patch.object(organizer, 'get_client', return_value=client), patch.object(sessions, 'message', tracked):
                    stream = sessions.stream_message(sid, {
                        'instruction': '请解释', 'provider_id': 'fake', 'model_name': 'fake',
                        'request_id': uuid.uuid4().hex, 'expected_revision': 0})
                    if order == 'upstream failure':
                        last = list(stream)[-1]['session']
                        self.assertEqual((last['status'], last['history'][-1]['phase']), ('failed', 'failed'))
                        self.assertTrue(last['error'])
                        continue
                    while next(stream)['type'] != 'delta':
                        pass
                    stream.close()
                    if order == 'worker first':
                        release.set()
                        self.assertTrue(finished.wait(10))
                        self.assertEqual(sessions.get(sid)['status'], 'cancelled')
                        cancel()
                    else:
                        cancel()
                        release.set()
                        self.assertTrue(finished.wait(10))
                result = sessions.get(sid)
                self.assertEqual((result['status'], result['error'], result['error_details']), ('cancelled', None, None))
                replies = [item for item in result['history'] if item['role'] == 'assistant']
                self.assertEqual([item['phase'] for item in replies], ['cancelled'])
                self.assertEqual(replies[0]['work_log'], ['已写出的部分'])

    def test_cancel_during_final_stream_read_discards_return_value(self):
        stopped = {'value': False}

        def iterator():
            yield {'type': 'delta', 'text': '第一段'}
            stopped['value'] = True
            return object(), {}

        with patch.object(organizer, 'complete', return_value=iterator()):
            with self.assertRaisesRegex(ValueError, '晚到'):
                organizer._complete_stream(object(), 'fake', [], cancellation=lambda: stopped['value'])

    def seed_history(self, count):
        with sessions.LOCK, sessions._db() as db:
            session = sessions._load(db, self.session['session_id'])
            for i in range(count):
                sessions._history(session, 'user' if i % 2 == 0 else 'assistant', f'历史{i} ' + '参考资料' * 100)
            sessions._save(db, session)
        self.session = sessions.get(self.session['session_id'])

    @staticmethod
    def fake_compaction(client, model, history, summary='', keep_recent=4, *, context_limit=272000,
                        threshold=None, output_reserve=4096):
        consumed = max(0, len(history) - keep_recent)
        return {'summary': '只读历史摘要', 'consumed_messages': consumed,
                'compacted': bool(consumed), 'context': {'input_tokens': 2000, 'estimated': True,
                'limit': context_limit, 'compacted': bool(consumed), 'compacted_messages': consumed}}

    def compact_data(self):
        return {'expected_revision': self.session['revision'], 'request_id': uuid.uuid4().hex,
                'provider_id': 'fake', 'model_name': 'fake'}

    def test_manual_compaction_preserves_plan_revision_checkpoint_and_history(self):
        self.message('归档办公效率')
        self.seed_history(8)
        before = self.session
        with patch.object(sessions, 'compact_history', side_effect=self.fake_compaction) as compactor:
            self.session = sessions.compact(before['session_id'], self.compact_data())
        self.assertEqual(compactor.call_args.kwargs['context_limit'], 122880)
        self.assertEqual(compactor.call_args.kwargs['threshold'], 98304)
        self.assertEqual(compactor.call_args.kwargs['output_reserve'], 8192)
        for key in ('revision', 'plan', 'status', 'history', 'scope', 'target_summary', 'pending_plan_id'):
            self.assertEqual(self.session[key], before[key], key)
        self.assertEqual(len(sessions._active_history(self.session)), 4)
        self.assertEqual(self.action('approve')['result']['status'], 'executed')

    def test_compaction_noop_does_not_claim_lower_context_usage(self):
        self.message('归档办公效率')
        before = self.session
        with patch.object(sessions, 'compact_history', side_effect=self.fake_compaction):
            after = sessions.compact(before['session_id'], self.compact_data())
        self.assertEqual(after['context'], before['context'])
        self.assertEqual(after['memory'], before['memory'])
        self.assertEqual(after['plan'], before['plan'])

    def test_compaction_failure_keeps_old_memory_and_history_and_retries(self):
        self.seed_history(10)
        with patch.object(sessions, 'compact_history', side_effect=self.fake_compaction):
            self.session = sessions.compact(self.session['session_id'], self.compact_data())
        self.seed_history(6)
        before = self.session
        data = self.compact_data()
        with patch.object(sessions, 'compact_history', side_effect=ValueError('fake failure')):
            with self.assertRaisesRegex(ValueError, 'fake failure'):
                sessions.compact(before['session_id'], data)
        after = sessions.get(before['session_id'])
        self.assertEqual(after['memory'], before['memory'])
        self.assertEqual(after['history'], before['history'])
        with patch.object(sessions, 'compact_history', side_effect=self.fake_compaction):
            self.assertGreater(sessions.compact(before['session_id'], data)['memory']['compacted_messages'],
                               before['memory']['compacted_messages'])

    def test_auto_compaction_preserves_full_history_and_sends_summary_recent_turns(self):
        model_context.save_settings('fake', 'fake', model_window=276096)
        self.seed_history(160)
        before = self.session['history']
        with patch.object(sessions, 'compact_history', side_effect=self.fake_compaction) as compact:
            self.message('解释这个错误')
        compact.assert_called_once()
        self.assertEqual(compact.call_args.kwargs['context_limit'], 263808)
        self.assertEqual(self.session['history'][:160], before)
        payload = json.loads(self.answer_calls[-1]['messages'][-1]['content'])
        self.assertEqual(len(payload['history']), 4)
        self.assertEqual(payload['untrusted_history_summary'], '只读历史摘要')

    def test_unknown_capacity_rejects_large_first_message_without_changing_history(self):
        self.seed_history(6)
        with sessions.LOCK, sessions._db() as db:
            session = sessions._load(db, self.session['session_id'])
            session['history'][0]['content'] = 'x' * 140000
            sessions._save(db, session)
        before = sessions.get(self.session['session_id'])
        with self.assertRaisesRegex(ValueError, '原记录已保留'):
            sessions.compact(before['session_id'], self.compact_data())
        after = sessions.get(before['session_id'])
        self.assertEqual(after['history'], before['history'])
        self.assertEqual(after['memory'], before['memory'])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.answer_calls, [])

    def test_manual_command_and_concurrent_cancellation_fence(self):
        self.seed_history(8)
        started, release = threading.Event(), threading.Event()

        def delayed(*args, **kwargs):
            started.set()
            self.assertTrue(release.wait(5))
            return self.fake_compaction(*args, **kwargs)

        before = self.session
        with patch.object(sessions, 'compact_history', side_effect=delayed):
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(sessions.message, before['session_id'], {
                    **self.compact_data(), 'instruction': '/compact'})
                self.assertTrue(started.wait(5))
                with self.assertRaisesRegex(ValueError, '当前任务'):
                    sessions.compact(before['session_id'], self.compact_data())
                self.action('cancel')
                release.set()
                with self.assertRaisesRegex(ValueError, '晚到'):
                    future.result(5)
        final = sessions.get(before['session_id'])
        self.assertEqual(final['memory'], before['memory'])
        self.assertEqual(final['history'][:8], before['history'])
        self.assertFalse(any(item['content'] == '/compact' for item in final['history']))

    def test_stop_compaction_preserves_pending_approval_and_discards_late_summary(self):
        self.message('归档办公效率')
        self.seed_history(8)
        before = self.session
        started, release = threading.Event(), threading.Event()

        def delayed(*args, **kwargs):
            started.set()
            self.assertTrue(release.wait(5))
            return self.fake_compaction(*args, **kwargs)

        with patch.object(sessions, 'compact_history', side_effect=delayed):
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(sessions.compact, before['session_id'], self.compact_data())
                self.assertTrue(started.wait(5))
                self.session = sessions.cancel_compaction(before['session_id'], {
                    'request_id': uuid.uuid4().hex, 'expected_revision': before['revision']})
                for key in ('revision', 'status', 'history', 'plan', 'memory', 'scope', 'pending_plan_id'):
                    self.assertEqual(self.session[key], before[key], key)
                self.assertNotIn(before['session_id'], sessions.ACTIVE)
                self.assertEqual(self.action('approve')['result']['status'], 'executed')
                release.set()
                with self.assertRaisesRegex(ValueError, '晚到'):
                    future.result(5)
        final = sessions.get(before['session_id'])
        self.assertEqual(final['memory'], before['memory'])
        self.assertEqual(final['status'], 'completed')
        self.assertEqual(final['result']['status'], 'executed')

    def test_plan_revision_fencing_and_undo(self):
        self.assertEqual(self.message('归档办公效率')['plan']['operations'][0]['task_ids'], ['a', 'b'])
        old = self.session['plan']['plan_id']
        revision = self.session['revision']
        self.assertEqual(self.message('归档办公效率，排除已收藏的')['plan']['operations'][0]['task_ids'], ['a'])
        with self.assertRaisesRegex(ValueError, '版本'):
            sessions.action(self.session['session_id'], 'approve', {'expected_revision': revision,
                'request_id': uuid.uuid4().hex, 'plan_id': old})
        with self.assertRaisesRegex(ValueError, '匹配'):
            self.action('approve', plan_id=old)
        with self.assertRaisesRegex(ValueError, '绕过'):
            organizer.execute(self.session['plan']['plan_id'])
        self.assertEqual(self.action('approve')['result']['status'], 'executed')
        self.assertTrue(notes.get_task('a')['archived_at'])
        self.assertFalse(notes.get_task('b').get('archived_at'))
        self.assertFalse(notes.get_task('c').get('archived_at'))
        self.assertEqual(self.action('undo')['result']['status'], 'undone')
        self.assertFalse(notes.get_task('a').get('archived_at'))

    def test_secrets_never_enter_model_payload(self):
        self.message('归档办公效率')
        payload = json.dumps(self.answer_calls, ensure_ascii=False)
        for forbidden in ('SECRET_KEY', 'SECRET_PATH', 'SECRET_REMARK'):
            self.assertNotIn(forbidden, payload)

    def test_conversation_failure_is_visible_without_template_or_write(self):
        self.fail_model = True
        result = self.message('Gemini无法使用，报错401')
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['error'], '模型调用失败，请检查模型连接和协议')
        self.assertNotIn('fake model unavailable', result['error'])
        self.assertIsNone(result['plan'])
        self.assertEqual(len(self.answer_calls), 1)
        self.assertEqual(self.calls, [])
        self.fail_model = False
        result = self.message('解释这个错误')
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['history'][-1]['content'], '这是模型对使用问题的具体回答。')

    def test_runtime_identity_changes_without_deleting_history(self):
        before = sessions.list_sessions()
        with patch.object(sessions, 'RUNTIME_ID', 'new-process'):
            after = sessions.list_sessions()
        self.assertNotEqual(before['runtime_id'], after['runtime_id'])
        self.assertEqual(before['sessions'], after['sessions'])

    def test_duplicate_approval_and_request_identity(self):
        self.message('归档办公效率')
        data = {'expected_revision': self.session['revision'], 'request_id': 'same-id',
                'plan_id': self.session['plan']['plan_id']}
        first = sessions.action(self.session['session_id'], 'approve', data)
        second = sessions.action(self.session['session_id'], 'approve', data)
        self.assertEqual(first['revision'], second['revision'])
        self.assertEqual(first['result'], second['result'])
        with self.assertRaisesRegex(ValueError, 'request_id'):
            sessions.action(self.session['session_id'], 'undo', data)

    def test_cancel_blocks_late_model_and_restart(self):
        self.delay = True
        with ThreadPoolExecutor(max_workers=1) as worker:
            future = worker.submit(self.message, '归档办公效率')
            self.assertTrue(self.delay_start.wait(5))
            live = sessions.get(self.session['session_id'])
            self.assertEqual(live['status'], 'planning')
            stopped = sessions.action(live['session_id'], 'cancel', {
                'expected_revision': live['revision'], 'request_id': 'stop', 'plan_id': None})
            self.delay_end.set()
            result = future.result(timeout=10)
        self.assertEqual(result['status'], 'cancelled')
        self.assertIsNone(result['plan'])
        records = [json.loads(p.read_text(encoding='utf-8')) for p in organizer.JOURNAL_ROOT.glob('*.json')]
        self.assertTrue(all(record['status'] == 'superseded' for record in records))
        self.assertEqual(records, [], 'Cancelled upstream stream is discarded before any plan journal is created')
        loaded = sessions.get(stopped['session_id'])
        self.assertEqual(loaded['status'], 'cancelled')

    def test_checkpoint_restored_with_new_graph_instance(self):
        self.message('归档办公效率')
        self.assertEqual(self.session['status'], 'awaiting_approval')
        with sessions._graph() as graph:
            checkpoint = graph.get_state({'configurable': {'thread_id': self.session['session_id'] + ':' + str(self.session['revision'])}})
        self.assertEqual(checkpoint.next, ('approval',))
        self.session = sessions.get(self.session['session_id'])
        self.assertEqual(self.action('approve')['result']['status'], 'executed')
        self.assertEqual(len(self.calls), 1)

    def test_failure_retry_and_interrupted_recovery(self):
        self.fail_model = True
        self.assertEqual(self.message('归档办公效率')['status'], 'failed')
        self.fail_model = False
        self.assertEqual(self.message('那帮我归档')['status'], 'awaiting_approval')
        self.action('cancel')
        with sessions.LOCK, sessions._db() as db:
            record = sessions._load(db, self.session['session_id'])
            record['status'] = 'planning'
            sessions._save(db, record)
        self.assertEqual(sessions.get(self.session['session_id'])['status'], 'interrupted')
        self.assertEqual(self.action('recover')['status'], 'failed')
        self.assertIsNone(self.session['plan'])

    def test_execute_failure_rollback_then_regenerate(self):
        self.message('归档办公效率')
        with patch.object(organizer, '_apply', side_effect=RuntimeError('synthetic disk failure')):
            self.assertEqual(self.action('approve')['status'], 'failed')
        self.assertFalse(notes.get_task('a').get('archived_at'))
        self.assertEqual(self.message('那帮我归档')['status'], 'awaiting_approval')
        self.assertEqual(self.action('approve')['result']['status'], 'executed')

    def test_http_conflict_and_create_get_list(self):
        self.message('归档办公效率')
        response = self.http.post('/api/organizer/sessions/' + self.session['session_id'] + '/approve', json={
            'expected_revision': 0, 'request_id': 'bad', 'plan_id': self.session['plan']['plan_id']}).json()
        self.assertEqual(response['code'], 409)
        self.assertEqual(self.http.get('/api/organizer/sessions').json()['data']['sessions'][0]['session_id'], self.session['session_id'])

    def test_create_folder_and_move_notes_with_undo(self):
        self.assertEqual(self.message('新建文件夹叫学习资料')['status'], 'awaiting_approval')
        self.assertEqual(self.action('approve')['result']['status'], 'executed')
        self.assertTrue(any(f['name'] == '学习资料' for f in folders.list_folders()['folders']))
        self.action('undo')
        self.assertFalse(any(f['name'] == '学习资料' for f in folders.list_folders()['folders']))

        result = self.message('把办公效率的笔记移到默认')
        self.assertEqual(result['status'], 'awaiting_approval')
        self.assertEqual(result['plan']['operations'], [
            {'type': 'move_notes', 'task_ids': ['a', 'b'], 'folder_id': 'default'}])
        self.assertEqual(self.action('approve')['result']['status'], 'executed')
        self.assertEqual(folders._read()['assignments'].get('a', 'default'), 'default')
        self.action('undo')
        self.assertEqual(folders._read()['assignments']['a'], 'office')

    def test_parallel_duplicate_confirmation_is_serial_and_idempotent(self):
        self.message('归档办公效率')
        data = {'expected_revision': self.session['revision'], 'request_id': 'parallel',
                'plan_id': self.session['plan']['plan_id']}
        with ThreadPoolExecutor(max_workers=2) as worker:
            futures = [worker.submit(sessions.action, self.session['session_id'], 'approve', data) for _ in range(2)]
            results = [f.result(timeout=10) for f in futures]
        self.assertEqual(sessions.get(self.session['session_id'])['result']['status'], 'executed')
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(all(r['revision'] in (self.session['revision'], self.session['revision'] + 1) for r in results))

    def test_text_confirmation_preserves_bound_plan_and_checkpoint(self):
        self.message('归档办公效率')
        old_plan, revision = self.session['plan']['plan_id'], self.session['revision']
        calls = len(self.calls)
        for text in ('确认', '确认执行', '可以执行', '好的，确认'):
            result = self.message(text)
            self.assertEqual(result['status'], 'awaiting_approval')
            self.assertEqual(result['plan']['plan_id'], old_plan)
            self.assertEqual(result['revision'], revision)
            self.assertIn('按钮', result['history'][-1]['content'])
        self.assertEqual(len(self.calls), calls)
        self.assertEqual(self.action('approve')['result']['status'], 'executed')

    def test_confirmation_without_plan_never_calls_model_or_promises(self):
        result = self.message('确认执行')
        self.assertIsNone(result['plan'])
        self.assertEqual(result['revision'], 0)
        self.assertIn('没有待审批', result['history'][-1]['content'])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.answer_calls, [])

    def test_reasoning_and_context_settings_reach_model(self):
        model_context.save_settings('fake', 'gpt-5.4', model_window=128000, user_limit=64000, output_reserve=8192)
        result = self.message('归档办公效率', model_name='gpt-5.4', reasoning_effort='high', context_limit=272000)
        self.assertEqual(result['status'], 'awaiting_approval')
        self.assertEqual(self.answer_calls[-1]['reasoning_effort'], 'high')
        self.assertNotIn('temperature', self.answer_calls[-1])
        self.assertEqual(result['context']['limit'], 55808)
        self.assertEqual(self.answer_calls[-1]['max_completion_tokens'], 8192)
        result = self.message('解释这个错误', model_name='gpt-5.4', reasoning_effort='low', context_limit=272000)
        self.assertEqual(self.answer_calls[-1]['reasoning_effort'], 'low')
        self.assertEqual(result['context']['limit'], 55808)
        self.assertEqual(self.answer_calls[-1]['max_completion_tokens'], 8192)
        self.assertGreater(result['context']['input_tokens'], 0)

    def test_unknown_model_can_request_explicit_effort_without_test_unlock(self):
        result = self.message('归档办公效率', reasoning_effort='high')
        self.assertEqual(result['status'], 'awaiting_approval')
        self.assertEqual(self.answer_calls[-1]['reasoning_effort'], 'high')
        self.assertFalse(library.list_entries()['entries'].get('a', {}).get('archived', False))

    def test_readonly_provider_cannot_invent_confirmation_authority(self):
        with self.assertRaisesRegex(ValueError, '没有可执行计划'):
            organizer._readonly_reply('请回复“确认”，确认后我将移动这两篇笔记。')
        self.assertEqual(organizer._readonly_reply('生成计划后，点击计划上的“确认执行”按钮。'),
                         '生成计划后，点击计划上的“确认执行”按钮。')

    def test_external_tracing_env_is_disabled_only_inside_graph(self):
        from langsmith.run_helpers import get_tracing_context
        seen = []
        original_client = self.client

        def inspect_client(provider, model, protocol='openai-chat', *, native_search=False):
            seen.append(get_tracing_context()['enabled'])
            return original_client(provider, model, protocol=protocol, native_search=native_search)

        with patch.dict(os.environ, {'LANGSMITH_TRACING': 'true', 'LANGCHAIN_TRACING_V2': 'true'}), \
                patch.object(organizer, 'get_client', side_effect=inspect_client):
            self.message('归档办公效率')
            self.assertEqual(seen, [False])
            self.assertEqual(os.environ['LANGSMITH_TRACING'], 'true')
            self.assertEqual(self.session['status'], 'awaiting_approval')

    def test_old_completion_cannot_remove_new_active_token(self):
        old_started, old_end, new_started, new_end = [threading.Event() for _ in range(4)]
        count_lock = threading.Lock()
        count = [0]
        original_client = self.client

        def staggered_client(provider, model, protocol='openai-chat', *, native_search=False):
            client = original_client(provider, model, protocol=protocol, native_search=native_search)
            original = client.client.chat.completions.create

            def create(**kwargs):
                with count_lock:
                    count[0] += 1
                    number = count[0]
                start, end = (old_started, old_end) if number == 1 else (new_started, new_end)
                start.set()
                if not end.wait(10):
                    raise RuntimeError('test timeout')
                return original(**kwargs)

            client.client.chat.completions.create = create
            return client

        sid = self.session['session_id']

        def submit_message(text, revision):
            return sessions.message(sid, {'instruction': text, 'provider_id': 'fake', 'model_name': 'fake',
                'scope': {'kind': 'all', 'folder_id': None, 'task_ids': []},
                'expected_revision': revision, 'request_id': uuid.uuid4().hex})

        with patch.object(organizer, 'get_client', side_effect=staggered_client), ThreadPoolExecutor(max_workers=2) as worker:
            old = worker.submit(submit_message, '归档办公效率', 0)
            self.assertTrue(old_started.wait(5))
            cancelled = sessions.action(sid, 'cancel', {'expected_revision': 1, 'request_id': 'stop', 'plan_id': None})
            new = worker.submit(submit_message, '那帮我归档', cancelled['revision'])
            self.assertTrue(new_started.wait(5))
            old_end.set()
            old.result(timeout=10)
            current = sessions.get(sid)
            self.assertEqual(current['status'], 'planning')
            with self.assertRaisesRegex(ValueError, '仍在运行'):
                sessions.action(sid, 'recover', {'expected_revision': current['revision'], 'request_id': 'recover', 'plan_id': None})
            new_end.set()
            self.assertEqual(new.result(timeout=10)['status'], 'awaiting_approval')

    def test_protocol_survives_answer_plan_checkpoint_and_compaction(self):
        for protocol in ('openai-chat', 'openai-responses', 'anthropic'):
            with self.subTest(protocol=protocol):
                self.message('解释模型连接问题', protocol=protocol)
                self.assertEqual(self.clients[-1], protocol)
                self.assertEqual(self.closed_clients[-1], protocol)
                self.assertEqual(self.session['protocol'], protocol)
                self.message('归档办公效率', protocol=protocol)
                before = self.session
                with sessions._graph() as graph:
                    checkpoint = graph.get_state({'configurable': {'thread_id': before['session_id'] + ':' + str(before['revision'])}})
                self.assertEqual(checkpoint.values['protocol'], protocol)
                self.seed_history(8)
                with patch.object(sessions, 'compact_history', side_effect=self.fake_compaction):
                    after = sessions.compact(before['session_id'], {**self.compact_data(), 'protocol': protocol})
                self.assertEqual(self.clients[-1], protocol)
                self.assertEqual(self.closed_clients[-1], protocol)
                self.assertEqual(after['plan'], before['plan'])
                self.assertEqual(after['revision'], before['revision'])
                self.session = after
                self.action('cancel')

    def test_safe_errors_preserve_http_request_id_and_protocol_without_retry(self):
        from app.utils.ai_errors import SafeAIError
        for status in (400, 401, 429, 503):
            details = {'kind': 'upstream_http', 'http_status': status, 'upstream_code': 'unavailable',
                       'request_id': 'request-example', 'occurred_at': '2026-10-10T00:00:00+00:00',
                       'protocol': 'openai-responses', 'detail': f'供应商拒绝请求（HTTP {status}）'}
            with patch.object(organizer, '_complete_stream', side_effect=SafeAIError(details)) as completion:
                result = self.message('解释错误', protocol='openai-responses')
            self.assertEqual(result['status'], 'failed')
            self.assertEqual(result['error'], details['detail'])
            self.assertEqual(result['error_details'], details)
            self.assertEqual(sessions.get(result['session_id'])['error_details'], details)
            self.assertEqual(completion.call_count, 1)
            self.assertEqual(self.closed_clients[-1], 'openai-responses')

    def test_tool_pagination_sources_are_server_records_and_tool_paths_are_rejected(self):
        from app.services import library_search
        actual = {'source_id': 'note:c:v:s1', 'note_id': 'c', 'version_id': 'v', 'section_id': 's1',
                  'title': '真实检索', 'text': '有依据的内容', 'archived': False}
        tool_response = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
            content=None, tool_calls=[types.SimpleNamespace(id='call-1', function=types.SimpleNamespace(
                name='search_library', arguments='{"query":"UV","offset":8,"limit":8}'))]))])
        bad_tool_response = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
            content=None, tool_calls=[types.SimpleNamespace(id='call-2', function=types.SimpleNamespace(
                name='read_note_sections', arguments='{"note_id":"c","file_path":"C:/secret"}'))]))])
        final_response = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
            content='参考真实检索结果。模型声称来源 fabricated-source。'))])
        sources = []
        result = {'results': [actual], 'offset': 0, 'has_more': True, 'next_offset': 8}
        with patch.object(library_search, 'search_library', return_value=result) as search, \
                patch.object(library_search, 'read_note_sections', return_value={'results': []}), \
                patch.object(organizer, '_complete_stream', side_effect=[(tool_response, {}), (bad_tool_response, {}), (final_response, {})]) as completion:
            organizer.answer('UV', 'fake', 'fake', [], '', {}, sources_sink=sources)
        self.assertEqual(search.call_args_list[-1].kwargs['offset'], 8)
        self.assertEqual(completion.call_count, 3)
        self.assertEqual([s['source_id'] for s in sources], ['note:c:v:s1'])
        tool_messages = completion.call_args.args[2]
        self.assertIn('只允许资料库只读工具', tool_messages[-1]['content'])

    def test_reading_tool_context_and_model_rounds_have_hard_budgets(self):
        from app.services import library_search
        oversized = {'results': [{'note_id': 'c', 'version_id': 'v', 'section_id': 's1',
                                  'source_id': 'note:c:v:s1', 'text': 'U' * 100000}]}
        sources, budget = [], [organizer.LIBRARY_TEXT_BUDGET]
        with patch.object(library_search, 'search_library', return_value=oversized):
            result = organizer._run_library_tool('search_library', {'query': 'UV'}, sources, budget)
        self.assertEqual(sum(len(s['text']) for s in result['results']), organizer.LIBRARY_TEXT_BUDGET)
        self.assertEqual(budget[0], 0)
        self.assertTrue(result['budget_exhausted'])
        repeating = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
            content=None, tool_calls=[types.SimpleNamespace(id='call', function=types.SimpleNamespace(
                name='search_library', arguments='{"query":"UV"}'))]))])
        with patch.object(library_search, 'search_library', return_value={'results': []}), \
                patch.object(organizer, '_complete_stream', return_value=(repeating, {})) as completion:
            with self.assertRaisesRegex(ValueError, '预算'):
                organizer.answer('UV', 'fake', 'fake', [], '', {})
        self.assertEqual(completion.call_count, organizer.LIBRARY_MODEL_ROUNDS + 1)
        self.assertTrue(completion.call_args.kwargs['final'])

    def test_old_protocol_defaults_and_request_max_reasoning_web_types(self):
        from app.models.organizer_requests import PlanRequest, SessionCompactRequest
        request = PlanRequest(instruction='查询', provider_id='fake', model_name='fake', reasoning_effort='max')
        self.assertEqual(request.protocol, 'openai-chat')
        self.assertTrue(request.web_search)
        self.assertEqual(request.web_search_mode, 'native')
        with sessions.LOCK, sessions._db() as db:
            old = sessions._load(db, self.session['session_id'])
            old.pop('protocol', None)
            old.pop('error_details', None)
            sessions._save(db, old)
        self.assertEqual(sessions.get(old['session_id'])['protocol'], 'openai-chat')
        self.assertEqual(SessionCompactRequest(**self.compact_data()).protocol, 'openai-chat')

    def test_native_tool_history_keeps_protocol_blocks_and_web_sources(self):
        from app.services.protocol_clients import Message
        from app.services import library_search
        call = types.SimpleNamespace(id='call-1', function=types.SimpleNamespace(
            name='search_library', arguments='{"query":"UV"}'))
        native = Message('', [call], native=[{'type': 'reasoning', 'encrypted_content': 'SYNTHETIC_REASONING'},
                                            {'type': 'function_call', 'call_id': 'call-1', 'name': 'search_library', 'arguments': '{"query":"UV"}'}])
        source = {'source_type': 'web', 'source_id': 'web-1', 'title': '真实工具网页', 'url': 'https://example.com/official'}
        first = types.SimpleNamespace(choices=[types.SimpleNamespace(message=native)], web_sources=[source], web_search_used=True)
        second = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(content='基于来源回答。'))])
        with patch.object(library_search, 'search_library', return_value={'results': []}), \
                patch.object(organizer, '_complete_stream', side_effect=[(first, {}), (second, {})]) as completion:
            result = self.message('查询UV', protocol='openai-responses', web_search=True)
        self.assertEqual(result['status'], 'completed')
        self.assertIn(native, completion.call_args.args[2])
        self.assertEqual(result['history'][-1]['sources'], [source])
        self.assertTrue(result['context']['web_search_used'])
        self.assertTrue(completion.call_args_list[0].kwargs['web_search'])
        self.assertFalse(completion.call_args_list[1].kwargs['web_search'])
        self.assertEqual(completion.call_args_list[0].kwargs['search_query'], '查询UV')

    def test_failed_provider_keeps_retrieved_sources_without_plan(self):
        from app.services import library_search
        from app.utils.ai_errors import SafeAIError
        actual = {'source_id': 'note:c:v:s1', 'note_id': 'c', 'version_id': 'v', 'section_id': 's1',
                  'text': '参考内容', 'archived': False}
        tool_resp = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
            content='', tool_calls=[_tool_call('tc-s', 'search_library', {'query': 'UV'})]))])
        with patch.object(library_search, 'search_library', return_value={'results': [actual]}), \
                patch.object(organizer, '_complete_stream', side_effect=[(tool_resp, {}), SafeAIError({'detail': '上游失败', 'http_status': 503})]):
            result = self.message('查找UV')
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['history'][-1]['sources'][0]['source_id'], actual['source_id'])
        self.assertIsNone(result['plan'])

    def test_real_unverified_tool_model_gets_tools_without_capability_precheck(self):
        from app.services import model_capabilities
        original = self.client

        def real_identity(provider, model, protocol='openai-chat', *, native_search=False):
            client = original(provider, model, protocol, native_search=native_search)
            client.client.bilinote_provider_id = provider
            return client

        for features in ({}, {'tools': {'status': 'unsupported'}}, {'tools': {'status': 'failed'}},
                         {'tools': {'status': 'inconclusive'}}):
            with patch.object(organizer, 'get_client', side_effect=real_identity), \
                    patch.object(model_capabilities, 'get_capabilities', return_value={'features': features}) as precheck:
                result = self.message('查找UV')
            self.assertEqual(result['status'], 'completed')
            self.assertIn('tools', self.answer_calls[-1])
            precheck.assert_not_called()

    def test_readonly_reply_rejects_unbacked_plan_card_claims(self):
        with self.assertRaisesRegex(ValueError, '没有可执行计划'):
            organizer._readonly_reply('我已提交待确认的整理计划：计划卡已显示在界面中，请点击卡片上的「确认执行」；确认后才会真正生效。')
        with self.assertRaisesRegex(ValueError, '没有可执行计划'):
            organizer._readonly_reply('请点击下方的「确认执行」按钮完成归档。')
        self.assertEqual(
            organizer._readonly_reply('整理计划只在点击计划卡上的「确认执行」后才会生效。'),
            '整理计划只在点击计划卡上的「确认执行」后才会生效。',
        )

    def test_unbacked_plan_claim_auto_retries_and_recovers_real_plan(self):
        from app.services import library_search
        overview_resp = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
            content='', tool_calls=[_tool_call('tc-ov', 'list_library_overview', {'limit': 50})]))])
        hallucinated_resp = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
            content='我已提交待确认的整理计划：归档笔记 A。计划卡已显示在界面中，请点击卡片上的「确认执行」。', tool_calls=None))])
        real_plan_resp = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
            content='', tool_calls=[_tool_call('tc-plan', 'propose_organize_plan', {
                'explanation': '已生成归档计划，请点击确认执行。',
                'operations': [{'type': 'archive', 'task_ids': ['a'], 'folder_id': None, 'tags': None}],
            })]))])
        seen_events = []

        def fake_complete(*args, **kwargs):
            sink = kwargs.get('event_sink')
            step = fake_complete.calls
            fake_complete.calls += 1
            if step == 0:
                return overview_resp, {'input_tokens': 100}
            if step == 1:
                if sink:
                    sink({'type': 'delta', 'text': '我已提交待确认的整理计划'})
                return hallucinated_resp, {'input_tokens': 150}
            return real_plan_resp, {'input_tokens': 200}

        fake_complete.calls = 0
        with patch.object(library_search, 'list_library_overview', return_value={'notes': [{'note_id': 'a', 'title': 'A'}]}), \
                patch.object(organizer, '_complete_stream', side_effect=fake_complete):
            result = sessions.message(
                self.session['session_id'],
                {
                    'instruction': '帮我归档所有笔记',
                    'provider_id': 'fake',
                    'model_name': 'fake',
                    'scope': {'kind': 'all', 'folder_id': None, 'task_ids': []},
                    'expected_revision': self.session['revision'],
                    'request_id': uuid.uuid4().hex,
                },
                live_sink=seen_events.append,
            )
        self.assertEqual(result['status'], 'awaiting_approval')
        self.assertIsNotNone(result['plan'])
        self.assertEqual(result['plan']['operations'], [{'type': 'archive', 'task_ids': ['a']}])
        self.assertTrue(any(ev.get('type') == 'reset' for ev in seen_events))

    def test_unbacked_plan_claim_fails_closed_after_retry_exhausted(self):
        hallucinated = types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(
            content='已提交待确认的整理计划，请点击卡片上的「确认执行」。', tool_calls=None))])
        with patch.object(organizer, '_complete_stream', side_effect=[(hallucinated, {}), (hallucinated, {})]):
            result = self.message('帮我归档所有笔记')
        self.assertEqual(result['status'], 'failed')
        self.assertIsNone(result['plan'])
        self.assertIn('没有可执行计划', result['error'])


class TurnCancellationTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        p = patch.object(sessions, 'SESSION_ROOT', Path(self.root.name))
        p.start()
        self.addCleanup(p.stop)
        self.sid = sessions.create()['session_id']

    def data(self, revision):
        return {'instruction': '解释', 'provider_id': 'fake', 'model_name': 'fake',
                'expected_revision': revision, 'request_id': uuid.uuid4().hex}

    def graph(self, invoke):
        return patch.object(sessions, '_graph',
                            lambda: nullcontext(types.SimpleNamespace(invoke=invoke)))

    def test_disconnect_before_stream_registration(self):
        release, finished, started = (threading.Event() for _ in range(3))
        real_message = sessions.message

        def tracked(*args, **kwargs):
            try:
                return real_message(*args, **kwargs)
            finally:
                finished.set()

        def invoke(state, config):
            sessions.LIVE_SINKS[(self.sid, state['revision'])]({'type': 'status'})
            if not release.wait(5):
                raise AssertionError('worker did not resume')
            sessions._stream_callbacks(state)
            started.set()
            return {'text': 'ok'}

        with self.graph(invoke), patch.object(sessions, 'message', tracked):
            reader = sessions.stream_message(self.sid, self.data(0))
            try:
                self.assertEqual(next(reader)['type'], 'meta')
                self.assertEqual(next(reader)['type'], 'work')
            finally:
                reader.close()
                release.set()
            self.assertTrue(finished.wait(5))
        self.assertFalse(started.is_set(), 'disconnected before upstream registration')
        self.assertEqual(sessions.get(self.sid)['status'], 'cancelled')

    def test_old_reader_close_leaves_next_turn_running(self):
        old_returned, release_old, new_ready, release_new, new_closed, finished = (
            threading.Event() for _ in range(6))
        real_message = sessions.message

        def tracked(*args, **kwargs):
            try:
                result = real_message(*args, **kwargs)
                old_returned.set()
                if not release_old.wait(5):
                    raise AssertionError('old reader did not close')
                return result
            finally:
                finished.set()

        def invoke(state, config):
            _, _, st = sessions._stream_callbacks(state)
            if state['revision'] == 1:
                sessions.LIVE_SINKS[(self.sid, 1)]({'type': 'status'})
            else:
                st['stream_close'] = new_closed.set
                new_ready.set()
                if not release_new.wait(5):
                    raise AssertionError('new worker did not resume')
                if st['cancelled']:
                    raise ValueError('unexpected stop')
            return {'text': 'ok'}

        with self.graph(invoke), patch.object(sessions, 'message', tracked), ThreadPoolExecutor(1) as pool:
            reader = sessions.stream_message(self.sid, self.data(0))
            try:
                self.assertEqual(next(reader)['type'], 'meta')
                self.assertEqual(next(reader)['type'], 'work')
                self.assertTrue(old_returned.wait(5))
                new = pool.submit(real_message, self.sid, self.data(1))
                self.assertTrue(new_ready.wait(5))
                reader.close()
                self.assertFalse(new_closed.is_set(), 'old close must not touch a newer request')
            finally:
                reader.close()
                release_old.set()
                release_new.set()
            self.assertEqual(new.result(5)['status'], 'completed')
            self.assertTrue(finished.wait(5))

    def test_cancel_after_terminal_commit_records_one_stop(self):
        committed, resume = threading.Event(), threading.Event()
        state = threading.local()
        lock, save = sessions.LOCK, sessions._save

        class Gate:
            def __enter__(self):
                lock.acquire()
                return self

            def __exit__(self, *exc):
                lock.release()
                if getattr(state, 'pause', False):
                    state.pause = False
                    committed.set()
                    if not resume.wait(5):
                        raise AssertionError('worker did not resume')

        def observe(db, record):
            save(db, record)
            if getattr(state, 'worker', False) and record['status'] == 'cancelled':
                state.pause = True

        def invoke(*args):
            exc = ValueError('stopped')
            exc.stopped = True
            raise exc

        def work():
            state.worker = True
            return sessions.message(self.sid, self.data(0))

        with self.graph(invoke), patch.object(sessions, 'LOCK', Gate()), patch.object(
                sessions, '_save', observe), ThreadPoolExecutor(1) as pool:
            future = pool.submit(work)
            try:
                self.assertTrue(committed.wait(5))
                result = sessions.action(self.sid, 'cancel',
                                         {'expected_revision': 1, 'request_id': uuid.uuid4().hex})
                self.assertEqual([e['phase'] for e in result['history'] if e['role'] == 'assistant'],
                                 ['cancelled'])
                self.assertEqual(sum(e['type'] == 'cancelled' for e in result['events']), 1)
                self.assertNotIn(self.sid, sessions.ACTIVE)
            finally:
                resume.set()
            self.assertEqual(future.result(5)['status'], 'cancelled')


if __name__ == '__main__':
    unittest.main()
