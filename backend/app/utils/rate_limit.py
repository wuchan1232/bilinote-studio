"""Per-provider rate limiting for metered online APIs (Groq first).

Groq's free plan limits each model separately by requests per minute, tokens per
minute and audio seconds per hour, and answers 429 with a ``retry-after`` header
once a window is full. Requests from every job share one account, so the budget
is tracked process-wide per (provider, model) and calls wait in turn instead of
failing the whole note.

Dependency-free on purpose: isolated tests load it without the desktop runtime.
"""

import logging
import math
import os
import re
import threading
import time
from email.utils import parsedate_to_datetime
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

WaitNotifier = Callable[[float, str], None]


class RateLimitExhausted(RuntimeError):
    """The provider asked for a wait longer than this run will sit through."""

    rate_limit_exhausted = True

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


@dataclass(frozen=True)
class RateLimitPolicy:
    name: str
    requests_per_minute: int | None = None
    tokens_per_minute: int | None = None
    audio_seconds_per_hour: float | None = None
    # 1 keeps free-tier calls strictly sequential across jobs; None means unbounded.
    concurrency: int | None = 1
    # Largest single wait (seconds) worth sitting through; longer means a daily cap.
    max_single_wait: float = 180.0
    # Rate-limit retries per logical call, separate from the user's retry setting.
    max_rate_retries: int = 6
    headroom: float = 0.9

    @property
    def max_request_tokens(self) -> int | None:
        """A single request larger than one minute's budget is always rejected."""
        if not self.tokens_per_minute:
            return None
        return int(self.tokens_per_minute * self.headroom)


GROQ_HOST = "api.groq.com"

# Groq free plan base limits (console.groq.com/docs/rate-limits, checked 2026-12).
# Per-account values can differ; GROQ_RPM / GROQ_TPM / GROQ_ASH override them.
_GROQ_FREE_AUDIO = dict(requests_per_minute=20, audio_seconds_per_hour=7200)
_GROQ_FREE_CHAT = dict(requests_per_minute=30, tokens_per_minute=8000)


def is_groq_endpoint(base_url: Optional[str]) -> bool:
    if not base_url:
        return False
    host = (urlsplit(str(base_url)).hostname or "").lower()
    return host == GROQ_HOST or host.endswith("." + GROQ_HOST)


def groq_tier() -> str:
    tier = (os.getenv("GROQ_TIER") or "free").strip().lower()
    return tier if tier in ("free", "paid") else "free"


def _env_number(name: str, default):
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning("忽略无效的 %s=%r，回退默认值 %s", name, raw, default)
        return default
    if not math.isfinite(value):
        logger.warning("忽略非有限数值 %s=%r，回退默认值 %s", name, raw, default)
        return default
    if value <= 0:
        return None
    return value


def groq_policy(kind: str) -> RateLimitPolicy:
    """kind is "audio" (transcription) or "chat" (note generation)."""
    if groq_tier() == "paid":
        # Paid limits are much higher and vary by account: run in parallel and
        # only honour the server's own 429 wait instead of budgeting up front.
        return RateLimitPolicy(name=f"groq-{kind}-paid", concurrency=None, max_single_wait=300.0)
    base = _GROQ_FREE_AUDIO if kind == "audio" else _GROQ_FREE_CHAT
    rpm = _env_number("GROQ_RPM", base.get("requests_per_minute"))
    tpm = _env_number("GROQ_TPM", base.get("tokens_per_minute")) if kind == "chat" else None
    ash = _env_number("GROQ_ASH", base.get("audio_seconds_per_hour")) if kind == "audio" else None
    return RateLimitPolicy(
        name=f"groq-{kind}-free",
        requests_per_minute=max(1, int(rpm)) if rpm is not None else None,
        tokens_per_minute=max(1, int(tpm)) if tpm is not None else None,
        audio_seconds_per_hour=ash,
        concurrency=1,
    )


# --------------------------------------------------------------------------- parsing

_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")


def parse_duration(value) -> float | None:
    """Parse ``2``, ``7.66s``, ``2m59.56s``, ``1h2m``, ``250ms`` into seconds."""
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    total, matched = 0.0, ""
    for number, unit in _DURATION_PART.findall(text):
        matched += number + unit
        total += float(number) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[unit]
    return total if matched and matched == text.replace(" ", "") else None


def _headers_of(exc) -> dict:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) or getattr(exc, "headers", None)
    if not headers:
        return {}
    try:
        return {str(key).lower(): value for key, value in dict(headers).items()}
    except Exception:
        return {}


def _status_of(exc):
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


_TRY_AGAIN = re.compile(r"try again in\s+([0-9hms.\s]+)", re.IGNORECASE)


