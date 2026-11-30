from fastapi import FastAPI

from . import __version__
from .config import Settings
from .db import Database
from .errors import install_error_handlers
from .log import configure_logging
from .routes import events, health, incidents, outbox, services


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging(settings.log_level)
    app = FastAPI(title="Alertfold", version=__version__)
    app.state.settings = settings
    app.state.db = Database(settings.db_path)
    install_error_handlers(app)
    for module in (health, services, events, incidents, outbox):
        app.include_router(module.router)
    return app
