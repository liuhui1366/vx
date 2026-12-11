import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from pydantic import UUID4, BaseModel, field_serializer
from sqlalchemy import update
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.core.errors import ApiError
from app.core.security import CurrentUser
from app.models.db import Session, owned_document
from app.models.schema import Document, Status, utc_now
from app.services.storage import remove_pdf, save_pdf, upload_path

router = APIRouter()
logger = logging.getLogger(__name__)


def utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


class UploadResponse(BaseModel):
    doc_id: UUID
    title: str
    file_size: int
    status: Status
    created_at: datetime

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> str:
        return utc_iso(value)


class DocumentResponse(UploadResponse):
    page_count: int | None
    error_msg: str | None
    updated_at: datetime

    @field_serializer("updated_at")
    def serialize_updated_at(self, value: datetime) -> str:
        return utc_iso(value)


def invalid_form() -> ApiError:
    return ApiError(422, "VALIDATION_ERROR", "请通过 multipart/form-data 上传 PDF")


class UploadLimitExceeded(MultiPartException):
    pass


async def limited_upload(request: Request, body_limit: int):
    received = 0
    async for data in request.stream():
        received += len(data)
        if received > body_limit:
            raise UploadLimitExceeded("Multipart body too large")
        yield data


@router.post(
    "/documents",
    status_code=202,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {
                            "file": {"type": "string", "format": "binary"},
                            "title": {
                                "type": "string",
                                "minLength": 1,
                                "maxLength": 200,
                            },
                        },
                    }
                }
            },
        },
    },
)
async def upload_document(
    request: Request, user_id: CurrentUser, session: Session
) -> UploadResponse:
    settings = request.app.state.settings
    content_type = (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
    )
    if content_type != "multipart/form-data":
        raise invalid_form()

    doc_id = uuid4()
    path = upload_path(settings, user_id, doc_id)
    file_limit = settings.max_upload_mb * 1024 * 1024
    file_too_large = ApiError(
        413, "FILE_TOO_LARGE", f"文件不可超过 {settings.max_upload_mb} MB"
    )
    # Limit the entire request while allowing space for the multipart headers and title.
    try:
        form = await MultiPartParser(
            request.headers,
            limited_upload(request, file_limit + 65536),
            max_files=1,
            max_fields=1,
            max_part_size=4096,
        ).parse()
    except UploadLimitExceeded as exc:
        raise file_too_large from exc
    except MultiPartException as exc:
        raise invalid_form() from exc

    try:
        file = form.get("file")
        if not isinstance(file, UploadFile) or not file.filename or file.size is None:
            raise invalid_form()
        filename = file.filename.replace("\\", "/").rsplit("/", 1)[-1]
        title = form.get("title", filename[:200])
        if (
            not isinstance(title, str)
            or not 1 <= len(title.strip()) <= 200
            or "\x00" in title
        ):
            raise ApiError(422, "VALIDATION_ERROR", "标题须为 1 到 200 个字符")
        if file.size > file_limit:
            raise file_too_large
        mime = (file.content_type or "").partition(";")[0].strip().lower()
        if (
            not filename.lower().endswith(".pdf")
            or mime not in {"application/pdf", "application/octet-stream"}
            or await file.read(5) != b"%PDF-"
        ):
            raise ApiError(400, "INVALID_FILE_TYPE", "仅支持有效的 PDF 文件")

        await file.seek(0)
        try:
            await save_pdf(file.file, path)
            document = Document(
                id=doc_id, user_id=user_id, title=title.strip(), file_size=file.size
            )
            session.add(document)
            await session.commit()
        except Exception:
            await remove_pdf(path)
            raise
    finally:
        await form.close()

    try:
        job = await request.app.state.queue.enqueue_job(
            "parse_document",
            str(user_id),
            str(doc_id),
            _job_id=f"parse:{user_id}:{doc_id}",
        )
        if job is None:
            raise RuntimeError("Parse job was not queued")
    except Exception:
        logger.exception("Unable to enqueue document %s", doc_id)
        # If Redis received the job before dropping the connection, leave any active worker alone.
        updated = await session.execute(
            update(Document)
            .where(
                Document.user_id == user_id,
                Document.id == doc_id,
                Document.status == Status.PENDING,
            )
            .values(
                status=Status.FAILED,
                error_msg="无法提交解析任务，请重新上传",
                updated_at=utc_now(),
            )
            .returning(Document.id),
        )
        failed = updated.scalar_one_or_none() is not None
        await session.commit()
        if failed:
            await remove_pdf(path)
            raise ApiError(
                500, "INTERNAL_ERROR", "无法提交解析任务，请重新上传"
            ) from None

    return UploadResponse(
        doc_id=doc_id,
        title=document.title,
        file_size=document.file_size,
        status=Status.PENDING,
        created_at=document.created_at,
    )


@router.get("/documents/{doc_id}")
async def document_status(
    doc_id: UUID4, user_id: CurrentUser, session: Session
) -> DocumentResponse:
    document = await owned_document(session, user_id, doc_id)
    return DocumentResponse(
        doc_id=document.id,
        title=document.title,
        file_size=document.file_size,
        status=document.status,
        page_count=document.page_count,
        error_msg=document.error_msg,
        created_at=document.created_at,
        updated_at=document.updated_at,
    )