def retry_after_seconds(exc) -> float | None:
    """The wait the server asked for: retry-after header, then the error text."""
    headers = _headers_of(exc)
    if "retry-after-ms" in headers:
        try:
            return max(0.0, float(headers["retry-after-ms"]) / 1000)
        except (TypeError, ValueError):
            pass
    # x-ratelimit-reset-requests is the daily window, so it is never a retry hint.
    for key in ("retry-after", "x-ratelimit-reset-tokens"):
        seconds = parse_duration(headers.get(key))
        if seconds is not None:
            return seconds
        if key == "retry-after" and headers.get(key):
            try:
                instant = parsedate_to_datetime(str(headers[key]))
                if instant.tzinfo is not None:
                    return max(0.0, instant.timestamp() - time.time())
            except (TypeError, ValueError, OverflowError, OSError):
                pass
    match = _TRY_AGAIN.search(str(exc))
    if match:
        return parse_duration(match.group(1).strip().rstrip("."))
    return None


def is_rate_limit_error(exc) -> bool:
    if _status_of(exc) == 429:
        return not is_quota_error(exc)
    raw = str(exc).lower()
    return ("error code: 429" in raw or "rate limit" in raw or "rate_limit_exceeded" in raw) \
        and not is_quota_error(exc)


def is_quota_error(exc) -> bool:
    """Billing exhaustion never recovers by waiting."""
    raw = str(exc).lower()
    return "insufficient_quota" in raw or "insufficient quota" in raw or "insufficient_user_quota" in raw


def is_daily_limit(exc) -> bool:
    raw = str(exc).lower()
    return any(token in raw for token in ("per day", "(rpd)", "(tpd)", "(asd)"))


_CJK = re.compile(r"[⺀-鿿가-힯豈-﫿＀-￯]")


def estimate_tokens(text: str) -> int:
    """Conservative token estimate without a tokenizer.

    CJK runs close to one token per character in current tokenizers; other text
    averages nearer four characters per token. Overestimating only means smaller
    chunks, while underestimating gets a request rejected outright.
    """
    if not text:
        return 0
    cjk = len(_CJK.findall(text))
    return int(cjk * 1.0 + (len(text) - cjk) * 0.3) + 1


