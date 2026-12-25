from http import HTTPStatus

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from yumeiro.common.codes import ApiCode, CommonApiCode
from yumeiro.common.exceptions import BusinessException
from yumeiro.common.responses import ApiResponse, FieldError

logger = structlog.get_logger(__name__)

HTTP_STATUS_API_CODE_MAP: dict[int, ApiCode] = {
    HTTPStatus.BAD_REQUEST: CommonApiCode.BAD_REQUEST,
    HTTPStatus.UNAUTHORIZED: CommonApiCode.UNAUTHORIZED,
    HTTPStatus.FORBIDDEN: CommonApiCode.FORBIDDEN,
    HTTPStatus.NOT_FOUND: CommonApiCode.NOT_FOUND,
    HTTPStatus.METHOD_NOT_ALLOWED: CommonApiCode.METHOD_NOT_ALLOWED,
    HTTPStatus.CONFLICT: CommonApiCode.CONFLICT,
    HTTPStatus.UNPROCESSABLE_ENTITY: CommonApiCode.VALIDATION_ERROR,
    HTTPStatus.TOO_MANY_REQUESTS: CommonApiCode.TOO_MANY_REQUESTS,
    HTTPStatus.SERVICE_UNAVAILABLE: CommonApiCode.SERVICE_UNAVAILABLE,
}

IGNORED_ERROR_LOCATIONS = {"body", "query", "path", "header", "cookie"}


def _format_validation_field(loc: tuple[str | int, ...]) -> str:
    parts = [str(part) for part in loc if part not in IGNORED_ERROR_LOCATIONS]
    if not parts:
        parts = [str(part) for part in loc]
    return ".".join(parts)


async def _handle_business_exception(
    _request: Request,
    exc: BusinessException,
) -> JSONResponse:
    return ApiResponse.error(
        exc.api_code,
        message=exc.message,
        errors=exc.errors,
    ).to_json_response(exc.api_code.http_status)


async def _handle_validation_exception(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    errors = [
        FieldError(
            field=_format_validation_field(err["loc"]),
            message=err["msg"],
        )
        for err in exc.errors()
    ]
    return ApiResponse.error(
        CommonApiCode.VALIDATION_ERROR,
        errors=errors,
    ).to_json_response(CommonApiCode.VALIDATION_ERROR.http_status)


async def _handle_http_exception(
    _request: Request,
    exc: StarletteHTTPException,
) -> JSONResponse:
    api_code = HTTP_STATUS_API_CODE_MAP.get(
        exc.status_code,
        CommonApiCode.INTERNAL_ERROR
        if exc.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR
        else CommonApiCode.BAD_REQUEST,
    )
    response = ApiResponse.error(api_code).to_json_response(exc.status_code)
    if exc.headers:
        for key, value in exc.headers.items():
            response.headers[key] = value
    return response


async def _handle_unexpected_exception(
    _request: Request,
    exc: Exception,
) -> JSONResponse:
    logger.exception("未捕获服务端异常", exc_info=exc)
    return ApiResponse.error(CommonApiCode.INTERNAL_ERROR).to_json_response(
        CommonApiCode.INTERNAL_ERROR.http_status
    )


def register_exception_handlers(app: FastAPI) -> None:
    """注册全局异常处理器"""
    app.add_exception_handler(BusinessException, _handle_business_exception)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _handle_validation_exception)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, _handle_unexpected_exception)
