import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from . import __version__
from .bootstrap import ensure_tenant
from .config import Settings
from .db import Database
from .errors import document_error_shape, install_error_handlers
from .log import configure_logging
from .routes import events, health, incidents, outbox, sandbox, services
from .worker import run_embedded

DESCRIPTION = (
    "Incident intake that deduplicates signed alerts, groups a storm into one incident, "
    "and records each notification in the same transaction through an outbox."
)
SANDBOX_GUIDE = (
    DESCRIPTION
    + """

**Try it without an account**

1. `POST /v1/sandbox`: **Try it out**, then **Execute**. You get your own tenant, an admin
   token, a service and a sample event already signed for it.
2. **Authorize** (top right): paste `admin_token`.
3. `POST /v1/services/{service_id}/events`: use `service_id`, put `sample_event.signature`
   in `X-Alertfold-Signature` and `sample_event.body` as the body. Send it twice to see
   the duplicate detected.
4. `GET /v1/incidents`, then `acknowledge` with `{"version": 1}` and `resolve` with
   `{"version": 2}`. A stale version returns 409.

Sandboxes are isolated from each other and disappear when the demo restarts.
"""
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    db: Database = app.state.db
    if settings.bootstrap is not None:
        await asyncio.to_thread(ensure_tenant, db, settings.bootstrap)
    stop = asyncio.Event()
    worker: asyncio.Task[None] | None = None
    if settings.embedded_worker:
        worker = asyncio.create_task(
            run_embedded(db, stop, interval=settings.worker_interval), name="outbox-worker"
        )
    app.state.worker = worker
    try:
        yield
    finally:
        stop.set()
        if worker is not None:
            await worker


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="Alertfold",
        version=__version__,
        description=SANDBOX_GUIDE if settings.sandbox else DESCRIPTION,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = Database(settings.db_path)
    install_error_handlers(app)
    document_error_shape(app)
    if settings.sandbox:
        app.include_router(sandbox.router)
    for module in (health, services, events, incidents, outbox):
        app.include_router(module.router)

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    def index() -> RedirectResponse:
        return RedirectResponse("/docs")

    return app
