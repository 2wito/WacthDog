import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import system_api
from app.config import Settings
from app.container import Container
from app.error_handlers import add_error_handlers
from app.modules.alerts.adapters import api as alerts_api
from app.modules.events.adapters import api as events_api
from app.modules.health.adapters import api as health_api
from app.modules.junction.adapters import api as junction_api
from app.modules.telemetry.adapters import api as telemetry_api
from app.modules.thresholds.adapters import api as thresholds_api
from app.shared.api_security import ApiKeys
from app.shared.body_limit import BodyLimitMiddleware
from app.shared.clock import Clock
from app.shared.system_clock import SystemClock
from app.ui import router as ui

logger = logging.getLogger(__name__)
MAX_BODY_BYTES = 16 * 1024


def create_app(settings: Settings | None = None, clock: Clock | None = None) -> FastAPI:
    """Run with: uvicorn app.main:create_app --factory"""
    settings = settings or Settings()  # type: ignore[call-arg]
    container = Container(settings, clock or SystemClock())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await container.start()
        try:
            yield
        finally:
            await container.stop()

    app = FastAPI(title="Edge Watchdog & Telemetry Health", lifespan=lifespan)
    app.state.container = container
    app.add_middleware(BodyLimitMiddleware, max_bytes=MAX_BODY_BYTES)
    add_error_handlers(app)
    _add_routes(app, container, settings)
    return app


def _add_routes(app: FastAPI, container: Container, settings: Settings) -> None:
    keys = ApiKeys(
        admin=settings.admin_api_key.get_secret_value(),
        sensor=settings.sensor_api_key.get_secret_value(),
        open_access=settings.open_access,
    )
    if settings.open_access:
        logger.warning("OPEN ACCESS: API keys are not checked, for local use only")
    app.include_router(ui.create_router())
    app.include_router(telemetry_api.create_router(container.telemetry, keys))
    app.include_router(
        health_api.create_router(container.telemetry, container.health, keys)
    )
    app.include_router(alerts_api.create_router(container.alerts, keys))
    app.include_router(junction_api.create_router(container.junction, keys))
    app.include_router(events_api.create_router(container.events, keys))
    app.include_router(thresholds_api.create_router(container.thresholds, keys))
    app.include_router(
        system_api.create_router(
            container.junction, container.writer, container.watchdog
        )
    )
