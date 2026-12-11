import logging
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

import httpx
from sqlalchemy import func, select

from app.core.config import Settings
from app.models.schema import SEARCH_CONFIG, SEARCH_VECTOR, Chunk
from app.services.embeddings import embed
from app.services.parser import terms

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Source:
    chunk_id: int
    page_num: int
    content: str


async def retrieve(
    sessions,
    settings: Settings,
    client: httpx.AsyncClient,
    user_id: UUID,
    doc_id: UUID,
    query: str,
) -> list[Source]:
    keywords = set(terms(query))
    if not keywords:
        return []

    chunks = select(Chunk.id, Chunk.page_num, Chunk.content).where(
        Chunk.user_id == user_id,
        Chunk.doc_id == doc_id,
    )
    async with sessions() as session:
        if session.get_bind().dialect.name != "postgresql":
            rows = (await session.execute(chunks)).all()
            scored = [
                (len(keywords.intersection(terms(row.content))), row) for row in rows
            ]
            scored.sort(key=lambda candidate: (-candidate[0], candidate[1].id))
            return [Source(*row) for score, row in scored[:5] if score]

        # The token pattern only admits ASCII letters/digits and CJK characters.
        tsquery = func.to_tsquery(SEARCH_CONFIG, " | ".join(sorted(keywords)))
        text_rank = func.ts_rank_cd(SEARCH_VECTOR, tsquery)
        ranked = [
            (
                await session.execute(
                    chunks.where(SEARCH_VECTOR.op("@@")(tsquery))
                    .order_by(text_rank.desc(), Chunk.id)
                    .limit(12)
                )
            ).all()
        ]

    if settings.provider_key and settings.embedding_model.strip():
        try:
            (query_vector,) = await embed([query], settings, client)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            logger.warning("Query embedding unavailable; using full-text retrieval")
        else:
            async with sessions() as session:
                ranked.append(
                    (
                        await session.execute(
                            chunks.where(Chunk.embedding.is_not(None))
                            .order_by(
                                Chunk.embedding.cosine_distance(query_vector), Chunk.id
                            )
                            .limit(12)
                        )
                    ).all()
                )

    scores = defaultdict(float)
    sources = {}
    for rows in ranked:
        for rank, row in enumerate(rows, start=1):
            scores[row.id] += 1 / (60 + rank)
            sources[row.id] = Source(*row)
    return [sources[key] for key in sorted(scores, key=scores.get, reverse=True)[:5]]
