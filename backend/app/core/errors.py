import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

logger = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message}}, status_code=status
    )


def register_error_handlers(app: FastAPI):
    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        return error_response(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        return error_response(422, "VALIDATION_ERROR", "请求参数缺失或格式不合法")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if exc.status_code == 404:
            return error_response(404, "DOC_NOT_FOUND", "未找到请求的资源")
        if exc.status_code == 401:
            return error_response(401, "UNAUTHORIZED", "登录凭证缺失、无效或已过期")
        if exc.status_code < 500:
            return error_response(exc.status_code, "VALIDATION_ERROR", "请求格式不合法")
        return error_response(
            exc.status_code, "INTERNAL_ERROR", "服务内部错误，请稍后重试"
        )

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        logger.error("Unhandled request error", exc_info=exc)
        return error_response(500, "INTERNAL_ERROR", "服务内部错误，请稍后重试")
