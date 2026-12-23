import importlib.util
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

BENCH = Path(__file__).parents[2] / "bench"
spec = importlib.util.spec_from_file_location("serving_bench", BENCH / "serving_bench.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


class FakeServer(BaseHTTPRequestHandler):
    """Streams a role-only chunk, then content after a delay, then usage - like llama-server."""

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.end_headers()
        chunks = [{"choices": [{"delta": {"role": "assistant", "content": None}}]}]
        chunks += [{"choices": [{"delta": {"content": t}}]} for t in ("Par", "is.")]
        chunks += [{"choices": [], "usage": {"completion_tokens": 2}}]
        for i, chunk in enumerate(chunks):
            time.sleep(0.05 if i in (1, 2) else 0)
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args):
        pass


@pytest.fixture
def base_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeServer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()


def test_ttft_ignores_the_role_only_chunk(base_url):
    result = bench.chat(base_url, "m", "hi", 8, fixed_length=True)
    assert result["text"] == "Paris."
    assert result["tokens"] == 2
    assert 0.05 <= result["ttft_s"] < result["latency_s"]
    assert result["latency_s"] >= 0.1


def test_failed_requests_are_reported_not_dropped():
    level = bench.load_level("http://127.0.0.1:1/v1", "m", 2, 3, 8)
    assert level["requests"] == []
    assert len(level["errors"]) == 3


def test_mcnemar_exact():
    assert bench.mcnemar_p(0, 0) == 1.0
    assert bench.mcnemar_p(5, 5) == 1.0
    assert bench.mcnemar_p(0, 6) == pytest.approx(2 / 64)


def test_percentile_is_an_observed_value():
    assert bench.percentile([4, 1, 3, 2], 0.5) == 2
    assert bench.percentile([4, 1, 3, 2], 0.95) == 4


def test_tasks_are_well_formed_and_unique():
    rows = [json.loads(line) for line in (BENCH / "tasks.jsonl").read_text().splitlines()]
    assert len(rows) == 100 == len({r["input"] for r in rows})
    assert all(r["expected_output"] and r["tags"]["category"] for r in rows)
