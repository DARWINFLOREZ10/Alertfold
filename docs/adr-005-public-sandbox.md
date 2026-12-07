# ADR 005 Public sandbox

## Context

The live demo has to be usable by someone who reads the README and clicks the link. Every endpoint that does anything needs a bearer token, and the only token the deployment has is the admin token I bootstrap for myself. Publishing that token would give every visitor the same tenant, the same webhook secret and each other's incidents. Asking visitors to compute an HMAC before they can see anything would lose most of them.

## Decision

With `ALERTFOLD_SANDBOX=true`, `POST /v1/sandbox` needs no token. It creates a tenant named `sandbox-<hex>`, an admin token for it, a webhook secret and one service, and returns them once together with a sample event body and its signature. The visitor pastes the token into **Authorize** on `/docs` and sends the body with the signature, so the whole flow runs from the browser. Creating a sandbox uses the same `insert_tenant` path as the CLI and the startup bootstrap; there is no second way to make a tenant.

A sandbox is an ordinary tenant. Isolation comes from the rules in ADR 002, not from code written for the sandbox, which makes the demo a test of those rules. The number of sandbox tenants is capped by `ALERTFOLD_SANDBOX_LIMIT`, and the count runs inside the same `BEGIN IMMEDIATE` transaction as the insert, so concurrent requests cannot pass the cap. The flag is off by default and only `render.yaml` turns it on.

## Consequences

Anyone can create tenants until the cap is reached, after which the endpoint answers 429 until the instance restarts. On the free plan that happens on every idle spin-down, so the cap rarely bites. The token is returned in the response body once and is stored only as a hash, like every other token.

This is a demo control, not abuse protection. A deployment that keeps data would need per-client rate limits and sandbox expiry before turning the flag on.
