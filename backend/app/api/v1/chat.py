import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import UUID4, BaseModel, StringConstraints

from app.core.errors import ApiError
from app.core.security import CurrentUser
from app.models.db import Session, owned_document
from app.models.schema import Status
from app.services.generator import CITATION, REFUSAL, model_answers
from app.services.retriever import retrieve

router = APIRouter()
logger = logging.getLogger(__name__)


class ChatRequest(BaseModel):
    doc_id: UUID4
    query: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=1000, strict=True
        ),
    ]


class LiveStream(StreamingResponse):
    async def __call__(self, scope, receive, send):
        # Listen even before the first delta, when the model could still be waiting on I/O.
        async def send_body():
            try:
                await self.stream_response(send)
            except OSError:
                pass  # The connection closed during send.
            finally:
                await self.body_iterator.aclose()

        streaming = asyncio.create_task(send_body())
        disconnected = asyncio.create_task(self.listen_for_disconnect(receive))
        tasks = (streaming, disconnected)
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


def frame(event_type: str, **fields) -> str:
    return f"data: {json.dumps({'type': event_type, **fields}, ensure_ascii=False, separators=(',', ':'))}\n\n"


async def stream_answer(
    request: Request, user_id: UUID, body: ChatRequest
) -> AsyncIterator[str]:
    state = request.app.state
    citations = {}
    try:
        async with asyncio.timeout(120):
            sources = await retrieve(
                state.sessions,
                state.settings,
                state.http,
                user_id,
                body.doc_id,
                body.query,
            )
            if sources and state.settings.provider_key:
                async with aclosing(
                    model_answers(state.settings, state.http, body.query, sources)
                ) as answers:
                    async for answer in answers:
                        if not answer.answer:
                            break
                        separator = "\n" if citations else ""
                        marks = []
                        for source_index in dict.fromkeys(answer.sources):
                            source = sources[source_index - 1]
                            citation = citations.setdefault(
                                source_index,
                                {
                                    "index": len(citations) + 1,
                                    "doc_id": str(body.doc_id),
                                    "page_num": source.page_num,
                                    "quote": source.content,
                                },
                            )
                            marks.append(f"[{citation['index']}]")
                        yield frame(
                            "delta", content=separator + answer.answer + "".join(marks)
                        )
            elif sources:
                source = sources[0]
                citations[1] = {
                    "index": 1,
                    "doc_id": str(body.doc_id),
                    "page_num": source.page_num,
                    "quote": source.content,
                }
                preview = CITATION.sub(
                    lambda match: f"［{match[0][1:-1]}］", source.content
                )
                yield frame("delta", content=f"文档中的相关原文：{preview}[1]")

        if not citations:
            yield frame("delta", content=REFUSAL)
        yield frame("citations", items=list(citations.values()))
        yield frame("done")
    except asyncio.CancelledError:
        raise
    except (TimeoutError, httpx.TimeoutException):
        yield frame("error", code="INTERNAL_ERROR", message="模型响应超时，请稍后重试")
    except Exception:
        logger.exception("Unable to stream answer for document %s", body.doc_id)
        yield frame("error", code="INTERNAL_ERROR", message="生成回答失败，请稍后重试")


@router.post(
    "/chat/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def chat_stream(
    body: ChatRequest, request: Request, user_id: CurrentUser, session: Session
) -> StreamingResponse:
    document = await owned_document(session, user_id, body.doc_id)
    if document.status != Status.READY:
        raise ApiError(409, "DOC_NOT_READY", "文档尚未解析完成，请稍后重试")
    await session.close()
    return LiveStream(
        stream_answer(request, user_id, body),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
