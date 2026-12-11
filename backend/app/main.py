from contextlib import asynccontextmanager

import httpx
from arq.connections import ArqRedis
from fastapi import FastAPI

from app.api.v1 import auth, chat, documents
from app.core.config import Settings
from app.core.errors import register_error_handlers
from app.models.db import connect


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings or Settings()
        engine, app.state.sessions = connect(app.state.settings)
        app.state.engine = engine
        queue = ArqRedis.from_url(app.state.settings.redis_url, socket_timeout=5)
        app.state.queue = queue
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                app.state.http = client
                yield
        finally:
            await queue.aclose()
            await engine.dispose()

    app = FastAPI(
        title="vx PDF API",
        version="1.0",
        lifespan=lifespan,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    register_error_handlers(app)
    for router in (auth.router, documents.router, chat.router):
        app.include_router(router, prefix="/api/v1")
    return app


app = create_app()
