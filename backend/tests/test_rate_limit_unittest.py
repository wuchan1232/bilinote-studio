"""Provider rate limiter: budgets, 429 waits and daily-limit stops, without network."""

import importlib.util
import os
from pathlib import Path
import threading
import time
import types
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('rate_limit_under_test', ROOT / 'app/utils/rate_limit.py')
rl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rl)


class FakeClock:
    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class RateLimited(Exception):
    status_code = 429

    def __init__(self, message='Error code: 429 - rate_limit_exceeded', headers=None):
        super().__init__(message)
        self.response = types.SimpleNamespace(headers=headers or {})


def limiter(policy, clock):
    return rl.ProviderRateLimiter(policy, clock=clock, sleep=clock.sleep)


class ParsingTests(unittest.TestCase):
    def test_parse_duration_formats(self):
        cases = {'2': 2.0, '7.66s': 7.66, '2m59.56s': 179.56, '1h2m': 3720.0, '250ms': 0.25, '': None,
                 'soon': None, None: None}
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                value = rl.parse_duration(raw)
                if expected is None:
                    self.assertIsNone(value)
                else:
                    self.assertAlmostEqual(value, expected)

    def test_retry_after_prefers_header_then_message(self):
        self.assertEqual(rl.retry_after_seconds(RateLimited(headers={'Retry-After': '3'})), 3.0)
        self.assertAlmostEqual(rl.retry_after_seconds(RateLimited(headers={'retry-after-ms': '1500'})), 1.5)
        self.assertAlmostEqual(rl.retry_after_seconds(RateLimited('… Please try again in 9.6s.')), 9.6)
        self.assertAlmostEqual(rl.retry_after_seconds(RateLimited('Please try again in 1m2.5s.')), 62.5)
        # The daily request window is no hint for a per-minute retry.
        self.assertIsNone(rl.retry_after_seconds(RateLimited(headers={'x-ratelimit-reset-requests': '20h'})))

    def test_classifies_rate_limit_quota_and_daily_errors(self):
        self.assertTrue(rl.is_rate_limit_error(RateLimited()))
        self.assertTrue(rl.is_rate_limit_error(Exception('Error code: 429 rate limit reached')))
        self.assertFalse(rl.is_rate_limit_error(RateLimited('insufficient_quota')))
        self.assertFalse(rl.is_rate_limit_error(ValueError('Error code: 500')))
        self.assertTrue(rl.is_daily_limit(RateLimited('on tokens per day (TPD): Limit 200000')))
        self.assertFalse(rl.is_daily_limit(RateLimited('on tokens per minute (TPM): Limit 8000')))

    def test_token_estimate_is_conservative_for_chinese(self):
        self.assertGreaterEqual(rl.estimate_tokens('中' * 1000), 1000)
        self.assertLess(rl.estimate_tokens('a' * 1000), 400)
        messages = [{'role': 'user', 'content': [{'type': 'text', 'text': '中' * 100},
                                                  {'type': 'image_url', 'image_url': {'url': 'x'}}]}]
        self.assertGreater(rl.estimate_message_tokens(messages), 900)


class PolicyTests(unittest.TestCase):
    def test_groq_endpoint_detection(self):
        self.assertTrue(rl.is_groq_endpoint('https://api.groq.com/openai/v1'))
        self.assertFalse(rl.is_groq_endpoint('https://api.groq.com.evil.example/v1'))
        self.assertFalse(rl.is_groq_endpoint('https://api.openai.com/v1'))
        self.assertFalse(rl.is_groq_endpoint(None))

    def test_free_tier_defaults_and_overrides(self):
        with patch.dict(os.environ, {}, clear=False):
            for key in ('GROQ_TIER', 'GROQ_RPM', 'GROQ_TPM', 'GROQ_ASH'):
                os.environ.pop(key, None)
            chat = rl.groq_policy('chat')
            audio = rl.groq_policy('audio')
        self.assertEqual((chat.requests_per_minute, chat.tokens_per_minute, chat.concurrency), (30, 8000, 1))
        self.assertEqual(chat.max_request_tokens, 7200)
        self.assertEqual((audio.requests_per_minute, audio.audio_seconds_per_hour, audio.tokens_per_minute), (20, 7200, None))
        with patch.dict(os.environ, {'GROQ_TPM': '12000', 'GROQ_RPM': 'oops'}):
            custom = rl.groq_policy('chat')
        self.assertEqual((custom.tokens_per_minute, custom.requests_per_minute), (12000, 30))

    def test_paid_tier_runs_in_parallel_without_upfront_budget(self):
        with patch.dict(os.environ, {'GROQ_TIER': 'paid'}):
            policy = rl.groq_policy('chat')
        self.assertIsNone(policy.concurrency)
        self.assertIsNone(policy.tokens_per_minute)
        self.assertIsNone(policy.max_request_tokens)

    def test_registry_shares_one_limiter_per_model(self):
        rl.reset_rate_limiters()
        policy = rl.RateLimitPolicy(name='t', requests_per_minute=1)
        first = rl.get_rate_limiter('groq-chat', 'm', policy)
        self.assertIs(first, rl.get_rate_limiter('groq-chat', 'm', policy))
        self.assertIsNot(first, rl.get_rate_limiter('groq-chat', 'other', policy))
        self.assertIsNot(first, rl.get_rate_limiter('groq-chat', 'm', rl.RateLimitPolicy(name='t', requests_per_minute=2)))


