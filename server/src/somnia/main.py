"""FastAPI application factory and somnia-api entrypoint."""

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from psycopg import Error
from psycopg_pool import ConnectionPool

from somnia.auth.dependencies import (
    dashboard_database_dependency,
    scoped_dependency,
    user_database_dependency,
)
from somnia.config import ApiSettings, ProviderSettings
from somnia.database import Conn
from somnia.ingestion.router import build_ingestion_router
from somnia.memories.curation_router import build_curation_router
from somnia.memories.inference import OpenAiEmbedder, embedding_client
from somnia.memories.models import Embedder
from somnia.memories.router import build_management_router
from somnia.retrieval.router import build_context_router, utc_now
from somnia.sessions.router import build_sessions_router
from somnia.sessions.tasks_router import build_tasks_router


def create_app(
    settings: ApiSettings,
    embedder: Embedder,
    clock: Callable[[], datetime] = utc_now,
    *,
    auth_transport: httpx.BaseTransport | None = None,
) -> FastAPI:
    pool: ConnectionPool[Conn] = ConnectionPool(
        settings.api_database_url.get_secret_value(),
        max_size=settings.pool_max_size,
        kwargs={"autocommit": True},
        open=False,
    )

    auth_client = None
    if settings.supabase_url and settings.supabase_publishable_key:
        auth_client = httpx.Client(
            base_url=f"{str(settings.supabase_url).rstrip('/')}/auth/v1/",
            headers={"apikey": settings.supabase_publishable_key.get_secret_value()},
            transport=auth_transport,
            timeout=5.0,
        )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            pool.open(wait=True)
            yield
        finally:
            pool.close()
            if auth_client is not None:
                auth_client.close()

    app = FastAPI(title="somnia", version="0.1.0", lifespan=lifespan)
    scoped = scoped_dependency(pool)
    app.include_router(build_sessions_router(scoped))
    app.include_router(build_ingestion_router(scoped))
    app.include_router(build_tasks_router(scoped))
    user_db = user_database_dependency(pool, scoped, auth_client)
    dashboard_db = dashboard_database_dependency(pool, auth_client)
    management = build_management_router(user_db, dashboard_db, settings)
    app.include_router(management, prefix="/v1")
    app.include_router(management, prefix="/v1/admin", include_in_schema=False)
    curation = build_curation_router(user_db, embedder)
    app.include_router(curation, prefix="/v1")
    app.include_router(curation, prefix="/v1/admin", include_in_schema=False)
    app.include_router(build_context_router(user_db, embedder, settings, clock))

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        try:
            with pool.connection(timeout=1) as conn:
                conn.execute("select 1")
        except Error as exc:
            raise HTTPException(503, "database unavailable") from exc
        return {"status": "ok"}

    return app


def main() -> None:
    try:
        port = int(os.environ.get("PORT", "8000"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise SystemExit("PORT must be an integer between 1 and 65535") from None

    settings = ApiSettings()
    if settings.supabase_url is None or settings.supabase_publishable_key is None:
        raise SystemExit("SOMNIA_SUPABASE_URL and SOMNIA_SUPABASE_PUBLISHABLE_KEY are required")
    provider = ProviderSettings()
    host = os.environ.get("SOMNIA_HOST", "127.0.0.1")
    with embedding_client(provider) as client:
        uvicorn.run(
            create_app(settings, OpenAiEmbedder(client, provider.embedding_model)),
            host=host,
            port=port,
            workers=1,
        )
