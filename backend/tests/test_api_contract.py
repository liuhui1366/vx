import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
import pytest


async def login(client, code="dev_local_1"):
    response = await client.post("/api/v1/auth/wx-login", json={"code": code})
    assert response.status_code == 200, response.text
    return response.json()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


async def upload(client, headers, pdf):
    return await client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("paper.pdf", pdf, "application/pdf")},
    )


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == code
    assert body["error"]["message"]


async def run_job(app, job, attempt=1):
    from app.workers.arq_worker import parse_document

    assert job.function == "parse_document"
    await parse_document(
        {
            "settings": app.state.settings,
            "sessions": app.state.sessions,
            "http": app.state.http,
            "job_try": attempt,
        },
        job.user_id,
        job.doc_id,
    )


def frames(response):
    assert response.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert response.text.endswith("\n\n")
    return [
        json.loads(frame.removeprefix("data: "))
        for frame in response.text.split("\n\n")[:-1]
    ]


async def test_dev_login_is_idempotent_and_returns_a_valid_uuid4(backend):
    _, client, _ = backend
    first = await login(client)
    second = await login(client)
    other = await login(client, "dev_other")
    assert first.keys() == {"token", "expires_in", "user_id"}
    assert first["expires_in"] == 604800
    assert UUID(first["user_id"]).version == 4
    assert second["user_id"] == first["user_id"] != other["user_id"]
    response = await client.get(
        f"/api/v1/documents/{uuid4()}", headers=bearer(first["token"])
    )
    assert_error(response, 404, "DOC_NOT_FOUND")


@pytest.mark.parametrize("code", ["", "   ", 42, None])
async def test_invalid_login_payload_uses_error_envelope(backend, code):
    _, client, _ = backend
    response = await client.post("/api/v1/auth/wx-login", json={"code": code})
    assert_error(response, 422, "VALIDATION_ERROR")


async def test_missing_forged_and_expired_tokens_are_rejected(backend):
    app, client, _ = backend
    expired = jwt.encode(
        {"sub": str(uuid4()), "exp": datetime.now(UTC) - timedelta(seconds=1)},
        app.state.settings.jwt_secret,
        algorithm="HS256",
    )
    for headers in ({}, bearer("forged"), bearer(expired)):
        response = await client.get(f"/api/v1/documents/{uuid4()}", headers=headers)
        assert_error(response, 401, "UNAUTHORIZED")
    response = await client.post("/api/v1/documents")
    assert_error(response, 401, "UNAUTHORIZED")


async def test_upload_queue_worker_status_and_citations(backend, pdf):
    app, client, queue = backend
    headers = bearer((await login(client))["token"])
    response = await upload(client, headers, pdf)
    assert response.status_code == 202, response.text
    pending = response.json()
    assert set(pending) == {"doc_id", "title", "file_size", "status", "created_at"}
    assert pending["title"] == "paper.pdf"
    assert pending["file_size"] == len(pdf)
    assert pending["status"] == "PENDING"
    assert pending["created_at"].endswith("Z")
    assert UUID(pending["doc_id"]).version == 4
    path = f"/api/v1/documents/{pending['doc_id']}"
    status = (await client.get(path, headers=headers)).json()
    assert status["page_count"] is None and status["error_msg"] is None
    query = {"doc_id": pending["doc_id"], "query": "  Transformer translation BLEU  "}
    response = await client.post("/api/v1/chat/stream", headers=headers, json=query)
    assert_error(response, 409, "DOC_NOT_READY")

    await run_job(app, queue.jobs[0])
    await run_job(app, queue.jobs[0], attempt=2)
    ready = (await client.get(path, headers=headers)).json()
    assert set(ready) == set(pending) | {"page_count", "error_msg", "updated_at"}
    assert ready["status"] == "READY"
    assert ready["page_count"] == 2 and ready["error_msg"] is None
    assert ready["updated_at"].endswith("Z")

    response = await client.post("/api/v1/chat/stream", headers=headers, json=query)
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    delta, citations, done = frames(response)
    assert delta["type"] == "delta" and "[1]" in delta["content"]
    assert citations == {
        "type": "citations",
        "items": [
            {
                "index": 1,
                "doc_id": pending["doc_id"],
                "page_num": 2,
                "quote": "The Transformer improved translation by 4 BLEU.",
            }
        ],
    }
    assert done == {"type": "done"}

    query["query"] = "Saturn atmosphere composition"
    response = await client.post("/api/v1/chat/stream", headers=headers, json=query)
    delta, citations, done = frames(response)
    assert "[1]" not in delta["content"]
    assert citations == {"type": "citations", "items": []}
    assert done == {"type": "done"}