def estimate_message_tokens(messages) -> int:
    total = 0
    for message in messages or []:
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, str):
            total += estimate_tokens(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    total += estimate_tokens(part.get("text", ""))
                elif isinstance(part, dict):
                    total += 800  # images are billed as tokens too; keep a margin
        total += 4
    return total


def _format_seconds(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    if seconds < 90:
        return f"{seconds} 秒"
    minutes, rest = divmod(seconds, 60)
    if minutes < 90:
        return f"{minutes} 分 {rest} 秒" if rest else f"{minutes} 分钟"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} 小时 {minutes} 分"


# --------------------------------------------------------------------------- limiter

class ProviderRateLimiter:
    """Sliding-window budget plus a shared cooldown for one (provider, model)."""

    def __init__(self, policy: RateLimitPolicy, *, clock=time.monotonic, sleep=time.sleep):
        self.policy = policy
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(policy.concurrency) if policy.concurrency else None
        self._requests: deque[float] = deque()
        self._tokens: deque[tuple[float, int]] = deque()
        self._audio: deque[tuple[float, float]] = deque()
        self._cooldown_until = 0.0

    # Exposed here so callers holding a limiter need no import of this module.
    estimate_message_tokens = staticmethod(estimate_message_tokens)

    def _prune(self, now: float) -> None:
        while self._requests and now - self._requests[0] >= 60:
            self._requests.popleft()
        while self._tokens and now - self._tokens[0][0] >= 60:
            self._tokens.popleft()
        while self._audio and now - self._audio[0][0] >= 3600:
            self._audio.popleft()

    def _delay_needed(self, now: float, tokens: int, audio_seconds: float) -> float:
        """Seconds until this request fits every window (0 if it fits now)."""
        self._prune(now)
        policy = self.policy
        delay = max(0.0, self._cooldown_until - now)
        if policy.requests_per_minute and len(self._requests) >= policy.requests_per_minute:
            index = len(self._requests) - policy.requests_per_minute
            delay = max(delay, 60 - (now - self._requests[index]))
        if policy.tokens_per_minute and tokens:
            budget = policy.max_request_tokens or policy.tokens_per_minute
            used = sum(count for _, count in self._tokens)
            if self._tokens and used + tokens > budget:
                running = used
                for stamp, count in self._tokens:
                    running -= count
                    if running + tokens <= budget:
                        delay = max(delay, 60 - (now - stamp))
                        break
        if policy.audio_seconds_per_hour and audio_seconds and self._audio:
            budget = policy.audio_seconds_per_hour * policy.headroom
            used = sum(amount for _, amount in self._audio)
            if used + audio_seconds > budget:
                running = used
                for stamp, amount in self._audio:
                    running -= amount
                    if running + audio_seconds <= budget:
                        delay = max(delay, 3600 - (now - stamp))
                        break
        return delay

    def _wait(self, seconds: float, reason: str, cancel_check, notify: Optional[WaitNotifier]) -> None:
        if seconds <= 0:
            return
        if notify:
            try:
                notify(seconds, reason)
            except Exception:
                logger.debug("rate-limit wait notifier failed", exc_info=True)
        logger.info("%s：等待 %.1f 秒 (%s)", self.policy.name, seconds, reason)
        deadline = self._clock() + seconds
        while True:
            if cancel_check:
                cancel_check()
            remaining = deadline - self._clock()
            if remaining <= 0:
                break
            self._sleep(min(0.5, remaining))
        if notify:
            try:
                notify(0.0, reason)  # clears the waiting message
            except Exception:
                logger.debug("rate-limit wait notifier failed", exc_info=True)

    def _reserve(self, tokens: int, audio_seconds: float, cancel_check, notify) -> None:
        while True:
            with self._lock:
                now = self._clock()
                delay = self._delay_needed(now, tokens, audio_seconds)
                if delay <= 0:
                    self._requests.append(now)
                    if tokens and self.policy.tokens_per_minute:
                        self._tokens.append((now, tokens))
                    if audio_seconds and self.policy.audio_seconds_per_hour:
                        self._audio.append((now, audio_seconds))
                    return
                limit_hit = "cooldown" if self._cooldown_until > now else "budget"
            if delay > self.policy.max_single_wait:
                raise RateLimitExhausted(
                    f"Groq 免费额度需要等待约 {_format_seconds(delay)} 才能继续；已完成的分段已保存，可稍后重试。",
                    retry_after=delay)
            self._wait(delay, "限流冷却" if limit_hit == "cooldown" else "按免费额度排队", cancel_check, notify)

    def _note_rejection(self, retry_after: float) -> None:
        with self._lock:
            self._cooldown_until = max(self._cooldown_until, self._clock() + retry_after)

    def call(self, fn: Callable[[], object], *, tokens: int = 0, audio_seconds: float = 0.0,
             cancel_check=None, notify: Optional[WaitNotifier] = None):
        """Run fn within the budget; on 429 wait as the server asks and run it again."""
        attempts = 0
        while True:
            if cancel_check:
                cancel_check()
            if self._slots:
                # Poll so a cancelled job never blocks behind another job's long wait.
                while not self._slots.acquire(timeout=0.5):
                    if cancel_check:
                        cancel_check()
            try:
                self._reserve(tokens, audio_seconds, cancel_check, notify)
                try:
                    return fn()
                except Exception as exc:
                    if not is_rate_limit_error(exc):
                        raise
                    attempts += 1
                    wait = retry_after_seconds(exc)
                    if wait is None:
                        wait = min(60.0, 5.0 * (2 ** (attempts - 1)))
                    wait = max(wait, 0.5)
                    # Recorded even when giving up, so other jobs stop hitting the wall too.
                    self._note_rejection(wait)
                    if is_daily_limit(exc) or wait > self.policy.max_single_wait:
                        raise RateLimitExhausted(
                            f"Groq 今日免费额度已用完，约 {_format_seconds(wait)} 后恢复；已完成的分段已保存，届时重试即可。"
                            if is_daily_limit(exc) else
                            f"Groq 要求等待约 {_format_seconds(wait)} 后再请求；已完成的分段已保存，可稍后重试。",
                            retry_after=wait) from exc
                    if attempts > self.policy.max_rate_retries:
                        raise RateLimitExhausted(
                            f"Groq 连续 {attempts} 次限流，已暂停；已完成的分段已保存，可稍后重试。",
                            retry_after=wait) from exc
            finally:
                if self._slots:
                    self._slots.release()
            # Wait outside the slot so other jobs see the same cooldown and queue.
            self._wait(wait, "Groq 限流", cancel_check, notify)


_registry: dict[tuple[str, str], ProviderRateLimiter] = {}
_registry_lock = threading.Lock()


def get_rate_limiter(provider: str, model: str, policy: RateLimitPolicy) -> ProviderRateLimiter:
    """One limiter per (provider, model) per process; a policy change rebuilds it."""
    key = (provider, model or "")
    with _registry_lock:
        limiter = _registry.get(key)
        if limiter is None or limiter.policy != policy:
            limiter = ProviderRateLimiter(policy)
            _registry[key] = limiter
        return limiter


def groq_limiter(kind: str, model: str) -> ProviderRateLimiter:
    return get_rate_limiter(f"groq-{kind}", model, groq_policy(kind))


def wait_message(seconds: float, reason: str) -> str:
    if seconds <= 0:
        return "等待结束，继续处理"
    return f"{reason}，约 {_format_seconds(seconds)}后继续"


def reset_rate_limiters() -> None:
    """Tests only."""
    with _registry_lock:
        _registry.clear()
