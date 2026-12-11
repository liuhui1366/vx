from dataclasses import dataclass

import httpx
import pymupdf
import pytest


@dataclass
class PendingJob:
    function: str
    user_id: str
    doc_id: str


class RecordingQueue:
    def __init__(self):
        self.jobs = []
        self.unavailable = False

    async def enqueue_job(self, function, user_id, doc_id, *, _job_id):
        if self.unavailable:
            raise ConnectionError("test queue unavailable")
        self.jobs.append(PendingJob(function, user_id, doc_id))
        return object()


@pytest.fixture
def pdf():
    with pymupdf.open() as doc:
        doc.new_page().insert_text((60, 72), "The experiment used a control group.")
        doc.new_page().insert_text(
            (60, 72), "The Transformer improved translation by 4 BLEU."
        )
        return doc.tobytes()


@pytest.fixture
async def backend(tmp_path):
    from app.core.config import Settings
    from app.main import create_app
    from app.models.db import create_schema

    settings = Settings(
        _env_file=None,
        app_env="dev",
        jwt_secret="test-secret-with-at-least-32-bytes",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'db.sqlite').as_posix()}",
        local_upload_dir=tmp_path / "uploads",
        llm_api_key="",
        max_upload_mb=1,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        await create_schema(app.state.engine)
        queue = RecordingQueue()
        app.state.queue = queue
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            yield app, client, queue
