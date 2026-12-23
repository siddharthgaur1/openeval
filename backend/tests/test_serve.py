import os
import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

# Each child prints its name and pid when it starts.
HELPERS = """
import os, sys, time
from serve import supervise
def child(name, then):
    def run():
        print(name, os.getpid(), flush=True)
        then()
    return run
wait = lambda: time.sleep(60)
"""


def _start(body):
    return subprocess.Popen([sys.executable, "-c", HELPERS + body], cwd=BACKEND, stdout=subprocess.PIPE, text=True)


def _read(process, lines):
    return [(name, int(pid)) for name, pid in (process.stdout.readline().split() for _ in range(lines))]


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def test_the_api_ending_stops_the_worker_and_reports_its_exit_code():
    started = time.monotonic()
    process = _start("sys.exit(supervise(child('api', lambda: sys.exit(3)), child('worker', wait)))")
    assert process.wait(timeout=20) == 3
    assert time.monotonic() - started < 20


def test_a_crashing_worker_is_restarted_and_the_api_stays_up():
    process = _start("supervise(child('api', wait), child('worker', lambda: 1 / 0), restart_delay=0.1)")
    try:
        started = _read(process, 4)
        assert sorted(name for name, _ in started) == ["api", "worker", "worker", "worker"]
        assert _alive(dict(started)["api"])
    finally:
        process.terminate()
    process.wait(timeout=20)
    assert not any(_alive(pid) for _, pid in started)


def test_sigterm_stops_both_processes():
    process = _start("supervise(child('api', wait), child('worker', wait))")
    started = _read(process, 2)
    process.terminate()
    process.wait(timeout=20)
    assert not any(_alive(pid) for _, pid in started)
