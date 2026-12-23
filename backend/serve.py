"""Run the API and the Celery worker in one container (see start.sh).

Started separately, each loads its own copy of LiteLLM and DeepEval, over 600 MB together,
and Render's free plan kills the container at 512 MB. Loading them once and then forking
lets both processes share that memory.
"""

import gc
import os
import signal
import sys
import time


def run_api() -> None:
    import uvicorn

    from main import app

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))


def run_worker() -> None:
    from workers.celery_app import celery_app

    # One process: evals run one at a time, and a second one would not fit.
    celery_app.worker_main(["worker", "--loglevel=info", "-Q", "evals", "--pool=solo", "--concurrency=1"])


def _fork(target, delay: float = 0) -> int:
    pid = os.fork()
    if pid:
        return pid
    code = 1
    try:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)  # a restarted child inherits our handlers
        signal.signal(signal.SIGINT, signal.default_int_handler)
        time.sleep(delay)
        target()
        code = 0
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else int(exc.code is not None)
    except BaseException:
        sys.excepthook(*sys.exc_info())
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)


def supervise(api, worker, restart_delay: float = 30) -> int:
    """Run both until the API ends or we are told to stop.

    A worker that ends is started again, and never takes the API down with it: without
    Redis no evals run, but people can still log in and see their results.
    """
    api_pid, worker_pid = _fork(api), _fork(worker)
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True
        for pid in (api_pid, worker_pid):
            if pid:
                os.kill(pid, signal.SIGTERM)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    code = 0
    while api_pid or worker_pid:
        pid, status = os.wait()
        if pid == worker_pid:
            worker_pid = None
            if not stopping:
                exit_code = os.waitstatus_to_exitcode(status)
                print(f"Worker ended with exit code {exit_code}, restarting it in {restart_delay:g}s", file=sys.stderr, flush=True)
                worker_pid = _fork(worker, restart_delay)
        elif pid == api_pid:
            api_pid = None
            code = os.waitstatus_to_exitcode(status)
            if not stopping:
                stop()
    return code


if __name__ == "__main__":
    import main  # noqa: F401  (loaded here so that the forks share it)
    import workers.tasks  # noqa: F401

    gc.collect()
    gc.freeze()  # otherwise garbage collection writes to, and so copies, the shared memory
    code = supervise(run_api, run_worker)
    sys.exit(code if code >= 0 else 128 - code)
