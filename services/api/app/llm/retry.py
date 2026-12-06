"""令牌桶限流器、自适应降并发与指数退避重试。"""

import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

from app.llm.interfaces import ProviderRateLimitError, ProviderTransientError

T = TypeVar("T")


class TokenBucketRateLimiter:
    """基于 RPM（requests_per_minute）的异步令牌桶限流器。"""

    def __init__(self, requests_per_minute: int = 1200) -> None:
        self.rpm = max(1, requests_per_minute)
        self.rate_per_sec = self.rpm / 60.0
        self.capacity = max(1.0, min(float(self.rpm), self.rate_per_sec * 2.0))
        self.tokens = self.capacity
        self.updated_at = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                elapsed = max(0.0, now - self.updated_at)
                self.tokens = min(self.capacity, self.tokens + elapsed * self.rate_per_sec)
                self.updated_at = now
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return
                wait_sec = (1.0 - self.tokens) / self.rate_per_sec
            await asyncio.sleep(min(wait_sec, 1.0))


class AdaptiveConcurrency:
    """并发闸门：遇连续 429 自动减半，连续成功逐步恢复。"""

    def __init__(self, max_concurrency: int = 16, min_concurrency: int = 1) -> None:
        self.max_limit = max(1, max_concurrency)
        self.min_limit = max(1, min(min_concurrency, self.max_limit))
        self.current_limit = self.max_limit
        self._active = 0
        self._consecutive_429 = 0
        self._consecutive_ok = 0
        self._cond = asyncio.Condition()

    async def acquire(self) -> None:
        async with self._cond:
            while self._active >= self.current_limit:
                await self._cond.wait()
            self._active += 1

    async def release(self) -> None:
        async with self._cond:
            self._active = max(0, self._active - 1)
            self._cond.notify_all()

    async def record_rate_limit(self) -> None:
        async with self._cond:
            self._consecutive_ok = 0
            self._consecutive_429 += 1
            if self._consecutive_429 >= 2 and self.current_limit > self.min_limit:
                self.current_limit = max(self.min_limit, self.current_limit // 2)
                self._consecutive_429 = 0

    async def record_success(self) -> None:
        async with self._cond:
            self._consecutive_429 = 0
            self._consecutive_ok += 1
            if self._consecutive_ok >= 10 and self.current_limit < self.max_limit:
                self.current_limit = min(self.max_limit, self.current_limit + 1)
                self._consecutive_ok = 0
                self._cond.notify_all()


async def run_with_retry[T](
    fn: Callable[[], Awaitable[T]],
    *,
    delays: tuple[float, ...] = (1.0, 4.0, 9.0),
    jitter: float = 0.2,
    on_rate_limit: Callable[[], Awaitable[None]] | None = None,
) -> tuple[T, int]:
    """执行异步调用，遇 429 或瞬态错误指数退避重试，返回 (结果, 尝试次数)。"""
    max_attempts = len(delays) + 1
    last_exc: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            res = await fn()
            return res, attempt
        except ProviderRateLimitError as exc:
            last_exc = exc
            if on_rate_limit is not None:
                await on_rate_limit()
        except ProviderTransientError as exc:
            last_exc = exc

        if attempt < max_attempts:
            base = delays[attempt - 1]
            factor = 1.0 + random.uniform(-jitter, jitter)
            await asyncio.sleep(max(0.01, base * factor))

    assert last_exc is not None
    raise last_exc
