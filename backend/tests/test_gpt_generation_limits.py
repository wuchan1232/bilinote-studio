"""Offline clients exercise actual chunk planning, checkpoints and gateway errors."""
import importlib.util
import json
import pathlib
import tempfile
import types
import unittest
try:
    from .test_universal_gpt_content_format import _load_universal_gpt_class
except ImportError:
    from test_universal_gpt_content_format import _load_universal_gpt_class

UniversalGPT = _load_universal_gpt_class()
ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('limits_request_chunker', ROOT / 'app/gpt/request_chunker.py')
chunker_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chunker_module)
RequestChunker = chunker_module.RequestChunker
UniversalGPT.summarize.__globals__['RequestChunker'] = RequestChunker
UniversalGPT.create_messages.__globals__['generate_base_prompt'] = lambda **kwargs: kwargs.get('segment_text', '')

_go_spec = importlib.util.spec_from_file_location('limits_generation_options', ROOT / 'app/models/generation_options.py')
_GEN_OPTS_MOD = importlib.util.module_from_spec(_go_spec)
_go_spec.loader.exec_module(_GEN_OPTS_MOD)
_rl_spec = importlib.util.spec_from_file_location('limits_rate_limit', ROOT / 'app/utils/rate_limit.py')
_RATE_LIMIT_MOD = importlib.util.module_from_spec(_rl_spec)
_rl_spec.loader.exec_module(_RATE_LIMIT_MOD)


def segment(start, end, text):
    return types.SimpleNamespace(start=start, end=end, text=text)


def reply(text, reason='stop'):
    return types.SimpleNamespace(choices=[types.SimpleNamespace(finish_reason=reason,
        message=types.SimpleNamespace(content=text, refusal=None))])


def source(segments, images=(), ranges=None):
    return types.SimpleNamespace(screenshot=bool(images), link=True, segment=segments,
        video_img_urls=list(images), video_image_ranges=ranges, checkpoint_key='offline',
        title='fixture', tags=[], _format=['link'], style='tutorial', extras='', frame_evidence=[])


