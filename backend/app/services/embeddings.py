import math

import httpx

from app.core.config import EMBEDDING_DIMENSIONS, Settings


async def embed(
    texts: list[str], settings: Settings, client: httpx.AsyncClient
) -> list[list[float]]:
    vectors = []
    for start in range(0, len(texts), 64):
        batch = texts[start : start + 64]
        response = await client.post(
            f"{settings.llm_base_url.rstrip('/')}/embeddings",
            headers={"Authorization": f"Bearer {settings.provider_key}"},
            json={"model": settings.embedding_model, "input": batch},
        )
        response.raise_for_status()
        data = sorted(response.json()["data"], key=lambda item: item["index"])
        if [item["index"] for item in data] != list(range(len(batch))):
            raise ValueError("Embedding provider returned invalid indexes")
        for item in data:
            vector = item["embedding"]
            if len(vector) != EMBEDDING_DIMENSIONS or not all(
                map(math.isfinite, vector)
            ):
                raise ValueError(
                    f"Embedding model must provide finite {EMBEDDING_DIMENSIONS}-dimensional vectors"
                )
            vectors.append(vector)
    return vectors
