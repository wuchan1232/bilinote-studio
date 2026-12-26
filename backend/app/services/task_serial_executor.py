import os
from concurrent.futures import ThreadPoolExecutor, Future
from typing import Any, Callable

from app.utils.logger import get_logger

logger = get_logger(__name__)


class ConcurrentTaskExecutor:
    """使用线程池并发执行任务，替代原来的串行锁。"""

    def __init__(self, max_workers: int | None = None):
        self._max_workers = max_workers or int(os.getenv("TASK_MAX_WORKERS", "3"))
        self._pool = ThreadPoolExecutor(max_workers=self._max_workers)
        self._submitted: set[Future] = set()

    def run(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        future: Future = self._pool.submit(fn, *args, **kwargs)
        return future.result()

    def submit(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        """排队后立即返回；超出并发数的任务在队列里等，不占线程。"""
        def guarded() -> None:
            try:
                fn(*args, **kwargs)
            except Exception:
                logger.exception("后台任务异常退出")

        future = self._pool.submit(guarded)
        self._submitted.add(future)
        future.add_done_callback(self._submitted.discard)

    def cancel_waiting(self) -> None:
        """退出时放弃尚未开始的任务，否则解释器会等它们全部跑完。"""
        for future in list(self._submitted):
            future.cancel()

    def shutdown(self, wait: bool = True):
        self._pool.shutdown(wait=wait)


# 保持向后兼容的导出名
SerialTaskExecutor = ConcurrentTaskExecutor
task_serial_executor = ConcurrentTaskExecutor()
# 单篇提交的入口。它们要等上面的执行名额，不能用 FastAPI 的共享线程去等：
# 排队超过 40 篇时所有接口都会停止响应。多出的名额用于保存与索引，不影响下一篇开始。
note_submissions = ConcurrentTaskExecutor(max_workers=task_serial_executor._max_workers * 2)
