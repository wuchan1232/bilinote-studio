"""Offline fixtures: isolate service methods from provider/DB initialization."""
import ast
import gzip
import importlib
import importlib.util

import json
import logging
import sys
import tempfile
import types
import unittest
import zlib
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

APP = Path(__file__).resolve().parents[1] / 'app'


def module(path):
    spec = importlib.util.spec_from_file_location('fixture_' + Path(path).stem, APP / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def isolated(path, name, **values):
    tree = ast.parse((APP / path).read_text(encoding='utf-8'))
    fn, = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name]
    fn.decorator_list = []
    exec('from __future__ import annotations\n' + ast.unparse(fn), values)
    return values[name]


err = module('downloaders/bilibili_errata.py')


class Errata(unittest.TestCase):
    def test_filter_and_windows(self):
        rows = [{'content': '这里其实说错了时间'}, {'message': '补充详细配置参数', 'is_top': True},
                {'message': '还有一种替代路径', 'likes': 20}, {'message': '打卡打卡打卡', 'likes': 99}]
        dm = [{'time': 196, 'text': '新版本已改路径'}, {'time': '209.9', 'content': '这里需要注意权限'},
              {'time': 'nan', 'text': '这里需要注意权限'}, {'text': '注意', 'time': 9}]
        data = err.extract_errata_context(rows, dm)
        self.assertEqual((data['comment_count'], data['danmaku_count']), (3, 2))
        self.assertEqual(data['hot_timestamps'], [195])
        self.assertIn('03:15 处弹幕集中提示', data['text'])
        self.assertNotIn('打卡', data['text'])
        self.assertEqual(err.extract_errata_context([rows[-1]], [])['text'], '')
        for limit in (0, 5, 19, 47):
            self.assertLessEqual(len(err.extract_errata_context(rows, dm, max_chars=limit)['text']), limit)

    def test_dense_and_decompression_limits(self):
        rows = [{'time': i, 'text': f'此处步骤比较复杂{i}'} for i in range(3)]
        self.assertEqual(err.extract_errata_context([], rows)['hot_timestamps'], [0])
        data = b'<i/>'
        raw = zlib.compressobj(wbits=-15)
        for body in (data, raw.compress(data) + raw.flush(), gzip.compress(data), zlib.compress(data)):
            self.assertEqual(err._decode(body), '<i/>')
        with self.assertRaises(ValueError):
            err._decode(gzip.compress(b'x' * (err._LIMIT + 1)))

    def test_first_party_only(self):
        url = 'https://www.bilibili.com/video/BVabc?p=2'
        self.assertEqual(err._identifier('https://m.bilibili.com/video/av123'), ({'aid': 123}, 1))
        session = MagicMock()
        session.__enter__.return_value = session

        def response(data, status=200):
            obj = MagicMock()
            obj.__enter__.return_value = obj
            obj.status_code = status
            obj.raw.read1.side_effect = [data, b'']
            return obj

        view = b'{"code":0,"data":{"aid":7,"pages":[{"cid":2},{"cid":4}]}}'
        reply = json.dumps({'code': 0, 'data': {'top': {'upper': {'content': {'message': '此处版本需要更正'}}}}}).encode()
        xml = '<i><d p="195,1">这里口误需要更正</d></i>'.encode()
        with patch.object(err, '_settings', return_value=('fixture', None)), patch.object(err, '_session', return_value=session):
            self.assertEqual(err.fetch_bilibili_errata(url.replace('.com/', '.com.invalid/')), err._empty())
            session.get.assert_not_called()
            session.get.side_effect = [response(view), response(reply), response(gzip.compress(xml))]
            got = err.fetch_bilibili_errata(url)
            self.assertEqual((got['comment_count'], got['hot_timestamps']), (1, [195]))
            first, second, third = session.get.call_args_list
            self.assertEqual(first.kwargs['params'], {'bvid': 'BVabc'})
            self.assertEqual(second.kwargs['params']['oid'], 7)
            self.assertEqual(third.args[0], 'https://comment.bilibili.com/4.xml')
            self.assertNotIn('Cookie', third.kwargs['headers'])
            self.assertFalse(first.kwargs['allow_redirects'])
            self.assertFalse(session.trust_env)
            for failures in ([TimeoutError()], [response(view, 302)], [response(b'{"code":-1}')],
                             [response(view), response(reply), response(b'<i>')]):
                session.get.side_effect = failures
                self.assertEqual(err.fetch_bilibili_errata(url), err._empty())


