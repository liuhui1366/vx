import asyncio
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.schema import CreateIndex

from app.core.config import Settings
from app.core.errors import ApiError
from app.models.schema import CHUNK_VECTOR_INDEX, Base, Document


def connect(settings: Settings) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        settings.database_url, pool_pre_ping=True, hide_parameters=True
    )
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine.sync_engine, "connect")
        def enable_foreign_keys(connection, record):
            connection.execute("PRAGMA foreign_keys=ON")

    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def create_schema(engine: AsyncEngine):
    async with engine.begin() as connection:
        if engine.dialect.name == "postgresql":
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await connection.run_sync(Base.metadata.create_all)
        if engine.dialect.name == "postgresql":
            # create_all skips indexes on tables already initialized by earlier versions.
            await connection.execute(
                CreateIndex(CHUNK_VECTOR_INDEX, if_not_exists=True)
            )


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessions() as session:
        yield session


Session = Annotated[AsyncSession, Depends(get_session)]


async def owned_document(
    session: AsyncSession, user_id: UUID, doc_id: UUID
) -> Document:
    document = await session.scalar(
        select(Document).where(Document.user_id == user_id, Document.id == doc_id),
    )
    if document is None:
        raise ApiError(404, "DOC_NOT_FOUND", "文档不存在")
    return document


async def initialize():
    engine, _ = connect(Settings())
    try:
        await create_schema(engine)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(initialize())
