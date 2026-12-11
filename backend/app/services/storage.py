import asyncio
import shutil
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from app.core.config import Settings


def upload_path(settings: Settings, user_id: UUID, doc_id: UUID) -> Path:
    return settings.local_upload_dir / f"{user_id}-{doc_id}.pdf"


def _copy_pdf(source: BinaryIO, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as target:
        shutil.copyfileobj(source, target)


async def save_pdf(source: BinaryIO, path: Path):
    await asyncio.to_thread(_copy_pdf, source, path)


async def remove_pdf(path: Path):
    await asyncio.to_thread(path.unlink, missing_ok=True)
