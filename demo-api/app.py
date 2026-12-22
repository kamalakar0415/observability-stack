"""demo-api: a service to monitor, with a chaos switch for testing alerts.

GET /api/orders   simulated business endpoint (latency and errors can be tuned)
GET /admin/chaos  change behaviour at runtime, e.g. ?error_rate=0.5&latency_ms=800
GET /healthz      liveness
GET /metrics      Prometheus metrics: request counter and latency histogram
"""

import json
import os
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BUCKETS = (0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5)


class Chaos:
    error_rate = float(os.environ.get("ERROR_RATE", "0.01"))
    client_error_rate = float(os.environ.get("CLIENT_ERROR_RATE", "0.02"))
    latency_ms = float(os.environ.get("EXTRA_LATENCY_MS", "0"))


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.counts = {}  # (route, code) -> n
        self.buckets = {}  # route -> [n per bucket]
        self.sums = {}
        self.totals = {}

    def observe(self, route: str, code: int, seconds: float) -> None:
        with self.lock:
            key = (route, str(code))
            self.counts[key] = self.counts.get(key, 0) + 1
            b = self.buckets.setdefault(route, [0] * len(BUCKETS))
            for i, le in enumerate(BUCKETS):
                if seconds <= le:
                    b[i] += 1
            self.sums[route] = self.sums.get(route, 0.0) + seconds
            self.totals[route] = self.totals.get(route, 0) + 1

    def render(self) -> str:
        with self.lock:
            out = [
                "# HELP http_requests_total Requests by route and status code.",
                "# TYPE http_requests_total counter",
            ]
            for (route, code), n in sorted(self.counts.items()):
                out.append(f'http_requests_total{{route="{route}",code="{code}"}} {n}')
            out += [
                "# HELP http_request_duration_seconds Request latency.",
                "# TYPE http_request_duration_seconds histogram",
            ]
            for route in sorted(self.buckets):
                for le, n in zip(BUCKETS, self.buckets[route], strict=True):
                    out.append(f'http_request_duration_seconds_bucket{{route="{route}",le="{le}"}} {n}')
                out.append(f'http_request_duration_seconds_bucket{{route="{route}",le="+Inf"}} {self.totals[route]}')
                out.append(f'http_request_duration_seconds_sum{{route="{route}"}} {self.sums[route]:.6f}')
                out.append(f'http_request_duration_seconds_count{{route="{route}"}} {self.totals[route]}')
            return "\n".join(out) + "\n"


METRICS = Metrics()


def simulate_order(rng=random) -> tuple[int, dict, float]:
    """Return (status, body, simulated_seconds) for one /api/orders call."""
    seconds = max(0.005, rng.lognormvariate(-3.2, 0.5)) + Chaos.latency_ms / 1000
    roll = rng.random()
    if roll < Chaos.error_rate:
        return 500, {"error": "upstream vendor timeout"}, seconds
    if roll < Chaos.error_rate + Chaos.client_error_rate:
        return 400, {"error": "invalid order id"}, seconds
    return 200, {"order": rng.randint(1000, 9999), "status": "synced"}, seconds


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # metrics carry the signal; keep logs quiet under load

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/api/orders":
            code, body, seconds = simulate_order()
            time.sleep(seconds)
            METRICS.observe("/api/orders", code, seconds)
            self._send(code, body)
        elif url.path == "/admin/chaos":
            q = parse_qs(url.query)
            if "error_rate" in q:
                Chaos.error_rate = min(1.0, max(0.0, float(q["error_rate"][0])))
            if "latency_ms" in q:
                Chaos.latency_ms = max(0.0, float(q["latency_ms"][0]))
            self._send(200, {"error_rate": Chaos.error_rate, "latency_ms": Chaos.latency_ms})
        elif url.path == "/healthz":
            self._send(200, {"status": "ok"})
        elif url.path == "/metrics":
            self._send(200, METRICS.render().encode(), "text/plain; version=0.0.4")
        else:
            self._send(404, {"error": "not found"})


def make_server(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("0.0.0.0", port), Handler)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(json.dumps({"msg": "demo-api listening", "port": port}), flush=True)
    make_server(port).serve_forever()