class GenerationLimitsTests(unittest.TestCase):
    @staticmethod
    def status_error(status, headers=None):
        error = RuntimeError('offline upstream failure')
        error.response = types.SimpleNamespace(status_code=status, headers=headers or {})
        return error

    def test_c1_note_503_caps_and_backoff(self):
        from unittest.mock import Mock, patch
        import sys as _sys
        with tempfile.TemporaryDirectory() as directory:
            ns = UniversalGPT._chat_completion_create.__globals__
            error = self.status_error(503)
            gpt, calls = self.make_gpt(directory, [error, error, reply('ok')])
            with patch.dict(_sys.modules, {'app.models.generation_options': _GEN_OPTS_MOD, 'app.utils.rate_limit': _RATE_LIMIT_MOD}):
                gpt.configure_generation({}, enable_503_retry_default=True)
                gpt.rate_limit_notifier = Mock()
                with patch.object(ns['time'], 'sleep') as sleep, patch.object(ns['random'], 'uniform', return_value=0.25):
                    gpt._chat_completion_create([])
                self.assertEqual(len(calls), 3)
                self.assertEqual([c.args[0] for c in gpt.rate_limit_notifier.call_args_list], [2.25, 5.25])
                self.assertLessEqual(max(c.args[0] for c in sleep.call_args_list), 0.1)
                self.assertAlmostEqual(sum(c.args[0] for c in sleep.call_args_list), 7.5)
                gpt, calls = self.make_gpt(directory, [error] * 4)
                gpt.configure_generation({}, enable_503_retry_default=True)
                with patch.object(ns['time'], 'sleep'), self.assertRaises(RuntimeError):
                    gpt._chat_completion_create([])
                self.assertEqual(len(calls), 3)

    def test_c2_retry_after_seconds_and_http_date(self):
        from unittest.mock import patch
        import sys as _sys
        from email.utils import formatdate
        retry_after_seconds = _RATE_LIMIT_MOD.retry_after_seconds
        ns = UniversalGPT._chat_completion_create.__globals__
        with tempfile.TemporaryDirectory() as directory, patch.object(ns['time'], 'time', return_value=1000), patch.dict(_sys.modules, {'app.models.generation_options': _GEN_OPTS_MOD, 'app.utils.rate_limit': _RATE_LIMIT_MOD}):
            for header, delay in [('9', 9), (formatdate(1010, usegmt=True), 10)]:
                error = self.status_error(503, {'Retry-After': header})
                self.assertEqual(retry_after_seconds(error), delay)
                gpt, calls = self.make_gpt(directory, [error, reply('ok')])
                gpt.configure_generation({}, enable_503_retry_default=True)
                with patch.object(ns['time'], 'sleep') as sleep:
                    gpt._chat_completion_create([])
                self.assertEqual(len(calls), 2)
                self.assertAlmostEqual(sum(c.args[0] for c in sleep.call_args_list), delay)
            error = self.status_error(503, {'Retry-After': formatdate(1061, usegmt=True)})
            gpt, calls = self.make_gpt(directory, [error])
            gpt.configure_generation({}, enable_503_retry_default=True)
            with patch.object(ns['time'], 'sleep') as sleep, self.assertRaises(RuntimeError):
                gpt._chat_completion_create([])
            sleep.assert_not_called()
            self.assertEqual(len(calls), 1)

    def test_c3_cancel_and_budget_stop_before_replay(self):
        from unittest.mock import Mock, patch
        import sys as _sys
        ns = UniversalGPT._chat_completion_create.__globals__
        with tempfile.TemporaryDirectory() as directory, patch.dict(_sys.modules, {'app.models.generation_options': _GEN_OPTS_MOD, 'app.utils.rate_limit': _RATE_LIMIT_MOD}):
            err = self.status_error(503)
            gpt, calls = self.make_gpt(directory, [err])
            gpt.configure_generation({'max_requests': 1}, enable_503_retry_default=True)
            with patch.object(ns['time'], 'sleep') as sleep, self.assertRaises(RuntimeError):
                gpt._chat_completion_create([])
            sleep.assert_not_called()
            self.assertEqual(len(calls), 1)
            gpt.configure_generation({}, enable_503_retry_default=True)
            calls.clear()
            gpt.generation_cancel_check = Mock(side_effect=[None, None, InterruptedError('stopped')])
            with patch.object(ns['time'], 'sleep') as sleep, self.assertRaises(InterruptedError):
                gpt._chat_completion_create([])
            sleep.assert_called_once_with(0.1)
            self.assertEqual(len(calls), 1)

    def test_c4_other_errors_history_and_other_consumers(self):
        from unittest.mock import patch
        import sys as _sys
        ns = UniversalGPT._chat_completion_create.__globals__
        with tempfile.TemporaryDirectory() as directory, patch.dict(_sys.modules, {'app.models.generation_options': _GEN_OPTS_MOD, 'app.utils.rate_limit': _RATE_LIMIT_MOD}):
            for error in [self.status_error(n) for n in (401, 429, 500, 502, 504)] + [TimeoutError('timeout'), RuntimeError('service unavailable')]:
                gpt, calls = self.make_gpt(directory, [error])
                gpt.configure_generation({}, enable_503_retry_default=True)
                with self.assertRaises(RuntimeError if isinstance(error, RuntimeError) else TimeoutError):
                    gpt._chat_completion_create([])
                self.assertEqual(len(calls), 1)
            for note, options, count in [
                (False, {'service_unavailable_retry_attempts': 3}, 1),
                (True, {'retry_attempts': 1}, 1),
                (True, {'retry_attempts': 2}, 2),
                (True, {'retry_attempts': 2, 'service_unavailable_retry_attempts': None}, 2),
                (True, {'retry_attempts': 1, 'service_unavailable_retry_attempts': 2}, 2),
                (True, {'retry_attempts': 3, 'service_unavailable_retry_attempts': 1}, 1),
                (True, {'service_unavailable_retry_attempts': 3, 'max_requests': 2}, 2),
            ]:
                gpt, calls = self.make_gpt(directory, [self.status_error(503)] * count)
                gpt.configure_generation(options, enable_503_retry_default=note)
                with patch.object(ns['time'], 'sleep'), self.assertRaises(RuntimeError):
                    gpt._chat_completion_create([])
                self.assertEqual(len(calls), count)

    def test_c5_retry_options_do_not_change_source_signature(self):
        import sys as _sys
        with tempfile.TemporaryDirectory() as directory, patch.dict(_sys.modules, {'app.models.generation_options': _GEN_OPTS_MOD, 'app.utils.rate_limit': _RATE_LIMIT_MOD}) if False else tempfile.TemporaryDirectory():
            pass
        from unittest.mock import patch as _patch
        with tempfile.TemporaryDirectory() as directory, _patch.dict(_sys.modules, {'app.models.generation_options': _GEN_OPTS_MOD, 'app.utils.rate_limit': _RATE_LIMIT_MOD}):
            gpt, _ = self.make_gpt(directory, [])
            item = source([segment(0, 1, 'fixture')])
            gpt.configure_generation({})
            first = gpt._build_source_signature(item)
            gpt.configure_generation({'retry_attempts': 2, 'max_requests': 7,
                                      'service_unavailable_retry_attempts': 1}, enable_503_retry_default=True)
            self.assertEqual(gpt._build_source_signature(item), first)

    def test_same_model_from_different_provider_cannot_reuse_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            gpt, _ = self.make_gpt(directory, [])
            item = source([segment(0, 1, '字幕')])
            gpt.backend_identity = 'provider-a|https://one.invalid/v1'
            first = gpt._build_source_signature(item)
            gpt._save_checkpoint('offline', first, ['供应商A正文'], 'summarize')
            self.assertIsNotNone(gpt._load_checkpoint('offline', first))
            gpt.backend_identity = 'provider-b|https://two.invalid/v1'
            second = gpt._build_source_signature(item)
            self.assertNotEqual(first, second)
            self.assertIsNone(gpt._load_checkpoint('offline', second))

    def make_gpt(self, directory, answers):
        calls = []
        def create(**kwargs):
            calls.append(kwargs['messages'])
            result = answers(len(calls), kwargs['messages']) if callable(answers) else answers[len(calls) - 1]
            if isinstance(result, Exception):
                raise result
            return result
        client = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create)))
        gpt = UniversalGPT(client, 'offline')
        gpt.checkpoint_dir = pathlib.Path(directory)
        gpt._max_retry_attempts, gpt._retry_base_backoff = 3, 0
        return gpt, calls

    def test_6256_seconds_and_34244_chars_split_despite_45mib_budget(self):
        # Equivalent counts/duration to the incident; no real media or network.
        count, duration = 3054, 6256.4
        texts = ['字' * 11 for _ in range(count)]
        texts[-1] += '字' * (34244 - sum(map(len, texts)))
        segments = [segment(i * duration / count, (i + 1) * duration / count, text)
                    for i, text in enumerate(texts)]
        ranges = [{'start': i * duration / 30, 'end': (i + 1) * duration / 30} for i in range(30)]
        images = [f'grid-{i}' for i in range(30)]
        builder = lambda batch, pictures, **kwargs: [{'role': 'user', 'content': ''.join(s.text for s in batch) + ''.join(pictures)}]
        chunks = RequestChunker(builder, 45 * 1024 * 1024, None, 8000, 600).chunk(segments, images, video_image_ranges=ranges)
        self.assertEqual(len(chunks), 11)
        self.assertEqual(''.join(s.text for c in chunks for s in c.segments), ''.join(texts))
        self.assertEqual(set(img for c in chunks for img in c.image_urls), set(images))
        for chunk in chunks:
            self.assertLessEqual(sum(len(s.text) for s in chunk.segments), 8000)
            self.assertLessEqual(max(s.end for s in chunk.segments) - min(s.start for s in chunk.segments), 600)
            for img, bounds in zip(chunk.image_urls, chunk.video_image_ranges):
                self.assertEqual(bounds, ranges[images.index(img)])
                self.assertTrue(any(RequestChunker._overlaps(s.start, s.end, bounds) for s in chunk.segments))

    def test_single_long_subtitle_preserves_time_when_text_is_split(self):
        builder = lambda batch, pictures, **kwargs: [{'role': 'user', 'content': ''.join(s.text for s in batch)}]
        chunks = RequestChunker(builder, 100000, None, 4, 600).chunk([segment(0, 2000, 'abcdefghij')],
            ['grid'], video_image_ranges=[{'start': 900, 'end': 1100}])
        self.assertEqual(''.join(s.text for c in chunks for s in c.segments), 'abcdefghij')
        self.assertTrue(all(s.start == 0 and s.end == 2000 for c in chunks for s in c.segments))
        self.assertTrue(all(c.image_urls == ['grid'] for c in chunks))

    def test_length_is_split_once_and_only_complete_subresults_are_assembled(self):
        with tempfile.TemporaryDirectory() as directory:
            gpt, calls = self.make_gpt(directory, [reply('INCOMPLETE', 'length'), reply('完整A'), reply('完整B')])
            result = gpt.summarize(source([segment(0, 20, 'abcdefghijklmnop')], ['grid'], [{'start': 5, 'end': 10}]))
            self.assertEqual(len(calls), 3)
            self.assertIn('完整A', result)
            self.assertIn('完整B', result)
            self.assertNotIn('INCOMPLETE', result)
            self.assertTrue(all(len(m[0]['content']) == 2 for m in calls))
            saved = json.loads(gpt._checkpoint_path('offline').read_text(encoding='utf-8'))
            self.assertEqual(saved['phase'], 'done')

    def test_repeated_length_reaches_bounded_limit_without_saving_body(self):
        with tempfile.TemporaryDirectory() as directory:
            gpt, calls = self.make_gpt(directory, lambda *_: reply('INCOMPLETE', 'length'))
            with self.assertRaisesRegex(ValueError, '有界细分上限'):
                gpt.summarize(source([segment(0, 20, 'a' * 128)]))
            self.assertEqual(len(calls), 3)  # Fail on the first deepest branch.
            saved = json.loads(gpt._checkpoint_path('offline').read_text(encoding='utf-8'))
            self.assertEqual(saved['partials'], [])

    def test_adaptive_checkpoint_skips_truncated_parent_and_completed_child(self):
        with tempfile.TemporaryDirectory() as directory:
            src = source([segment(0, 20, 'a' * 16)])
            gpt, calls = self.make_gpt(directory, [reply('INCOMPLETE', 'length'), reply('complete-A'), Exception('terminal error')])
            with self.assertRaisesRegex(Exception, 'terminal error'):
                gpt.summarize(src)
            saved = json.loads(gpt._checkpoint_path('offline').read_text(encoding='utf-8'))
            self.assertEqual(saved['partials'], [])
            self.assertEqual(saved['chunk_progress']['root'], {'split': True})
            self.assertEqual(saved['chunk_progress']['root/0'], {'text': 'complete-A'})
            resumed, resumed_calls = self.make_gpt(directory, [reply('complete-B')])
            result = resumed.summarize(src)
            self.assertIn('complete-A', result)
            self.assertIn('complete-B', result)
            self.assertEqual(len(resumed_calls), 1)
            self.assertEqual(len(calls), 3)

    def test_adaptive_total_budget_stops_before_another_call(self):
        with tempfile.TemporaryDirectory() as directory:
            gpt, calls = self.make_gpt(directory, [])
            chunk = chunker_module.ChunkPayload([segment(0, 20, 'a' * 16)], [])
            builder = lambda batch, images, **kwargs: gpt.create_messages(batch, video_img_urls=images, **kwargs)
            with self.assertRaisesRegex(ValueError, '15个生成请求'):
                gpt._summarize_chunk(chunk, source(chunk.segments), builder, budget={'remaining': 0})
            self.assertEqual(calls, [])

    def test_real_wrapped_413_is_not_retried_and_diagnostics_are_private(self):
        error = Exception("Error code: 413 - {'error': {'message': 'openai_error', 'type': 'bad_response_status_code', 'param': '', 'code': 'bad_response_status_code'}}")
        with tempfile.TemporaryDirectory() as directory:
            gpt, calls = self.make_gpt(directory, [error])
            with self.assertRaisesRegex(ValueError, 'HTTP 413') as caught:
                gpt.summarize(source([segment(0, 1, 'SECRET_SUBTITLE')], ['SECRET_IMAGE'], [{'start': 0, 'end': 1}]))
            self.assertEqual(len(calls), 1)
            self.assertIn('messages_json_bytes=', str(caught.exception))
            self.assertIn('image_count=1', str(caught.exception))
            self.assertNotIn('SECRET_', str(caught.exception))
            self.assertFalse(UniversalGPT._is_retryable_error(error))
            status_error = Exception('bad_response_status_code')
            status_error.status_code = 413
            self.assertFalse(UniversalGPT._is_retryable_error(status_error))
            self.assertTrue(UniversalGPT._is_retryable_error(Exception('Error code: 524 - bad_response_status_code')))
            self.assertFalse(UniversalGPT._is_retryable_error(Exception('bad_response_status_code')))

    def test_merge_checkpoint_resumes_merge_without_regenerating_source(self):
        with tempfile.TemporaryDirectory() as directory:
            gpt, calls = self.make_gpt(directory, [reply('已合并')])
            src = source([segment(0, 1, 'SOURCE_MUST_NOT_BE_SENT')])
            signature = gpt._build_source_signature(src)
            gpt._save_checkpoint('offline', signature, ['complete-A', 'complete-B'], 'merge')
            self.assertEqual(gpt.summarize(src), '已合并')
            self.assertEqual(len(calls), 1)
            self.assertNotIn('SOURCE_MUST_NOT_BE_SENT', str(calls))
            self.assertIn('complete-A', str(calls))
            saved = json.loads(gpt._checkpoint_path('offline').read_text(encoding='utf-8'))
            self.assertEqual(saved['phase'], 'done')

    def test_summarize_checkpoint_skips_only_completed_source_chunks(self):
        with tempfile.TemporaryDirectory() as directory:
            gpt, calls = self.make_gpt(directory, [reply('complete-B'), reply('merged')])
            gpt.max_chunk_text_chars = 4
            src = source([segment(0, 1, 'AAAA'), segment(1, 2, 'BBBB')])
            gpt._save_checkpoint('offline', gpt._build_source_signature(src), ['complete-A'], 'summarize')
            self.assertEqual(gpt.summarize(src), 'merged')
            self.assertEqual(len(calls), 2)
            self.assertNotIn('AAAA', str(calls))
            self.assertIn('BBBB', str(calls[0]))

    def test_merge_failure_retains_successful_earlier_merge_group(self):
        with tempfile.TemporaryDirectory() as directory:
            gpt, calls = self.make_gpt(directory, [reply('complete-AB'), Exception('terminal error')])
            original_size = gpt._estimate_messages_bytes
            gpt._estimate_messages_bytes = lambda messages: 3 if messages[0]['content'].count('\n\n---\n\n') < 2 else 1000
            gpt.max_request_bytes = 100
            with self.assertRaisesRegex(Exception, 'terminal error'):
                gpt._merge_partials(['A', 'B', 'C', 'D'], 'offline', 'sig')
            saved = json.loads(gpt._checkpoint_path('offline').read_text(encoding='utf-8'))
            self.assertEqual(saved['partials'], ['complete-AB', 'C', 'D'])
            self.assertEqual(saved['phase'], 'merge')
            self.assertEqual(len(calls), 2)
            gpt._estimate_messages_bytes = original_size

    def test_singleton_merge_groups_and_long_merge_do_not_call_model(self):
        with tempfile.TemporaryDirectory() as directory:
            gpt, calls = self.make_gpt(directory, [])
            gpt._estimate_messages_bytes = lambda messages: 3 if '\n\n---\n\n' not in messages[0]['content'] else 1000
            gpt.max_request_bytes = 100
            result = gpt._merge_partials(['complete-A', 'complete-B'], None, None)
            self.assertEqual(result, '## 来源分段 1\n\ncomplete-A\n\n---\n\n## 来源分段 2\n\ncomplete-B')
            gpt.max_merge_text_chars = 10
            self.assertIn('complete-A', gpt._merge_partials(['complete-A', 'complete-B'], None, None))
            self.assertEqual(calls, [])

    def test_request_chunker_max_images_splits_dense_visual_streams_without_dropping_images(self):
        segments = [segment(i * 60, (i + 1) * 60, '字' * 100) for i in range(20)]
        ranges = [{'start': i * 60, 'end': (i + 1) * 60} for i in range(20)]
        images = [f'grid-{i}' for i in range(20)]
        builder = lambda batch, pictures, **kwargs: [{'role': 'user', 'content': ''.join(s.text for s in batch) + ''.join(pictures)}]
        chunks = RequestChunker(builder, 45 * 1024 * 1024, None, 30000, 1800, max_images=8).chunk(
            segments, images, video_image_ranges=ranges
        )
        self.assertGreaterEqual(len(chunks), 3)
        self.assertTrue(all(len(c.image_urls) <= 8 for c in chunks))
        self.assertEqual(set(img for c in chunks for img in c.image_urls), set(images))

    def test_30min_28k_char_video_fits_single_default_chunk(self):
        segments = [segment(i * 10, (i + 1) * 10, '字' * 180) for i in range(156)]  # 26 min, 28,080 chars
        ranges = [{'start': i * 170, 'end': (i + 1) * 170} for i in range(9)]
        images = [f'grid-{i}' for i in range(9)]
        builder = lambda batch, pictures, **kwargs: [{'role': 'user', 'content': ''.join(s.text for s in batch) + ''.join(pictures)}]
        chunks = RequestChunker(builder, 45 * 1024 * 1024, None, 30000, 1800, max_images=16).chunk(
            segments, images, video_image_ranges=ranges
        )
        self.assertEqual(len(chunks), 1)
        self.assertEqual(len(chunks[0].image_urls), 9)

    def test_intermediate_step_downgrades_auto_reasoning_only_for_supported_models(self):
        with tempfile.TemporaryDirectory() as directory:
            recorded = []
            def create(**kwargs):
                recorded.append(kwargs.get('reasoning_effort'))
                return reply('ok')
            client = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create)))

            gpt_flash = UniversalGPT(client, 'deepseek-flash')
            gpt_flash.checkpoint_dir = pathlib.Path(directory)
            gpt_flash._intermediate_step = True
            gpt_flash._create_once([{'role': 'user', 'content': 'draft'}])
            gpt_flash._intermediate_step = False
            gpt_flash._create_once([{'role': 'user', 'content': 'final'}])

            gpt_gemini = UniversalGPT(client, 'gemini-3.8-flash')
            gpt_gemini.checkpoint_dir = pathlib.Path(directory)
            gpt_gemini._intermediate_step = True
            gpt_gemini._create_once([{'role': 'user', 'content': 'draft'}])

            gpt_legacy = UniversalGPT(client, 'gpt-4o')
            gpt_legacy.checkpoint_dir = pathlib.Path(directory)
            gpt_legacy._intermediate_step = True
            gpt_legacy._create_once([{'role': 'user', 'content': 'draft'}])

            self.assertEqual(recorded, ['low', None, 'low', None])

    def test_sdk_timeout_resolution_for_note_vs_legacy_and_env_clamp(self):
        import os
        import sys as _sys
        from unittest.mock import patch

        class FakeRecorder:
            def __init__(self):
                self.effective = None

            def set_effective(self, data):
                self.effective = data

        class TimeoutClient:
            def __init__(self):
                self.max_retries = 2
                self.timeout = 60.0
                self.calls = []

            def with_options(self, **kwargs):
                self.calls.append(kwargs)
                return self

        with tempfile.TemporaryDirectory() as directory, patch.dict(_sys.modules, {'app.models.generation_options': _GEN_OPTS_MOD}):
            clean_env = {k: v for k, v in os.environ.items() if k not in ('OPENAI_REQUEST_TIMEOUT_SECONDS', 'OPENAI_NOTE_TIMEOUT_SECONDS')}
            with patch.dict(os.environ, clean_env, clear=True):
                gpt_note, _ = self.make_gpt(directory, [])
                gpt_note.client = TimeoutClient()
                rec_note = FakeRecorder()
                gpt_note.configure_generation({}, rec_note, enable_503_retry_default=True)
                self.assertEqual(rec_note.effective['sdk_timeout_seconds'], 240.0)
                self.assertEqual(gpt_note.client.calls[-1], {'max_retries': 0, 'timeout': 240.0})

                gpt_legacy, _ = self.make_gpt(directory, [])
                gpt_legacy.client = TimeoutClient()
                rec_legacy = FakeRecorder()
                gpt_legacy.configure_generation({}, rec_legacy, enable_503_retry_default=False)
                self.assertEqual(rec_legacy.effective['sdk_timeout_seconds'], 120.0)
                self.assertEqual(gpt_legacy.client.calls[-1], {'max_retries': 0, 'timeout': 120.0})

            with patch.dict(os.environ, {**clean_env, 'OPENAI_REQUEST_TIMEOUT_SECONDS': '5'}, clear=True):
                gpt_low, _ = self.make_gpt(directory, [])
                gpt_low.client = TimeoutClient()
                rec_low = FakeRecorder()
                gpt_low.configure_generation({}, rec_low, enable_503_retry_default=True)
                self.assertEqual(rec_low.effective['sdk_timeout_seconds'], 10.0)

            with patch.dict(os.environ, {**clean_env, 'OPENAI_REQUEST_TIMEOUT_SECONDS': '9999'}, clear=True):
                gpt_high, _ = self.make_gpt(directory, [])
                gpt_high.client = TimeoutClient()
                rec_high = FakeRecorder()
                gpt_high.configure_generation({}, rec_high, enable_503_retry_default=False)
                self.assertEqual(rec_high.effective['sdk_timeout_seconds'], 600.0)

            # 全局变量优先于笔记专用变量；仅设笔记专用变量不影响非笔记路径
            with patch.dict(os.environ, {
                **clean_env,
                'OPENAI_REQUEST_TIMEOUT_SECONDS': '150',
                'OPENAI_NOTE_TIMEOUT_SECONDS': '300',
            }, clear=True):
                gpt_both_note, _ = self.make_gpt(directory, [])
                gpt_both_note.client = TimeoutClient()
                rec_both_note = FakeRecorder()
                gpt_both_note.configure_generation({}, rec_both_note, enable_503_retry_default=True)
                self.assertEqual(rec_both_note.effective['sdk_timeout_seconds'], 150.0)

                gpt_both_legacy, _ = self.make_gpt(directory, [])
                gpt_both_legacy.client = TimeoutClient()
                rec_both_legacy = FakeRecorder()
                gpt_both_legacy.configure_generation({}, rec_both_legacy, enable_503_retry_default=False)
                self.assertEqual(rec_both_legacy.effective['sdk_timeout_seconds'], 150.0)

            with patch.dict(os.environ, {**clean_env, 'OPENAI_NOTE_TIMEOUT_SECONDS': '320'}, clear=True):
                gpt_only_note, _ = self.make_gpt(directory, [])
                gpt_only_note.client = TimeoutClient()
                rec_only_note = FakeRecorder()
                gpt_only_note.configure_generation({}, rec_only_note, enable_503_retry_default=True)
                self.assertEqual(rec_only_note.effective['sdk_timeout_seconds'], 320.0)

                gpt_only_legacy, _ = self.make_gpt(directory, [])
                gpt_only_legacy.client = TimeoutClient()
                rec_only_legacy = FakeRecorder()
                gpt_only_legacy.configure_generation({}, rec_only_legacy, enable_503_retry_default=False)
                self.assertEqual(rec_only_legacy.effective['sdk_timeout_seconds'], 120.0)


if __name__ == '__main__':
    unittest.main()
