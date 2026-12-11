from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    literal_column,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.config import EMBEDDING_DIMENSIONS


class Base(DeclarativeBase):
    pass


class Status(StrEnum):
    PENDING = "PENDING"
    PARSING = "PARSING"
    READY = "READY"
    FAILED = "FAILED"


def utc_now() -> datetime:
    return datetime.now(UTC)


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    identity: Mapped[str] = mapped_column(Text, unique=True)


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("user_id", "id"),
        CheckConstraint("status IN ('PENDING', 'PARSING', 'READY', 'FAILED')"),
        CheckConstraint(
            "status <> 'READY' OR (page_count IS NOT NULL AND page_count > 0)"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(200))
    file_size: Mapped[int]
    page_count: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(8), default=Status.PENDING)
    error_msg: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id", "doc_id"],
            ["documents.user_id", "documents.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("page_num >= 1"),
        Index("ix_chunks_user_doc", "user_id", "doc_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(Uuid)
    doc_id: Mapped[UUID] = mapped_column(Uuid)
    page_num: Mapped[int]
    content: Mapped[str] = mapped_column(Text)
    search_text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(EMBEDDING_DIMENSIONS).with_variant(JSON(none_as_null=True), "sqlite"),
    )


SEARCH_CONFIG = literal_column("'simple'")
SEARCH_VECTOR = func.to_tsvector(SEARCH_CONFIG, Chunk.search_text)
Chunk.__table__.append_constraint(
    Index("ix_chunks_search", SEARCH_VECTOR, postgresql_using="gin").ddl_if(
        dialect="postgresql"
    ),
)
CHUNK_VECTOR_INDEX = Index(
    "ix_chunks_embedding",
    Chunk.embedding,
    postgresql_using="hnsw",
    postgresql_ops={"embedding": "vector_cosine_ops"},
).ddl_if(dialect="postgresql")
