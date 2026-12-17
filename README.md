# Alertfold

[![CI](https://github.com/DARWINFLOREZ10/Alertfold/actions/workflows/ci.yml/badge.svg)](https://github.com/DARWINFLOREZ10/Alertfold/actions/workflows/ci.yml)

Incident intake for alerts that arrive more than once. I deduplicate events, group a storm into one open incident, and record a notification intent in the same transaction as the incident.

**Live:** https://alertfold.onrender.com opens the interactive docs. No account is needed: `POST /v1/sandbox` gives each visitor an isolated tenant, a token and a signed sample event, and the page lists the four steps to go from alert to resolved incident. It runs on Render's free plan, so the first request after an idle period takes up to a minute and the demo data resets; see [Deploy](#deploy).

**Status:** I built this as a portfolio system. One host, SQLite, a log-only delivery adapter. It is not a production on-call platform.

## Problem

External monitors retry. Two responders edit the same incident. A notification sent inside the request is lost when the process dies after the response, or sent when the transaction rolls back.

## Design

```mermaid
flowchart LR
  Source[Alert source] -->|HMAC event| API
  User[Responder] -->|Bearer token| API
  subgraph Process[alertfold serve]
    API[FastAPI] --- Worker[Outbox worker]
  end
  API --> DB[(SQLite file)]
  Worker --> DB
  Worker --> Delivery[Log adapter]
```

- **Duplicates.** `external_id` is unique per tenant. A replay returns the original event and does not open a second notification.
- **Storms.** The same service and fingerprint attach to the unresolved incident. A partial unique index allows a new incident after resolve.
- **Tenancy.** API tokens are stored as SHA-256 hashes and carry `viewer`, `responder`, or `admin`. Queries constrain on `tenant_id`. Webhooks use a per-tenant HMAC secret, compared in constant time. Bodies over 64 KiB are rejected before the signature check.
- **Conflicts.** Acknowledge and resolve require the current version. A stale write returns 409. The transition and its outbox row commit together.
- **Delivery.** The worker leases a due row for 30 seconds, retries with capped backoff, and marks the message `dead` after five failures. `POST /v1/outbox/{id}/requeue` (admin) puts a dead message back to `pending` with attempts reset. The adapter logs the payload. A real receiver should dedupe on the outbox id.
- **One process.** With `ALERTFOLD_EMBEDDED_WORKER=true` the worker runs inside the API lifespan and stops with it, waiting for the message in flight. That is how it runs on Render, where each service has its own filesystem. `alertfold worker` runs the same loop on its own for local work.
- **Sandbox.** With `ALERTFOLD_SANDBOX=true`, `POST /v1/sandbox` creates a tenant with its own admin token, webhook secret and service, and returns a sample event signed with that secret. Visitors never share my token or each other's data, and the number of sandboxes is capped.
- **Errors and logs.** Every error body is `{"error": {"code": ..., "message": ...}}`, with `details` on validation errors, and `/docs` documents that shape instead of FastAPI's default. The API, uvicorn and the worker write one JSON object per line.

The code is split by concern under `src/alertfold/`: `config` reads and validates the environment, `security` owns tokens, roles and HMAC, `routes/` holds one module per resource (the sandbox included), `db` owns the schema and its version, and `worker` owns dispatch.

## Run

Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
alertfold bootstrap --tenant demo
alertfold serve --reload
```

The bootstrap command prints an admin token and webhook secret once. In another terminal, `alertfold worker`, or start the API with `ALERTFOLD_EMBEDDED_WORKER=true` to run both in one process. Interactive docs: `http://127.0.0.1:8000/docs`; **Authorize** takes the admin token, and the endpoints can then be called from the page. Liveness is `GET /health/live`; readiness, `GET /health/ready`, also checks that the database answers and the schema is at the current version.

With Docker: `docker compose up --build`, then `docker compose run --rm api alertfold bootstrap --tenant demo`.

### Sending an event

Sign the raw JSON body with HMAC-SHA256 using the tenant webhook secret, and send `X-Alertfold-Signature: sha256=<hex>` to `POST /v1/services/{service_id}/events`. Fields: `external_id`, `fingerprint`, `title`, `severity` (`low`, `medium`, `high`, `critical`). The signature covers the exact bytes sent, so I sign the same string that `curl` posts. With `TOKEN` and `SECRET` exported from the bootstrap output:

```bash
BASE=http://127.0.0.1:8000

SERVICE_ID=$(curl -s -X POST "$BASE/v1/services" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"payments"}' | python -c 'import json, sys; print(json.load(sys.stdin)["id"])')

BODY='{"external_id":"chk-1","fingerprint":"payments-5xx","title":"Payment API 5xx above 2%","severity":"high"}'
SIGNATURE="sha256=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.* //')"

curl -s -X POST "$BASE/v1/services/$SERVICE_ID/events" \
  -H "X-Alertfold-Signature: $SIGNATURE" -H 'Content-Type: application/json' \
  -d "$BODY"
```

The response is `202` with `event_id`, `incident_id` and `"duplicate": false`; sending the same body again returns the original `event_id` with `"duplicate": true`. Without `openssl`, the same signature comes from `python -c 'import hmac, hashlib, sys; print(hmac.new(sys.argv[1].encode(), sys.argv[2].encode(), hashlib.sha256).hexdigest())' "$SECRET" "$BODY"`.

Move an incident with `POST /v1/incidents/{id}/acknowledge` then `/resolve`, body `{"version":1}` and then `{"version":2}`. `GET /v1/incidents/{id}/audit` shows who did what.

## Deploy

`render.yaml` is a Render Blueprint for one Docker web service on the free instance type, with the embedded worker on and `/health/ready` as the health check.

I chose the free plan for the live demo and accepted what it costs: there is no persistent disk, so the SQLite file lives in the container and is gone after every deploy and every idle spin-down. The startup bootstrap is what makes that acceptable. Each start recreates the configured tenant and admin token from the environment, so the same credentials always work, and only services and incidents from earlier sessions disappear. The first request after an idle period waits for the instance to start.

1. Generate the admin token and webhook secret, once each:
   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
2. In the Render dashboard choose **New > Blueprint**, connect this repository and select the `main` branch.
3. Render reads `render.yaml` and asks for the three `sync: false` values: the tenant name and the two values from step 1. Keep them in a password manager; Render stores them, the database keeps only the token hash.
4. Apply the Blueprint. Every start makes sure the tenant and the admin token exist. On the free plan the file is new each time, so they are created again with the same values; on a persistent disk later starts find them and change nothing. The variables stay set either way.
5. Open `/health/ready` on the URL Render assigns, then set `BASE` to that URL and run the event example above.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ALERTFOLD_DB` | `data/alertfold.db` (`/app/data/alertfold.db` in the image) | SQLite file. On the free Render plan it is reset on every start. |
| `ALERTFOLD_EMBEDDED_WORKER` | `false` | Run the outbox worker inside the API process. |
| `ALERTFOLD_WORKER_INTERVAL` | `1` | Seconds the worker waits when nothing is due. |
| `ALERTFOLD_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |
| `ALERTFOLD_BOOTSTRAP_TENANT` | unset | Tenant created at startup if no tenant has that name. |
| `ALERTFOLD_BOOTSTRAP_ADMIN_TOKEN` | unset | Admin token for that tenant, stored as a hash. At least 32 characters. |
| `ALERTFOLD_BOOTSTRAP_WEBHOOK_SECRET` | unset | HMAC secret for that tenant's events. At least 32 characters. Never rotated by a restart. |
| `ALERTFOLD_SANDBOX` | `false` | Expose `POST /v1/sandbox` so anyone can create an isolated demo tenant. On in `render.yaml`. |
| `ALERTFOLD_SANDBOX_LIMIT` | `200` | Sandboxes allowed before `POST /v1/sandbox` answers 429. Counted per database, so a restart frees them. |
| `PORT` | `8000` | Port the image listens on. Render sets it. |

The three bootstrap variables are all set or all unset; a partial set stops the process at startup. Bootstrap logs the tenant id, never the token or the secret.

## Tests

`pytest -q` covers rejected signatures, idempotency, grouping, tenant isolation, roles, optimistic concurrency, the 64 KiB cap, outbox retry, dead-letter, requeue, the error shape, the embedded worker's delivery and shutdown, idempotent bootstrap without secrets in the logs, the health probes, and the sandbox: a full flow with no owner token, isolation between sandboxes, the cap, and the documented request and error bodies. CI runs `ruff check`, `ruff format --check`, `mypy` in strict mode and that suite, then builds the image and waits for `/health/ready` from a running container.

## Limits

At-least-once delivery: a crash after the adapter runs and before `delivered` is written can send twice. Dead messages stay dead until an admin requeues them. SQLite and the log adapter are the scope, not a stepping stone that is already implied. More than one API or worker process needs PostgreSQL, a real lease, row-level security, and a receiver that dedupes. The live demo on Render's free plan keeps no data across restarts: deduplication and incident history only hold within one running instance. A durable deployment needs a persistent disk with one instance, which keeps every decision here unchanged. The sandbox is open by design: anyone can create a tenant until the cap, and the cap plus the reset on restart are the only defences against someone filling it. A public deployment that keeps data would need rate limits per client and expiry instead. Tokens and the database file must not be committed. TLS ends at Render's proxy, or at a reverse proxy elsewhere.

## Decisions

- [ADR 001 Transactional outbox](docs/adr-001-transactional-outbox.md)
- [ADR 002 Tenant boundaries](docs/adr-002-tenant-boundaries.md)
- [ADR 003 SQLite boundary](docs/adr-003-sqlite-boundary.md)
- [ADR 004 Embedded outbox worker](docs/adr-004-embedded-worker.md)
- [ADR 005 Public sandbox](docs/adr-005-public-sandbox.md)
