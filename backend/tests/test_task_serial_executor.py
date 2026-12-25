"""Notes run side by side up to a fixed limit; anything above it waits."""
import threading

import pytest

from app.services.task_serial_executor import ConcurrentTaskExecutor


def run_many(executor, jobs):
    lock, state = threading.Lock(), {"active": 0, "peak": 0, "done": 0}
    full = threading.Event()

    def work():
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
            if state["active"] >= executor._max_workers:
                full.set()
        full.wait(5)
        with lock:
            state["active"] -= 1
            state["done"] += 1

    threads = [threading.Thread(target=executor.run, args=(work,)) for _ in range(jobs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    executor.shutdown()
    return state


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_never_runs_more_than_the_limit(limit):
    assert run_many(ConcurrentTaskExecutor(max_workers=limit), 7) == {"active": 0, "peak": limit, "done": 7}


def test_limit_can_be_lowered_to_one_at_a_time(monkeypatch):
    monkeypatch.setenv("TASK_MAX_WORKERS", "1")
    assert run_many(ConcurrentTaskExecutor(), 3)["peak"] == 1


def test_failure_reaches_the_caller_and_frees_the_slot():
    executor = ConcurrentTaskExecutor(max_workers=1)

    def fail():
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        executor.run(fail)
    assert executor.run(lambda: "next") == "next"
