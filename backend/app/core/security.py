from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated
from uuid import UUID

import httpx
import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings
from app.core.errors import ApiError

bearer = HTTPBearer(auto_error=False)


def issue_token(user_id: UUID, settings: Settings) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(user_id),
            "iat": now,
            "exp": now + timedelta(seconds=settings.jwt_expire_seconds),
        },
        settings.jwt_secret,
        algorithm="HS256",
    )


async def authenticated_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> UUID:
    if credentials is not None:
        try:
            payload = jwt.decode(
                credentials.credentials,
                request.app.state.settings.jwt_secret,
                algorithms=["HS256"],
                options={"require": ["exp", "sub"]},
            )
            user_id = UUID(payload["sub"])
            if user_id.version == 4:
                return user_id
        except (ValueError, jwt.InvalidTokenError):
            pass
    raise ApiError(401, "UNAUTHORIZED", "登录凭证缺失、无效或已过期")


async def wechat_identity(
    code: str, settings: Settings, client: httpx.AsyncClient
) -> str:
    if settings.app_env == "dev" and code.startswith("dev_"):
        return f"dev:{sha256(code.encode()).hexdigest()}"

    failure = ApiError(401, "WX_LOGIN_FAILED", "微信登录失败，请重新获取登录凭证")
    if not settings.wx_appid or not settings.wx_secret:
        raise failure
    try:
        response = await client.get(
            "https://api.weixin.qq.com/sns/jscode2session",
            params={
                "appid": settings.wx_appid,
                "secret": settings.wx_secret,
                "js_code": code,
                "grant_type": "authorization_code",
            },
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        raise failure from None

    if not isinstance(payload, dict) or payload.get("errcode", 0) != 0:
        raise failure
    openid = payload.get("openid")
    if not isinstance(openid, str) or not openid.strip():
        raise failure
    return f"wx:{settings.wx_appid}:{openid}"


CurrentUser = Annotated[UUID, Depends(authenticated_user)]