async def test_foreign_documents_are_indistinguishable_from_missing_ones(backend, pdf):
    _, client, _ = backend
    owner = bearer((await login(client))["token"])
    stranger = bearer((await login(client, "dev_other"))["token"])
    doc_id = (await upload(client, owner, pdf)).json()["doc_id"]
    for other_id in (doc_id, str(uuid4())):
        response = await client.get(f"/api/v1/documents/{other_id}", headers=stranger)
        assert_error(response, 404, "DOC_NOT_FOUND")
        response = await client.post(
            "/api/v1/chat/stream",
            headers=stranger,
            json={
                "doc_id": other_id,
                "query": "Transformer",
            },
        )
        assert_error(response, 404, "DOC_NOT_FOUND")


@pytest.mark.parametrize(
    ("filename", "content", "mime", "status", "code"),
    [
        ("wrong.txt", b"%PDF-example", "application/pdf", 400, "INVALID_FILE_TYPE"),
        ("wrong.pdf", b"not a pdf", "application/pdf", 400, "INVALID_FILE_TYPE"),
        ("wrong.pdf", b"%PDF-example", "image/png", 400, "INVALID_FILE_TYPE"),
        (
            "huge.pdf",
            b"%PDF-" + b"x" * 1048576,
            "application/pdf",
            413,
            "FILE_TOO_LARGE",
        ),
    ],
)
async def test_invalid_upload_is_never_queued(
    backend, filename, content, mime, status, code
):
    _, client, queue = backend
    headers = bearer((await login(client))["token"])
    response = await client.post(
        "/api/v1/documents",
        headers=headers,
        files={
            "file": (filename, content, mime),
        },
    )
    assert_error(response, status, code)
    assert queue.jobs == []


async def test_oversized_multipart_stops_reading_the_request(backend):
    _, client, queue = backend
    headers = bearer((await login(client))["token"])
    headers["Content-Type"] = "multipart/form-data; boundary=pdf-file"

    async def data():
        yield (
            b'--pdf-file\r\nContent-Disposition: form-data; name="file"; filename="paper.pdf"\r\n'
            b"Content-Type: application/pdf\r\n\r\n%PDF-"
        )
        yield b"x" * (1100 * 1024)
        raise AssertionError("The server continued reading past the upload limit")

    response = await client.post("/api/v1/documents", headers=headers, content=data())
    assert_error(response, 413, "FILE_TOO_LARGE")
    assert queue.jobs == []


async def test_corrupt_pdf_transitions_from_pending_to_failed(backend):
    app, client, queue = backend
    headers = bearer((await login(client))["token"])
    pending = await upload(client, headers, b"%PDF-corrupt")
    assert pending.status_code == 202
    await run_job(app, queue.jobs[0])
    response = await client.get(
        f"/api/v1/documents/{pending.json()['doc_id']}", headers=headers
    )
    assert response.json()["status"] == "FAILED"
    assert response.json()["error_msg"]


async def test_enqueue_failure_returns_json_500_and_cleans_up_file(backend, pdf):
    app, client, queue = backend
    headers = bearer((await login(client))["token"])
    queue.unavailable = True
    response = await upload(client, headers, pdf)
    assert_error(response, 500, "INTERNAL_ERROR")
    assert not list(app.state.settings.local_upload_dir.glob("*.pdf"))


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"doc_id": "invalid", "query": "text"},
        {"doc_id": str(uuid4()), "query": "  "},
        {"doc_id": str(uuid4()), "query": "x" * 1001},
    ],
)
async def test_chat_validation_errors_are_json_before_sse(backend, body):
    _, client, _ = backend
    headers = bearer((await login(client))["token"])
    response = await client.post("/api/v1/chat/stream", headers=headers, json=body)
    assert_error(response, 422, "VALIDATION_ERROR")
