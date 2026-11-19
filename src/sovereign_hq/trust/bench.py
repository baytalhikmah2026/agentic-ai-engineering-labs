"""Latency measurements: how long each security step and each boundary crossing really takes."""

import math
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Self

import uvicorn


def percentile(samples: list[float], q: float) -> float:
    """Nearest-rank percentile: the value below which q% of the samples fall."""
    ordered = sorted(samples)
    return ordered[max(0, math.ceil(q / 100 * len(ordered)) - 1)]


@dataclass
class Timing:
    name: str
    samples_ms: list[float]

    @property
    def p50(self) -> float:
        return percentile(self.samples_ms, 50)

    @property
    def p95(self) -> float:
        return percentile(self.samples_ms, 95)

    @property
    def p99(self) -> float:
        return percentile(self.samples_ms, 99)


def time_it(name: str, work: Callable[[], Any], runs: int = 200, warmup: int = 10) -> Timing:
    """Run the work a few times to warm up, then time each run on its own."""
    for _ in range(warmup):
        work()
    samples = []
    for _ in range(runs):
        start = time.perf_counter()
        work()
        samples.append((time.perf_counter() - start) * 1000)
    return Timing(name, samples)


class EchoServer:
    """A tiny TCP echo server on 127.0.0.1 (a free port), in a background thread."""

    def __init__(self) -> None:
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port = self._listener.getsockname()[1]

    def __enter__(self) -> Self:
        threading.Thread(target=self._serve, daemon=True).start()
        return self

    def _serve(self) -> None:
        conn, _ = self._listener.accept()
        with conn:
            while data := conn.recv(65536):
                conn.sendall(data)

    def __exit__(self, *_: object) -> None:
        self._listener.close()


class EchoClient:
    """One open connection: each round trip sends a payload and waits until all of it is back."""

    def __init__(self, port: int) -> None:
        self.sock = socket.create_connection(("127.0.0.1", port))
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # send small packets now

    def round_trip(self, payload: bytes) -> bytes:
        self.sock.sendall(payload)
        received = b""
        while len(received) < len(payload):
            received += self.sock.recv(65536)
        return received

    def close(self) -> None:
        self.sock.close()


@contextmanager
def serve_in_thread(app: Any, port: int) -> Iterator[str]:
    """Run a FastAPI app with uvicorn on 127.0.0.1 in a background thread, for a benchmark."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():  # uvicorn gave up, for example because the port is taken
            raise RuntimeError(f"Could not start the test service on port {port} (is it in use?)")
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)
