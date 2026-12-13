"""Run every backend test file in its own pytest process.

Many backend tests replace entries in ``sys.modules`` (for example a stub
``app`` package) at import time, so collecting them all in one process makes
unrelated files fail. This runner starts one process per file, gives each a
fresh temporary data directory and an isolated port, and compares the failing
test ids with ``tests/known_failures.txt``.

Exit code 0 means no failure outside that list. A test listed there that now
passes is reported so the entry can be removed.

Usage (from ``backend/``)::

    python tools/run_tests_isolated.py            # all tests/test_*.py
    python tools/run_tests_isolated.py -j 4       # four files at a time
    python tools/run_tests_isolated.py tests/test_media_io.py
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
KNOWN_FAILURES = BACKEND / "tests" / "known_failures.txt"
SUMMARY_LINE = re.compile(r"^(FAILED|ERROR) (\S+)")


@dataclass
class FileResult:
    path: str
    returncode: int
    seconds: float
    failing: set[str] = field(default_factory=set)
    output: str = ""
    timed_out: bool = False


def load_known_failures(path: Path) -> set[str]:
    if not path.exists():
        return set()
    entries = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            entries.add(line)
    return entries


def run_file(test_file: str, port: int, timeout: int) -> FileResult:
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="bilinote-test-") as tmp:
        root = Path(tmp)
        env = os.environ.copy()
        env.update(
            NOTE_OUTPUT_DIR=str(root / "notes"),
            OUT_DIR=str(root / "static" / "screenshots"),
            VECTOR_DB_DIR=str(root / "vector_db"),
            DATA_DIR=str(root / "data"),
            BILINOTE_DATA_DIR=str(root / "data"),
            DATABASE_URL=f"sqlite:///{(root / 'bili_note.db').as_posix()}",
            BACKEND_PORT=str(port),
            LANGSMITH_TRACING="false",
            LANGCHAIN_TRACING_V2="false",
            ANONYMIZED_TELEMETRY="false",
            PYTHONDONTWRITEBYTECODE="1",
        )
        cmd = [sys.executable, "-m", "pytest", "-q", "-rfE", "-p", "no:cacheprovider", test_file]
        try:
            proc = subprocess.run(
                cmd, cwd=BACKEND, env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            output = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            return FileResult(test_file, -1, time.monotonic() - started, {test_file}, output, True)
    output = proc.stdout + proc.stderr
    failing = {m.group(2) for line in output.splitlines() if (m := SUMMARY_LINE.match(line))}
    # 0 = passed, 5 = no tests collected. Anything else without a parsed id
    # (an internal error, a crash) counts against the whole file.
    if proc.returncode not in (0, 5) and not failing:
        failing = {test_file}
    return FileResult(test_file, proc.returncode, time.monotonic() - started, failing, output)


def is_known(test_id: str, known: set[str], timed_out: bool = False) -> bool:
    if timed_out:
        return False
    if "::" not in test_id:
        return test_id in known
    return test_id in known or test_id.split("::", 1)[0] in known


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*", help="test files relative to backend/ (default: tests/test_*.py)")
    parser.add_argument("-j", "--jobs", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("--timeout", type=int, default=600, help="seconds per file")
    parser.add_argument("--base-port", type=int, default=19491)
    parser.add_argument("-v", "--verbose", action="store_true", help="print output of every file")
    args = parser.parse_args(argv)

    files = args.files or sorted(p.relative_to(BACKEND).as_posix() for p in (BACKEND / "tests").glob("test_*.py"))
    known = load_known_failures(KNOWN_FAILURES)

    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        futures = [pool.submit(run_file, f, args.base_port + i, args.timeout) for i, f in enumerate(files)]
        results = [f.result() for f in futures]

    unexpected: list[tuple[FileResult, list[str]]] = []
    still_known: set[str] = set()
    for result in results:
        new = sorted(t for t in result.failing if not is_known(t, known, result.timed_out))
        still_known.update(t for t in result.failing if is_known(t, known, result.timed_out))
        status = "TIMEOUT" if result.timed_out else ("FAIL" if new else ("known" if result.failing else "ok"))
        print(f"[{status:>7}] {result.path} ({result.seconds:.1f}s)")
        if new:
            unexpected.append((result, new))
        elif args.verbose:
            print(result.output)

    executed = {r.path for r in results if not r.timed_out and r.returncode != 5}
    fixed = sorted(
        k for k in known
        if k.split("::", 1)[0] in executed and not any(t == k or t.split("::", 1)[0] == k for t in still_known)
    )

    for result, new in unexpected:
        print(f"\n===== {result.path} =====")
        print(result.output[-12000:])
        print("Unexpected failures:")
        for test_id in new:
            print(f"  {test_id}")

    print(f"\n{len(results)} files, {len(unexpected)} with unexpected failures, "
          f"{len(still_known)} known failures still failing.")
    if fixed:
        print("These known failures now pass; remove them from tests/known_failures.txt:")
        for entry in fixed:
            print(f"  {entry}")
    return 1 if unexpected else 0


if __name__ == "__main__":
    sys.exit(main())
