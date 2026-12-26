"""Notes run side by side up to a fixed limit; anything above it waits."""
from concurrent.futures import ThreadPoolExecutor
import sys
import threading
import time

import pytest

from app.services.task_serial_executor import ConcurrentTaskExecutor


def run_many(executor, jobs, limit):
    assert jobs > limit
    state = {"active": 0, "peak": 0, "done": 0}
    changed = threading.Condition()
    first_batch_full, release = threading.Event(), threading.Event()
    queued, errors = set(), []
    threads = []

    def work():
        with changed:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
            if state["active"] == limit:
                first_batch_full.set()
            changed.notify_all()
        try:
            if not release.wait(10):
                raise AssertionError("worker timed out waiting for release")
        finally:
            with changed:
                state["active"] -= 1
                state["done"] += 1
                changed.notify_all()

    def caller(index):
        # For surplus callers, observe a *real* admission boundary, not Thread.start().
        # Only this caller is profiled. A direct/unbounded run reaches work instead.
        def observe(frame, event, value):
            code = frame.f_code
            submitted = (event == "return" and code is ThreadPoolExecutor.submit.__code__
                         and value is not None and frame.f_locals["self"]._max_workers <= limit)
            waiting = (event == "call" and code is threading.Condition.wait.__code__
                       and frame.f_back.f_code in (threading.Semaphore.acquire.__code__,
                                                  type(executor).run.__code__))
            if submitted or waiting:
                with changed:
                    queued.add(index)
                    changed.notify_all()

        previous = sys.getprofile()
        try:
            if index >= limit:
                sys.setprofile(observe)
            executor.run(work)
        except BaseException as exc:
            with changed:
                errors.append(exc)
                changed.notify_all()
        finally:
            sys.setprofile(previous)

    def start(index):
        thread = threading.Thread(target=caller, args=(index,), daemon=True)
        thread.start()
        threads.append(thread)

    try:
        for index in range(limit):
            start(index)
        assert first_batch_full.wait(5), "first batch did not fill"
        for index in range(limit, jobs):
            start(index)
        with changed:
            assert changed.wait_for(
                lambda: errors or state["peak"] > limit or len(queued) == jobs - limit, 5
            ), "surplus callers did not reach an observable admission wait"
            if errors:
                raise errors[0]
            assert state == {"active": limit, "peak": limit, "done": 0}
            assert queued == set(range(limit, jobs))
    finally:
        release.set()
        deadline = time.monotonic() + 5
        for thread in threads:
            thread.join(max(0, deadline - time.monotonic()))
        assert not any(thread.is_alive() for thread in threads), "caller did not finish"
        executor.shutdown()
    if errors:
        raise errors[0]
    return state


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_never_runs_more_than_the_limit(limit):
    assert run_many(ConcurrentTaskExecutor(max_workers=limit), 7, limit) == {"active": 0, "peak": limit, "done": 7}


def test_limit_can_be_lowered_to_one_at_a_time(monkeypatch):
    monkeypatch.setenv("TASK_MAX_WORKERS", "1")
    assert run_many(ConcurrentTaskExecutor(), 3, 1)["peak"] == 1


def test_failure_reaches_the_caller_and_frees_the_slot():
    executor = ConcurrentTaskExecutor(max_workers=1)

    def fail():
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        executor.run(fail)
    assert executor.run(lambda: "next") == "next"
