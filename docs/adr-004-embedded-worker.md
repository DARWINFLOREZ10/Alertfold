# ADR 004 Embedded outbox worker

## Context

ADR 003 keeps SQLite and one host. Locally I run the API and the outbox worker as two processes that share a file on one disk. On Render every service has its own filesystem, and a persistent disk, where one is used, attaches to exactly one service. A separate background worker could not open the API's database file. A second database for the worker would break the rule that an incident and its outbox row commit together.

## Decision

The API can run the worker inside its own process. With `ALERTFOLD_EMBEDDED_WORKER=true`, the FastAPI lifespan starts the dispatch loop as a background task and stops it on shutdown. Each dispatch runs in a thread, so SQLite calls and the delivery adapter never block request handling. Shutdown sets a stop event and waits for the message in flight; I do not cancel the task, because cancelling between delivery and the `delivered` write would leave a leased row that is sent again after 30 seconds.

`alertfold worker` stays. It runs the same `dispatch_one` loop and is what I use when I want to watch API and worker logs apart. Both modes must never run against the same file at once in production; the lease tolerates it, but it is not a tested configuration.

## Consequences

Render runs one instance, and that instance owns every write. Delivery stops while the API is down or redeploying; due rows wait in the outbox and go out when the process returns, which is the point of the outbox. A deploy is a stop and a start, not a rolling swap, so there is a short gap in intake. Monitors retry and `external_id` absorbs the replays.

The invariants from ADR 003 do not change. Moving to PostgreSQL removes the reason for this ADR: the worker would become its own service again with a real row lease, and `ALERTFOLD_EMBEDDED_WORKER` would stay off.
