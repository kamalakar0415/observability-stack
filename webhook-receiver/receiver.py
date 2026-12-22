"""Alertmanager webhook receiver.

Logs each alert as one readable line and, when SLACK_WEBHOOK_URL is set,
forwards it to Slack or Teams. GET /received returns the latest alerts so CI
can check that the whole path works: metric, rule, Alertmanager, webhook.
"""

import json
import os
import threading
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

RECEIVED = deque(maxlen=200)
LOCK = threading.Lock()


def format_alert(alert: dict, channel: str) -> str:
    labels = alert.get("labels", {})
    ann = alert.get("annotations", {})
    status = alert.get("status", "firing").upper()
    icon = "🔴" if status == "FIRING" and labels.get("severity") == "critical" else ("🟡" if status == "FIRING" else "✅")
    return (
        f"{icon} [{status}] [{channel}] {labels.get('alertname', '?')} "
        f"severity={labels.get('severity', 'none')} - {ann.get('summary', '')}"
    ).strip()


def forward(text: str, url: str | None, opener=urllib.request.urlopen) -> bool:
    if not url:
        return False
    req = urllib.request.Request(
        url, data=json.dumps({"text": text}).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with opener(req, timeout=5):
            return True
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"msg": "forward failed", "error": str(exc)}), flush=True)
        return False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        url = urlparse(self.path)
        if url.path != "/alerts":
            return self._send(404, {"error": "not found"})
        channel = parse_qs(url.query).get("channel", ["default"])[0]
        payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        for alert in payload.get("alerts", []):
            line = format_alert(alert, channel)
            print(line, flush=True)
            forward(line, os.environ.get("SLACK_WEBHOOK_URL"))
            with LOCK:
                RECEIVED.append({"channel": channel, "status": alert.get("status"), "labels": alert.get("labels", {})})
        self._send(200, {"ok": True})

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/received":
            with LOCK:
                self._send(200, list(RECEIVED))
        elif path == "/healthz":
            self._send(200, {"status": "ok"})
        else:
            self._send(404, {"error": "not found"})


def make_server(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("0.0.0.0", port), Handler)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "9000"))
    print(json.dumps({"msg": "webhook-receiver listening", "port": port}), flush=True)
    make_server(port).serve_forever()
