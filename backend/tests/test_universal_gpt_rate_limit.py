"""UniversalGPT on a rate-limited endpoint: 429 waits, budgets and chunk sizing."""

import importlib.util
import os
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

try:
    from .test_universal_gpt_content_format import UniversalGPT
except ImportError:
    from test_universal_gpt_content_format import UniversalGPT


ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('rate_limit_for_gpt', ROOT / 'app/utils/rate_limit.py')
rl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rl)


class RateLimited(Exception):
    status_code = 429

    def __init__(self, retry_after='3'):
        super().__init__('Error code: 429 - rate_limit_exceeded on tokens per minute (TPM)')
        self.response = types.SimpleNamespace(headers={'retry-after': retry_after})


def reply(text='正文'):
    return types.SimpleNamespace(usage=None, choices=[types.SimpleNamespace(
        finish_reason='stop', message=types.SimpleNamespace(content=text, refusal=None))])


class RateLimitedGPTTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.now = [0.0]
        self.slept = []

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now[0] += seconds

    def make_gpt(self, outcomes, policy=None):
        calls = []

        def create(**kwargs):
            calls.append(kwargs)
            outcome = outcomes[len(calls) - 1]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        client = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create)))
        with patch.dict(os.environ, {'NOTE_OUTPUT_DIR': self.folder.name}):
            gpt = UniversalGPT(client, model='openai/gpt-oss-120b')
        policy = policy or rl.RateLimitPolicy(name='groq-chat-free', requests_per_minute=30, tokens_per_minute=8000)
        gpt.rate_limiter = rl.ProviderRateLimiter(policy, clock=lambda: self.now[0], sleep=self.sleep)
        return gpt, calls

    def test_429_waits_and_retries_even_with_a_single_retry_attempt(self):
        gpt, calls = self.make_gpt([RateLimited('3'), reply('完成')])
        gpt._max_retry_attempts = 1  # the app's default: no generic retries
        waits = []
        gpt.rate_limit_notifier = lambda seconds, reason: waits.append(seconds)
        response = gpt._chat_completion_create([{'role': 'user', 'content': '总结这段字幕'}])
        self.assertEqual(response.choices[0].message.content, '完成')
        self.assertEqual(len(calls), 2)
        self.assertEqual(gpt._http_attempt_count, 2)  # waits still count toward the request ceiling
        self.assertAlmostEqual(sum(self.slept), 3.0)
        self.assertEqual(waits, [3.0, 0.0])

    def test_request_ceiling_still_applies_to_rate_limit_retries(self):
        gpt, calls = self.make_gpt([RateLimited('1'), reply()])
        gpt._max_http_attempts = 1
        with self.assertRaisesRegex(ValueError, '总 HTTP 请求上限'):
            gpt._chat_completion_create([{'role': 'user', 'content': 'x'}])
        self.assertEqual(len(calls), 1)

    def test_daily_limit_becomes_a_clear_error(self):
        daily = RateLimited('5400')
        daily.args = ('Rate limit reached on tokens per day (TPD). Please try again in 1h30m.',)
        gpt, calls = self.make_gpt([daily])
        with self.assertRaisesRegex(ValueError, '今日免费额度已用完'):
            gpt._chat_completion_create([{'role': 'user', 'content': 'x'}])
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.slept, [])

    def test_sends_one_request_at_a_time_within_the_token_window(self):
        gpt, calls = self.make_gpt([reply(), reply()])
        chunk = [{'role': 'user', 'content': '字' * 3000}]
        gpt._chat_completion_create(chunk)
        gpt._chat_completion_create(chunk)
        # 2 x (3000 + 2000 reserved output) exceeds 90% of 8000 TPM, so the second waits.
        self.assertGreater(sum(self.slept), 0)
        self.assertEqual(len(calls), 2)

    def test_request_size_marks_over_budget_prompts_as_too_large(self):
        gpt, _ = self.make_gpt([])
        small = [{'role': 'user', 'content': '字' * 1000}]
        large = [{'role': 'user', 'content': '字' * 6000}]
        self.assertEqual(gpt._request_size(small), gpt._estimate_messages_bytes(small))
        self.assertGreater(gpt._request_size(large), gpt.max_request_bytes)
        # English needs far fewer tokens per character, so the same length fits.
        english = [{'role': 'user', 'content': 'word ' * 1200}]
        self.assertEqual(gpt._request_size(english), gpt._estimate_messages_bytes(english))
        self.assertEqual(gpt._request_token_budget(), 7200 - 2000)

    def test_without_a_limiter_behaviour_is_unchanged(self):
        gpt, calls = self.make_gpt([reply()])
        gpt.rate_limiter = None
        large = [{'role': 'user', 'content': '字' * 6000}]
        self.assertEqual(gpt._request_size(large), gpt._estimate_messages_bytes(large))
        self.assertIsNone(gpt._request_token_budget())
        gpt._chat_completion_create(large)
        self.assertEqual(len(calls), 1)

    def test_paid_policy_does_not_budget_request_size(self):
        gpt, _ = self.make_gpt([], policy=rl.RateLimitPolicy(name='groq-chat-paid', concurrency=None))
        large = [{'role': 'user', 'content': '字' * 20000}]
        self.assertEqual(gpt._request_size(large), gpt._estimate_messages_bytes(large))

    def test_free_tier_splits_chinese_transcripts_by_tokens(self):
        chunker_spec = importlib.util.spec_from_file_location('chunker_for_gpt', ROOT / 'app/gpt/request_chunker.py')
        chunker_module = importlib.util.module_from_spec(chunker_spec)
        chunker_spec.loader.exec_module(chunker_module)
        segments = [types.SimpleNamespace(start=i * 10, end=i * 10 + 10, text='字' * 400) for i in range(20)]

        def builder(items, _images, **_kwargs):
            return [{'role': 'user', 'content': '提示词' * 100 + ''.join(item.text for item in items)}]

        gpt, _ = self.make_gpt([])
        limited_chunks = chunker_module.RequestChunker(
            builder, gpt.max_request_bytes, gpt._request_size, 8000, 100000).chunk(segments, [])
        gpt.rate_limiter = None
        plain_chunks = chunker_module.RequestChunker(
            builder, gpt.max_request_bytes, gpt._request_size, 8000, 100000).chunk(segments, [])
        self.assertEqual(len(plain_chunks), 1)  # 8000 characters fit the character limit
        self.assertGreaterEqual(len(limited_chunks), 2)
        self.assertEqual(sum(len(chunk.segments) for chunk in limited_chunks), 20)
        budget = 7200 - 2000
        for chunk in limited_chunks:
            self.assertLessEqual(rl.estimate_message_tokens(builder(chunk.segments, [])), budget)


if __name__ == '__main__':
    unittest.main()