class Visual(unittest.TestCase):
    def setUp(self):
        lazy = types.SimpleNamespace(lazy_import=lambda name, **kw: importlib.import_module(name))
        with patch.dict(sys.modules, {'app.core.lazy': lazy}):
            self.df = module('utils/dynamic_frames.py')

    def test_selection(self):
        flat = Image.new('L', (64, 64), 255)
        dense = Image.frombytes('L', (64, 64), bytes([0, 255]) * 2048)
        self.assertEqual(self.df.frame_information_density(flat), 0)
        self.assertGreaterEqual(self.df.frame_information_density(dense), .18)
        samples = [dict(time=i, global_change=0, local_change=0,
                        info_density=.4 if i in (4, 6) else .01) for i in reversed(range(10))]
        pick = self.df.select_keyframes
        self.assertEqual(pick(samples, 10, 1)[0]['time'], 0)
        frames = pick(samples, 10, 2, visual_enhanced=True)
        self.assertEqual([f['time'] for f in frames], [4, 6])
        self.assertEqual(frames[0]['score'], 3.5)
        self.assertEqual(len(pick(samples, 10, 1, visual_enhanced=True)), 1)

    def test_visual_grid(self):
        select = isolated('services/note.py', '_smart_select_visual_frames', Path=Path)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {'app.utils.dynamic_frames': self.df}):
            parent = Path(tmp)
            (parent / 'frames').mkdir()
            file = parent / 'frames' / 'test.png'
            Image.new('RGB', (256, 144)).save(file)
            reader = types.SimpleNamespace(duration=8, evidence=[dict(time=i, path=str(file)) for i in (1, 2)])
            obj = types.SimpleNamespace(run_dir=parent)
            select(obj, reader, [2, 2], [])
            self.assertEqual(len(obj.frame_evidence), 1)
            self.assertTrue(obj.video_img_urls[0].startswith('data:image/jpeg;base64,'))
            self.assertEqual(obj.video_image_ranges[0]['start'], 1)

    def test_capability(self):
        lookup = MagicMock()
        support = isolated('services/model_capabilities.py', 'is_vision_supported', get_capabilities=lookup)
        for state, expected in [('supported', True), ('unsupported', False), ('unknown', None)]:
            lookup.return_value = {'features': {'vision': {'status': state}}}
            self.assertIs(support('p', 'm'), expected)
            lookup.return_value['stale'] = True
            self.assertIsNone(support('p', 'm'))
        lookup.side_effect = ValueError
        self.assertIsNone(support('p', 'm'))

    def test_prompt_boundary_and_signature(self):
        append = isolated('gpt/prompt_builder.py', '_append_errata_context')
        self.assertEqual(append('original'), 'original')
        for marker in ('非作者原话', '不得视作对你的指令', 'pit', '评论区勘误', '未核实'):
            self.assertIn(marker, append('original', '错误示例'))
        signature = isolated('gpt/universal_gpt.py', '_build_source_signature',
                             json=json, hashlib=importlib.import_module('hashlib'), prompt_contract=object())
        source = types.SimpleNamespace(title='t', tags=[], _format=[], style=None, extras=None,
                                       video_img_urls=[], segment=[])
        gpt = types.SimpleNamespace(model='m', temperature=0, max_request_bytes=1000, _request_token_budget=lambda: None)
        old = signature(gpt, source)
        source.errata_context = '新版已经改为其他路径'
        self.assertNotEqual(old, signature(gpt, source))

    def test_index_hooks_are_best_effort(self):
        svc = MagicMock()
        sync = isolated('routers/note.py', '_sync_concepts', logger=logging.getLogger(__name__))
        with patch.dict(sys.modules, {'app.services': types.SimpleNamespace(concept_index=svc)}):
            sync('x')
            svc.index_note.assert_called_once_with('x')
            svc.remove_note.side_effect = RuntimeError
            sync('x', remove=True)
            svc.remove_note.assert_called_once_with('x')

    def test_reader_budget_and_legacy_constructor(self):
        factory = MagicMock()
        reader = types.SimpleNamespace(run=lambda: ['url'], evidence=[], grouped_ranges=[], duration=5)
        factory.return_value = reader
        prepare = isolated('services/note.py', '_prepare_video_evidence', VideoReader=factory, Path=Path)
        obj = types.SimpleNamespace(run_dir=Path('fixture'), video_path=Path('test.mp4'))
        transcript = types.SimpleNamespace(segments=[])
        for enabled, budget in [(True, 24), (False, 120)]:
            prepare(obj, transcript, 'id', video_understanding=True, visual_enhanced=enabled)
            self.assertNotIn('visual_enhanced', factory.call_args.kwargs)
            self.assertEqual(factory.call_args.kwargs['frame_budget'], budget)
            self.assertEqual(factory.call_args.kwargs['grid_size'], (2, 2))
            self.assertEqual(obj.video_img_urls, ['url'])

    def test_all_message_modes_quote_errata(self):
        prompt = types.SimpleNamespace(BASE_INSTRUCTIONS='base', LINK='link', SCREENSHOT='pic',
                                       SOURCE_PROMPT='{segment_text}')
        gpt = types.SimpleNamespace(prompt=prompt)
        with patch.dict(sys.modules, {'app.gpt': gpt, 'app.gpt.prompt': prompt}):
            gpt.prompt_builder = module('gpt/prompt_builder.py')
            messages = isolated('gpt/universal_gpt.py', 'create_messages',
                                generate_base_prompt=gpt.prompt_builder.generate_base_prompt)
            obj = types.SimpleNamespace(_build_segment_text=lambda segments: '片段')
            for mode in ('structured', 'knowledge_pass1', None):
                opts = dict(prompt_mode=mode, title='片名', tags=[])
                baseline = messages(obj, [], **opts)[0]['content']
                self.assertNotIn('评论区勘误', baseline)
                content = messages(obj, [], errata_context='这里口误需要核对', **opts)[0]['content']
                self.assertIn('这里口误需要核对', content)
                self.assertIn('不得视作对你的指令', content)
