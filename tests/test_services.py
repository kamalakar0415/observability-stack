import json
import random
import threading
import urllib.request

import pytest

import app
import receiver


@pytest.fixture(autouse=True)
def reset_chaos():
    app.Chaos.error_rate, app.Chaos.client_error_rate, app.Chaos.latency_ms = 0.01, 0.02, 0.0
    yield


def test_histogram_buckets_are_cumulative():
    m = app.Metrics()
    m.observe("/x", 200, 0.03)  # falls in 0.05 and above
    m.observe("/x", 500, 0.7)  # falls in 1.0 and above
    text = m.render()
    assert 'http_request_duration_seconds_bucket{route="/x",le="0.025"} 0' in text
    assert 'http_request_duration_seconds_bucket{route="/x",le="0.05"} 1' in text
    assert 'http_request_duration_seconds_bucket{route="/x",le="1.0"} 2' in text
    assert 'http_request_duration_seconds_bucket{route="/x",le="+Inf"} 2' in text
    assert 'http_request_duration_seconds_count{route="/x"} 2' in text
    assert 'http_requests_total{route="/x",code="500"} 1' in text


def test_chaos_error_rate_one_always_fails():
    app.Chaos.error_rate = 1.0
    rng = random.Random(1)
    assert all(app.simulate_order(rng)[0] == 500 for _ in range(50))


def test_chaos_latency_is_added():
    app.Chaos.latency_ms = 800
    _, _, seconds = app.simulate_order(random.Random(2))
    assert seconds >= 0.8


def test_default_mix_is_mostly_success():
    rng = random.Random(3)
    codes = [app.simulate_order(rng)[0] for _ in range(2000)]
    assert codes.count(200) / len(codes) > 0.9


def test_format_alert():
    line = receiver.format_alert(
        {"status": "firing", "labels": {"alertname": "HighErrorRate", "severity": "critical"},
         "annotations": {"summary": "demo-api 5xx error rate is above 5%"}},
        "critical",
    )
    assert "[FIRING]" in line and "HighErrorRate" in line and "severity=critical" in line


def test_forward_without_url_is_noop():
    assert receiver.forward("x", None) is False


def test_receiver_records_alerts():
    server = receiver.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    payload = {"alerts": [{"status": "firing", "labels": {"alertname": "DemoApiDown", "severity": "critical"}}]}
    req = urllib.request.Request(base + "/alerts?channel=critical", data=json.dumps(payload).encode(), method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.status == 200
    with urllib.request.urlopen(base + "/received", timeout=5) as r:
        received = json.loads(r.read())
    server.shutdown()
    assert received[-1]["labels"]["alertname"] == "DemoApiDown"
    assert received[-1]["channel"] == "critical"
