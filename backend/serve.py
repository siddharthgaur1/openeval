"""Run the API and the Celery worker in one container (see start.sh).

Started separately, each loads its own copy of LiteLLM and DeepEval, over 600 MB together,
and Render's free plan kills the container at 512 MB. Loading them once and then forking
lets both processes share that memory.
"""

import gc
import os
import signal
import sys


def run_api() -> None:
    import uvicorn

    from main import app

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))


def run_worker() -> None:
    from workers.celery_app import celery_app

    # One process: evals run one at a time, and a second one would not fit.
    celery_app.worker_main(["worker", "--loglevel=info", "-Q", "evals", "--pool=solo", "--concurrency=1"])


def supervise(*targets) -> int:
    """Run each target in a fork. When one ends or we are told to stop, stop them all."""
    pids = set()
    for target in targets:
        pid = os.fork()
        if pid == 0:
            code = 1
            try:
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
        pids.add(pid)

    def stop(*_):
        for pid in pids:
            os.kill(pid, signal.SIGTERM)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    pid, status = os.wait()
    pids.discard(pid)
    stop()
    while pids:
        pids.discard(os.wait()[0])
    return os.waitstatus_to_exitcode(status)


if __name__ == "__main__":
    import main  # noqa: F401  (loaded here so that the forks share it)
    import workers.tasks  # noqa: F401

    gc.collect()
    gc.freeze()  # otherwise garbage collection writes to, and so copies, the shared memory
    code = supervise(run_api, run_worker)
    sys.exit(code if code >= 0 else 128 - code)
