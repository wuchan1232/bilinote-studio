import json
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.services import note_naming as naming, note_storage as notes
from app.routers import note_naming as router


class FakeCompletions:
    def __init__(self, content='', finish_reason='stop', error=None):
        self.content, self.finish_reason, self.error = content, finish_reason, error
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        message = SimpleNamespace(content=self.content)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=self.finish_reason)])


def fake_gpt(**kwargs):
    completions = FakeCompletions(**kwargs)
    return SimpleNamespace(client=SimpleNamespace(chat=SimpleNamespace(completions=completions)), model='m'), completions


STRUCTURED = json.dumps({
    'schema_version': 1, 'title': '原标题',
    'sections': [
        {'title': '安装 Node.js', 'core_takeaways': [{'spans': [{'text': '用 nvm 管理版本'}]}]},
        {'title': '创建 Vite 项目', 'core_takeaways': []},
    ],
}, ensure_ascii=False)


class CleanTitleTest(unittest.TestCase):
    def test_strips_platform_suffix_promo_brackets_hashtags_and_emoji(self):
        raw = '【建议收藏】🔥Vue3 从入门到实战【完整版】#前端 #教程_哔哩哔哩_bilibili'
        self.assertEqual(naming.clean_title(raw, 'bilibili'), 'Vue3 从入门到实战')

    def test_keeps_meaningful_brackets_and_words(self):
        self.assertEqual(naming.clean_title('【Python】第3讲：函数 (Part 1)'), '【Python】第3讲：函数 (Part 1)')

    def test_drops_promo_segment_after_separator(self):
        self.assertEqual(naming.clean_title('【4K】三分钟学会 Git 分支管理（干货）| 程序员必看'), '三分钟学会 Git 分支管理')
        self.assertEqual(naming.clean_title('Rust 所有权 | 第 2 期'), 'Rust 所有权 | 第 2 期')

    def test_local_file_name(self):
        self.assertEqual(naming.clean_title('Blender_建模基础_第02课.mp4', 'local'), 'Blender 建模基础 第02课')

    def test_never_returns_empty_for_non_empty_input(self):
        self.assertEqual(naming.clean_title('【合集】'), '【合集】')
        self.assertEqual(naming.clean_title(''), '')

    def test_collapses_repeated_punctuation_and_caps_length(self):
        self.assertEqual(naming.clean_title('太好用了！！！'), '太好用了')
        self.assertLessEqual(len(naming.clean_title('长' * 200)), naming.CLEAN_MAX_CHARS)


