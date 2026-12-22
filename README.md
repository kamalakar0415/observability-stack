# observability-stack

A complete local monitoring setup you can start with one command. Prometheus scrapes a service, alert rules catch failures, Alertmanager routes alerts by severity to a webhook (Slack or Teams ready), and Grafana opens straight to a golden-signals dashboard. Every piece is checked in CI, including a real end-to-end alert.

**Stack:** Prometheus · Alertmanager · Grafana · Docker Compose · Python · GitHub Actions · promtool / amtool

## Architecture

```
loadgen ──► demo-api ──/metrics──► Prometheus ──alerts──► Alertmanager ──► webhook-receiver ──► Slack / Teams
                                       │                  (critical / warning      (logs + forwards)
                                       ▼                   routing, inhibition)
                                    Grafana  (provisioned datasource + dashboard)
```

## What's inside

| Piece | Details |
|---|---|
| **demo-api** | Service with a request counter and latency histogram, plus a chaos switch (`/admin/chaos?error_rate=0.5&latency_ms=800`) to trigger alerts on demand |
| **Recording rules** | Pre-computed request rate and 5xx ratio, used by both the dashboard and the alerts |
| **Alert rules** | `DemoApiDown`, `HighErrorRate` (5xx above 5%), `ClientErrorSpike` (4xx above 20%), `HighLatencyP95` (above 500 ms), each with a runbook note |
| **Rule unit tests** | `prometheus/tests/` checks with `promtool test rules` that alerts fire when they should and stay quiet when they shouldn't |
| **Alertmanager** | Critical and warning alerts go to separate channels; while a critical alert is firing, warnings for the same job are held back; resolved notices are sent |
| **Webhook receiver** | Logs each alert in one readable line and forwards it to Slack or Teams if `SLACK_WEBHOOK_URL` is set |
| **Grafana** | Datasource and dashboard set up from code: up, req/s, 5xx ratio, p50/p95/p99 latency, alerts firing |

## Run it

```bash
docker compose up -d --build
```

| URL | What |
|---|---|
| http://localhost:3000 | Grafana: dashboard "demo-api - Service Overview" (admin / `change-me`, or anonymous view) |
| http://localhost:9090/alerts | Prometheus alerts |
| http://localhost:9093 | Alertmanager |
| http://localhost:9000/received | Alerts delivered to the webhook |

Trigger an incident and watch it flow through:

```bash
curl "http://localhost:8000/admin/chaos?error_rate=0.5"      # 5xx spike, so HighErrorRate fires in ~2-3 min
curl "http://localhost:8000/admin/chaos?latency_ms=800"      # slow responses, so HighLatencyP95 fires
curl "http://localhost:8000/admin/chaos?error_rate=0.01&latency_ms=0"   # recover; resolved notices follow
docker compose logs -f webhook-receiver
```

To send alerts to Slack, set `SLACK_WEBHOOK_URL` in a `.env` file before `docker compose up`.

## CI

| Job | Checks |
|---|---|
| `test` | ruff, pytest for both services, dashboard JSON validity |
| `validate-config` | `promtool check config`, `promtool test rules`, `amtool check-config`, `docker compose config` |
| `end-to-end` | Starts the whole stack, confirms Prometheus is scraping and Grafana has its dashboard, injects 50% errors, and waits for `HighErrorRate` to reach the webhook |

## Layout

```
demo-api/                 service to monitor (metrics + chaos switch)
webhook-receiver/         Alertmanager webhook: log + optional Slack/Teams forward
prometheus/               scrape config, recording/alert rules, rule unit tests
alertmanager/             routing, receivers, inhibition
grafana/                  provisioning + dashboard JSON
tests/                    pytest for both services
docker-compose.yml        the whole stack
```
