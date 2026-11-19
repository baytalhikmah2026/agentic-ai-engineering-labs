"""Latency measurements: percentiles are right, and the echo round trip returns what it sent."""

from sovereign_hq.trust.bench import EchoClient, EchoServer, Timing, percentile, time_it


def test_percentiles_by_nearest_rank():
    samples = [float(n) for n in range(100, 0, -1)]  # 100, 99, ... 1 in any order
    timing = Timing("demo", samples)
    assert (timing.p50, timing.p95, timing.p99) == (50.0, 95.0, 99.0)
    assert percentile([7.0], 95) == 7.0


def test_timing_an_echo_round_trip():
    payload = b"x" * 1024
    with EchoServer() as server:
        client = EchoClient(server.port)
        assert client.round_trip(payload) == payload
        timing = time_it("echo", lambda: client.round_trip(payload), runs=20, warmup=2)
        client.close()
    assert len(timing.samples_ms) == 20
    assert all(sample >= 0 for sample in timing.samples_ms)