class AiNameTest(unittest.TestCase):
    def test_outline_uses_generated_sections_only(self):
        outline = naming.note_outline(STRUCTURED)
        self.assertIn('- 安装 Node.js', outline)
        self.assertIn('用 nvm 管理版本', outline)
        markdown = naming.note_outline('> 来源链接：https://x\n# 总览\n![图](a.png)\n正文第一段\n## 第二章')
        self.assertEqual(markdown, '- 总览\n  · 正文第一段\n- 第二章')
        self.assertLessEqual(len(naming.note_outline({'sections': [{'title': 'x' * 5000}]})), naming.CONTEXT_MAX_CHARS)

    def test_one_small_request(self):
        gpt, completions = fake_gpt(content='标题：《用 Vite 搭建 Vue3 项目》。')
        result = naming.auto_title('ai', source_title='原标题', gpt=gpt, note=STRUCTURED)
        self.assertEqual(result['text'], '用 Vite 搭建 Vue3 项目')
        self.assertEqual(result['source'], 'ai')
        self.assertEqual(len(completions.calls), 1)
        call = completions.calls[0]
        self.assertEqual(call['max_tokens'], naming.AI_MAX_TOKENS)
        self.assertLess(len(call['messages'][0]['content']), naming.CONTEXT_MAX_CHARS + 600)

    def test_reasoning_block_is_removed(self):
        self.assertEqual(naming.sanitize_ai_name('<think>先想想</think>\nVue3 入门'), 'Vue3 入门')

    def test_falls_back_to_clean_title(self):
        cases = [dict(error=RuntimeError('429 Too Many Requests')), dict(content=''),
                 dict(content='x' * 200), dict(content='好标题', finish_reason='length')]
        for kwargs in cases:
            gpt, completions = fake_gpt(**kwargs)
            result = naming.auto_title('ai', source_title='Vue3 教程_哔哩哔哩_bilibili', gpt=gpt, note=STRUCTURED)
            self.assertEqual(result, {'text': 'Vue3 教程', 'source': 'clean', 'updated_at': result['updated_at']})
            self.assertEqual(len(completions.calls), 1)

    def test_cancellation_is_not_swallowed(self):
        error = RuntimeError('cancelled')
        error.cancelled = True
        gpt, _ = fake_gpt(error=error)
        with self.assertRaises(RuntimeError):
            naming.auto_title('ai', source_title='t', gpt=gpt, note=STRUCTURED)

    def test_modes(self):
        gpt, completions = fake_gpt(content='AI 名称')
        self.assertIsNone(naming.auto_title('original', source_title='t', gpt=gpt, note=STRUCTURED))
        self.assertEqual(naming.auto_title('clean', source_title='t #话题', gpt=gpt, note=STRUCTURED)['text'], 't')
        self.assertEqual(completions.calls, [])
        self.assertEqual(naming.auto_title('ai', source_title='t', gpt=None, note=STRUCTURED)['source'], 'clean')

    def test_manual_validation(self):
        self.assertEqual(naming.validate_manual('  我的  笔记 '), '我的 笔记')
        for bad in ('', '   ', 'x' * 81, 'a\x00b', 3):
            with self.assertRaises(ValueError):
                naming.validate_manual(bad)


class NamingStorageTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        context = patch.object(notes, 'ROOT', self.root / 'notes')
        context.start()
        self.addCleanup(context.stop)
        notes.save_task({'id': 'one', 'status': 'SUCCESS', 'markdown': '# 正文', 'audioMeta': {'title': '原标题'}})
        app = FastAPI()
        app.include_router(router.router, prefix='/api')
        self.client = TestClient(app)

    def test_public_task_exposes_empty_name(self):
        self.assertIsNone(notes.get_task('one')['note_title'])
        self.assertEqual(notes.get_task('one')['audioMeta']['title'], '原标题')

    def test_automatic_name_never_replaces_manual_name(self):
        notes.save_task({'id': 'one', 'note_title': naming.entry('自动', 'ai')})
        self.assertEqual(notes.get_task('one')['note_title']['text'], '自动')
        notes.set_note_title('one', naming.entry('我的名字', 'manual'))
        for incoming in (naming.entry('新自动', 'ai'), None):
            notes.save_task({'id': 'one', 'markdown': '# 新版本', 'note_title': incoming})
            self.assertEqual(notes.get_task('one')['note_title']['text'], '我的名字')
        notes.set_note_title('one', naming.entry('别的', 'clean'), replace_manual=False)
        self.assertEqual(notes.get_task('one')['note_title']['text'], '我的名字')

    def test_save_result_applies_or_clears_automatic_name(self):
        @dataclass
        class Result:
            markdown: str
            transcript: dict
            audio_meta: dict
            evidence: dict = field(default_factory=dict)
            note_title: dict = None
            note_title_set: bool = False

        notes.save_result('one', Result('# v2', {}, {'title': '原标题'}, note_title=naming.entry('AI 名', 'ai'), note_title_set=True))
        self.assertEqual(notes.get_task('one')['note_title']['source'], 'ai')
        notes.save_result('one', Result('# v3', {}, {'title': '原标题'}))
        self.assertEqual(notes.get_task('one')['note_title']['text'], 'AI 名')
        notes.save_result('one', Result('# v4', {}, {'title': '原标题'}, note_title_set=True))
        self.assertIsNone(notes.get_task('one')['note_title'])

    def test_invalid_entries_are_dropped(self):
        notes.save_task({'id': 'one', 'note_title': {'text': '', 'source': 'ai'}})
        self.assertIsNone(notes.get_task('one')['note_title'])
        with self.assertRaises(ValueError):
            notes.set_note_title('one', {'text': 'x', 'source': 'robot'})
        with self.assertRaises(FileNotFoundError):
            notes.set_note_title('missing', naming.entry('x', 'manual'))

    def test_rename_and_reset_endpoints(self):
        response = self.client.put('/api/notes/one/name', json={'name': ' 我的 Vue 笔记 '}).json()
        self.assertEqual(response['code'], 0)
        self.assertEqual(response['data']['note_title']['text'], '我的 Vue 笔记')
        self.assertEqual(response['data']['note_title']['source'], 'manual')
        self.assertEqual(self.client.put('/api/notes/one/name', json={'name': '  '}).json()['code'], 400)
        self.assertEqual(self.client.put('/api/notes/missing/name', json={'name': 'x'}).json()['code'], 404)
        self.assertEqual(self.client.put('/api/notes/../name', json={'name': 'x'}).status_code, 404)

        gpt, completions = fake_gpt(content='AI 起的名')
        with patch.object(router, '_gpt_for', return_value=gpt):
            reset = self.client.post('/api/notes/one/name/auto').json()
        self.assertEqual(reset['data']['note_title'], dict(reset['data']['note_title'], text='AI 起的名', source='ai'))
        self.assertEqual(len(completions.calls), 1)

    def test_settings_endpoint(self):
        with patch.dict('os.environ', {'NOTE_NAMING_FILE': str(self.root / 'naming.json')}):
            self.assertEqual(self.client.get('/api/note_naming/settings').json()['data'], {'mode': 'ai'})
            self.assertEqual(self.client.put('/api/note_naming/settings', json={'mode': 'clean'}).json()['data'], {'mode': 'clean'})
            self.assertEqual(self.client.get('/api/note_naming/settings').json()['data'], {'mode': 'clean'})
            self.assertEqual(self.client.put('/api/note_naming/settings', json={'mode': 'x'}).status_code, 422)
            with patch.object(router, '_gpt_for', side_effect=AssertionError('clean mode must not call a model')):
                reset = self.client.post('/api/notes/one/name/auto').json()
            self.assertEqual(reset['data']['note_title']['text'], '原标题')
            (self.root / 'naming.json').write_text('not json', encoding='utf-8')
            self.assertEqual(naming.read_settings(notes.ROOT), {'mode': 'ai'})


class GeneratorHookTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for target, value in ((notes, root / 'notes'),):
            context = patch.object(target, 'ROOT', value)
            context.start()
            self.addCleanup(context.stop)
        env = patch.dict('os.environ', {'NOTE_NAMING_FILE': str(root / 'naming.json')})
        env.start()
        self.addCleanup(env.stop)
        notes.save_task({'id': 'one', 'status': 'PENDING', 'markdown': '', 'audioMeta': {'title': '原标题'}})

    def test_skips_model_call_when_user_already_named_note(self):
        from app.services.note import NoteGenerator
        gpt, completions = fake_gpt(content='AI 名')
        meta = SimpleNamespace(title='原标题')
        title, applied = NoteGenerator._auto_note_title('one', gpt, meta, STRUCTURED, 'bilibili', 'zh-CN')
        self.assertTrue(applied)
        self.assertEqual(title['text'], 'AI 名')
        notes.set_note_title('one', naming.entry('我的', 'manual'))
        self.assertEqual(NoteGenerator._auto_note_title('one', gpt, meta, STRUCTURED, 'bilibili', 'zh-CN'), (None, False))
        self.assertEqual(len(completions.calls), 1)

    def test_naming_failure_never_fails_the_note(self):
        from app.services.note import NoteGenerator
        gpt, completions = fake_gpt(content='AI 名')
        with patch.object(notes, 'get_task', side_effect=OSError('disk')):
            self.assertEqual(NoteGenerator._auto_note_title('one', gpt, SimpleNamespace(title='t'), STRUCTURED, '', 'zh-CN'),
                             (None, False))
        self.assertEqual(completions.calls, [])


if __name__ == '__main__':
    unittest.main()
