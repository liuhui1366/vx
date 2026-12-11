import asyncio
import logging
from typing import ClassVar
from uuid import UUID

import httpx
from arq.connections import RedisSettings
from sqlalchemy import delete, update

from app.core.config import Settings
from app.models.db import connect
from app.models.schema import Chunk, Document, Status, utc_now
from app.services.embeddings import embed
from app.services.parser import ParseError, parse_pdf, terms
from app.services.storage import upload_path

logger = logging.getLogger(__name__)


async def parse_document(ctx, raw_user_id: str, raw_doc_id: str):
    user_id, doc_id = UUID(raw_user_id), UUID(raw_doc_id)
    settings, sessions, client = ctx["settings"], ctx["sessions"], ctx["http"]
    document = update(Document).where(
        Document.user_id == user_id, Document.id == doc_id
    )
    claimable = [Status.PENDING]
    if ctx.get("job_try", 1) > 1:
        # ARQ can resume a job left PARSING when its previous worker stopped.
        claimable.append(Status.PARSING)
    async with sessions.begin() as session:
        claimed = await session.scalar(
            document.where(Document.status.in_(claimable))
            .values(status=Status.PARSING, updated_at=utc_now())
            .returning(Document.id),
        )
    if claimed is None:
        return

    try:
        async with asyncio.timeout(180):
            page_count, pages = await asyncio.to_thread(
                parse_pdf, upload_path(settings, user_id, doc_id)
            )
            embeddings = [None] * len(pages)
            if (
                settings.provider_key
                and settings.embedding_model.strip()
                and sessions.kw["bind"].dialect.name == "postgresql"
            ):
                try:
                    embeddings = await embed(
                        [content for _, content in pages], settings, client
                    )
                except (httpx.HTTPError, ValueError, KeyError, TypeError):
                    logger.warning(
                        "Embedding unavailable for document %s; using full-text indexing",
                        doc_id,
                    )

            async with sessions.begin() as session:
                await session.execute(
                    delete(Chunk).where(
                        Chunk.user_id == user_id, Chunk.doc_id == doc_id
                    )
                )
                session.add_all(
                    [
                        Chunk(
                            user_id=user_id,
                            doc_id=doc_id,
                            page_num=page_num,
                            content=content,
                            search_text=" ".join(terms(content)),
                            embedding=vector,
                        )
                        for (page_num, content), vector in zip(
                            pages, embeddings, strict=True
                        )
                    ]
                )
                await session.execute(
                    document.values(
                        status=Status.READY,
                        page_count=page_count,
                        error_msg=None,
                        updated_at=utc_now(),
                    )
                )
    except ParseError as exc:
        await mark_failed(sessions, document, str(exc))
    except Exception:
        logger.exception("Parsing failed for document %s", doc_id)
        await mark_failed(sessions, document, "文档解析失败，请稍后重试")


async def mark_failed(sessions, document, message: str):
    async with sessions.begin() as session:
        await session.execute(
            document.where(Document.status == Status.PARSING).values(
                status=Status.FAILED,
                error_msg=message,
                updated_at=utc_now(),
            )
        )


async def startup(ctx):
    settings = Settings()
    engine, sessions = connect(settings)
    ctx.update(
        settings=settings,
        engine=engine,
        sessions=sessions,
        http=httpx.AsyncClient(timeout=30.0),
    )


async def shutdown(ctx):
    await ctx["http"].aclose()
    await ctx["engine"].dispose()


class WorkerSettings:
    functions: ClassVar = [parse_document]
    redis_settings = RedisSettings.from_dsn(Settings().redis_url)
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = 2
    job_timeout = 210
