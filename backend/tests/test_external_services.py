import asyncio
import json

import httpx
import pytest

from app.services.embeddings import embed
from tests.test_api_contract import assert_error, bearer, frames, login, run_job, upload


async def test_embedding_results_are_matched_to_pdf_chunks_by_index(backend):
    app, _, _ = backend
    settings = app.state.settings
    settings.llm_api_key = "test-embedding-key"
    first = [1.0] + [0.0] * 1535
    second = [0.0, 1.0] + [0.0] * 1534

    def embedding_api(request):
        assert request.url.path == "/v1/embeddings"
        payload = json.loads(request.content)
        assert payload["input"] == ["first page", "second page"]
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": second},
                    {"index": 0, "embedding": first},
                ]
            },
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(embedding_api)
    ) as upstream:
        assert await embed(["first page", "second page"], settings, upstream) == [
            first,
            second,
        ]


async def test_embedding_rejects_vectors_incompatible_with_database_index(backend):
    app, _, _ = backend
    app.state.settings.llm_api_key = "test-embedding-key"

    def embedding_api(request):
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(embedding_api)
    ) as upstream:
        with pytest.raises(ValueError, match="1536-dimensional"):
            await embed(["first page"], app.state.settings, upstream)


async def test_real_wechat_path_reuses_openid_and_handles_rejected_codes(backend):
    app, client, _ = backend
    app.state.settings.app_env = "prod"
    app.state.settings.wx_appid = "test-app"
    app.state.settings.wx_secret = "test-secret"

    def wechat(request):
        assert request.url.host == "api.weixin.qq.com"
        assert request.url.path == "/sns/jscode2session"
        assert request.url.params["appid"] == "test-app"
        assert request.url.params["grant_type"] == "authorization_code"
        if request.url.params["js_code"] in ("valid-1", "valid-2"):
            return httpx.Response(
                200, json={"openid": "user-open-id", "session_key": "unused"}
            )
        return httpx.Response(200, json={"errcode": 40029, "errmsg": "invalid code"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(wechat)) as upstream:
        app.state.http = upstream
        first = await login(client, "valid-1")
        second = await login(client, "valid-2")
        assert first["user_id"] == second["user_id"]
        response = await client.post("/api/v1/auth/wx-login", json={"code": "dev_fake"})
        assert_error(response, 401, "WX_LOGIN_FAILED")


async def ready_request(backend, pdf):
    app, client, queue = backend
    headers = bearer((await login(client))["token"])
    response = await upload(client, headers, pdf)
    await run_job(app, queue.jobs[0])
    return (
        app,
        client,
        headers,
        {"doc_id": response.json()["doc_id"], "query": "Transformer BLEU"},
    )


async def test_model_answer_stream_resolves_only_real_citations(backend, pdf):
    app, client, headers, body = await ready_request(backend, pdf)
    app.state.settings.llm_api_key = "test-model-key"

    def model(request):
        assert request.url.path == "/v1/chat/completions"
        payload = json.loads(request.content)
        assert payload["stream"] is True
        assert "improved translation by 4 BLEU" in payload["messages"][-1]["content"]
        events = [
            {
                "choices": [
                    {"delta": {"content": '{"answer":"提升了'}, "finish_reason": None}
                ]
            },
            {
                "choices": [
                    {
                        "delta": {"content": ' 4 BLEU。","sources":[1]}\n'},
                        "finish_reason": None,
                    }
                ]
            },
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        ]
        response = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
        return httpx.Response(200, text=response + "data: [DONE]\n\n")

    async with httpx.AsyncClient(transport=httpx.MockTransport(model)) as upstream:
        app.state.http = upstream
        result = await client.post("/api/v1/chat/stream", headers=headers, json=body)

    delta, citations, done = frames(result)
    assert delta["content"] == "提升了 4 BLEU。[1]"
    assert citations["items"][0]["page_num"] == 2
    assert done == {"type": "done"}


async def test_model_timeout_is_terminal_sse_error(backend, pdf):
    app, client, headers, body = await ready_request(backend, pdf)
    app.state.settings.llm_api_key = "test-model-key"

    def model(request):
        raise httpx.ReadTimeout("test timeout", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(model)) as upstream:
        app.state.http = upstream
        result = await client.post("/api/v1/chat/stream", headers=headers, json=body)

    assert result.status_code == 200
    (error,) = frames(result)
    assert error["type"] == "error" and error["code"] == "INTERNAL_ERROR"


@pytest.mark.parametrize("asgi_version", ["2.3", "2.4"])
async def test_client_disconnect_closes_upstream_stream(backend, pdf, asgi_version):
    app, _, headers, body = await ready_request(backend, pdf)
    app.state.settings.llm_api_key = "test-model-key"
    started = asyncio.Event()
    closed = asyncio.Event()

    class WaitingModel(httpx.AsyncByteStream):
        async def __aiter__(self):
            started.set()
            await asyncio.Future()
            yield b""

        async def aclose(self):
            await asyncio.sleep(0)
            closed.set()

    def model(request):
        return httpx.Response(200, stream=WaitingModel())

    sent_request = False

    async def receive():
        nonlocal sent_request
        if not sent_request:
            sent_request = True
            return {"type": "http.request", "body": json.dumps(body).encode()}
        await started.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            assert message["status"] == 200

    headers = {**headers, "Content-Type": "application/json"}
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": asgi_version},
        "method": "POST",
        "path": "/api/v1/chat/stream",
        "query_string": b"",
        "headers": [
            (key.lower().encode(), value.encode()) for key, value in headers.items()
        ],
    }
    async with httpx.AsyncClient(transport=httpx.MockTransport(model)) as upstream:
        app.state.http = upstream
        await asyncio.wait_for(app(scope, receive, send), timeout=2)

    assert closed.is_set()