class LimiterTests(unittest.TestCase):
    def test_requests_per_minute_window_queues_the_next_call(self):
        clock = FakeClock()
        waits = []
        lim = limiter(rl.RateLimitPolicy(name='t', requests_per_minute=2), clock)
        for _ in range(3):
            lim.call(lambda: 'ok', notify=lambda seconds, reason: waits.append(seconds))
        self.assertAlmostEqual(sum(clock.slept), 60.0)
        self.assertEqual(waits, [60.0, 0.0])

    def test_tokens_per_minute_budget(self):
        clock = FakeClock()
        lim = limiter(rl.RateLimitPolicy(name='t', tokens_per_minute=1000, headroom=1.0), clock)
        lim.call(lambda: None, tokens=700)
        clock.now += 10
        lim.call(lambda: None, tokens=600)  # must wait for the first 700 to leave the window
        self.assertAlmostEqual(sum(clock.slept), 50.0)

    def test_audio_seconds_per_hour_budget(self):
        clock = FakeClock()
        lim = limiter(rl.RateLimitPolicy(name='t', audio_seconds_per_hour=7200, max_single_wait=4000), clock)
        lim.call(lambda: None, audio_seconds=6000)
        lim.call(lambda: None, audio_seconds=1000)  # 7000 > 0.9 * 7200
        self.assertAlmostEqual(sum(clock.slept), 3600.0)

    def test_429_waits_for_retry_after_then_succeeds(self):
        clock = FakeClock()
        calls = []

        def flaky():
            calls.append(clock.now)
            if len(calls) == 1:
                raise RateLimited(headers={'retry-after': '4'})
            return 'done'

        lim = limiter(rl.RateLimitPolicy(name='t'), clock)
        self.assertEqual(lim.call(flaky), 'done')
        self.assertEqual(len(calls), 2)
        self.assertAlmostEqual(calls[1] - calls[0], 4.0)

    def test_cooldown_from_one_caller_applies_to_the_next(self):
        clock = FakeClock()
        lim = limiter(rl.RateLimitPolicy(name='t', max_rate_retries=0), clock)
        with self.assertRaises(rl.RateLimitExhausted):
            lim.call(lambda: (_ for _ in ()).throw(RateLimited(headers={'retry-after': '5'})))
        lim.call(lambda: None)  # a different job still honours the server's wait
        self.assertAlmostEqual(sum(clock.slept), 5.0)

    def test_daily_limit_and_long_waits_stop_without_sleeping(self):
        clock = FakeClock()
        for error in (RateLimited('Rate limit reached on requests per day (RPD). Please try again in 7m'),
                      RateLimited(headers={'retry-after': '900'})):
            with self.subTest(error=str(error)):
                lim = limiter(rl.RateLimitPolicy(name='t', max_single_wait=120), clock)
                calls = []

                def fail():
                    calls.append(1)
                    raise error

                with self.assertRaises(rl.RateLimitExhausted) as caught:
                    lim.call(fail)
                self.assertEqual(len(calls), 1)
                self.assertTrue(caught.exception.rate_limit_exhausted)
                self.assertIn('已完成的分段已保存', str(caught.exception))
                # Other jobs on the same model now stop before sending anything.
                with self.assertRaises(rl.RateLimitExhausted):
                    lim.call(lambda: self.fail('must not run'))
        self.assertEqual(clock.slept, [])

    def test_repeated_429_gives_up_after_retry_budget(self):
        clock = FakeClock()
        lim = limiter(rl.RateLimitPolicy(name='t', max_rate_retries=2), clock)
        calls = []

        def always():
            calls.append(1)
            raise RateLimited(headers={'retry-after': '1'})

        with self.assertRaisesRegex(rl.RateLimitExhausted, '连续 3 次限流'):
            lim.call(always)
        self.assertEqual(len(calls), 3)

    def test_other_errors_propagate_unchanged(self):
        lim = limiter(rl.RateLimitPolicy(name='t'), FakeClock())
        with self.assertRaises(ConnectionError):
            lim.call(lambda: (_ for _ in ()).throw(ConnectionError('down')))

    def test_cancel_interrupts_a_wait(self):
        class Cancelled(Exception):
            cancelled = True

        clock = FakeClock()
        lim = limiter(rl.RateLimitPolicy(name='t', requests_per_minute=1), clock)
        lim.call(lambda: None)

        def check():
            if clock.slept:
                raise Cancelled()

        with self.assertRaises(Cancelled):
            lim.call(lambda: self.fail('must not run'), cancel_check=check)
        self.assertLess(sum(clock.slept), 1.0)

    def test_free_tier_calls_never_overlap_across_threads(self):
        lim = rl.ProviderRateLimiter(rl.RateLimitPolicy(name='t', concurrency=1))
        active, peak = [0], [0]
        guard = threading.Lock()

        def work():
            with guard:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.02)
            with guard:
                active[0] -= 1

        threads = [threading.Thread(target=lambda: lim.call(work)) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
        self.assertEqual(peak[0], 1)

    def test_unbounded_policy_allows_parallel_calls(self):
        lim = rl.ProviderRateLimiter(rl.RateLimitPolicy(name='t', concurrency=None))
        barrier = threading.Barrier(3, timeout=2)
        threads = [threading.Thread(target=lambda: lim.call(barrier.wait)) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
        self.assertFalse(barrier.broken)

    def test_wait_message(self):
        self.assertEqual(rl.wait_message(23, 'Groq 限流'), 'Groq 限流，约 23 秒后继续')
        self.assertEqual(rl.wait_message(150, '按免费额度排队'), '按免费额度排队，约 2 分 30 秒后继续')
        self.assertEqual(rl.wait_message(0, 'x'), '等待结束，继续处理')


if __name__ == '__main__':
    unittest.main()
