import os
import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def _supervise(body):
    return subprocess.Popen([sys.executable, "-c", f"import sys, time\nfrom serve import supervise\n{body}"], cwd=BACKEND, stdout=subprocess.PIPE, text=True)


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def test_one_process_ending_stops_the_other_and_reports_its_exit_code():
    started = time.monotonic()
    process = _supervise("sys.exit(supervise(lambda: sys.exit(3), lambda: time.sleep(60)))")
    assert process.wait(timeout=20) == 3
    assert time.monotonic() - started < 20


def test_sigterm_stops_both_processes():
    process = _supervise("import os\ndef run():\n    print(os.getpid(), flush=True)\n    time.sleep(60)\nsupervise(run, run)")
    children = [int(process.stdout.readline()) for _ in range(2)]
    process.terminate()
    process.wait(timeout=20)
    assert not any(_alive(pid) for pid in children)
