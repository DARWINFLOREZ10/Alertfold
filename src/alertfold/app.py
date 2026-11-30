import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from . import __version__
from .bootstrap import ensure_tenant
from .config import Settings
from .db import Database
from .errors import install_error_handlers
from .log import configure_logging
from .routes import events, health, incidents, outbox, services
from .worker import run_embedded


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
    app = FastAPI(title="Alertfold", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.db = Database(settings.db_path)
    install_error_handlers(app)
    for module in (health, services, events, incidents, outbox):
        app.include_router(module.router)

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    def index() -> RedirectResponse:
        return RedirectResponse("/docs")

    return app
