from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel, StringConstraints
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.security import issue_token, wechat_identity
from app.models.db import Session
from app.models.schema import User

router = APIRouter()


class LoginRequest(BaseModel):
    code: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, strict=True)
    ]


class LoginResponse(BaseModel):
    token: str
    expires_in: int
    user_id: UUID


@router.post("/auth/wx-login")
async def wx_login(
    body: LoginRequest, request: Request, session: Session
) -> LoginResponse:
    settings = request.app.state.settings
    identity = await wechat_identity(body.code, settings, request.app.state.http)
    insert = sqlite_insert if session.get_bind().dialect.name == "sqlite" else pg_insert
    await session.execute(
        insert(User)
        .values(id=uuid4(), identity=identity)
        .on_conflict_do_nothing(
            index_elements=[User.identity],
        ),
    )
    user_id = (
        await session.execute(select(User.id).where(User.identity == identity))
    ).scalar_one()
    await session.commit()
    return LoginResponse(
        token=issue_token(user_id, settings),
        expires_in=settings.jwt_expire_seconds,
        user_id=user_id,
    )
