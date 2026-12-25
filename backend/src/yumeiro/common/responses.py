from __future__ import annotations

from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from yumeiro.common.codes import ApiCode, CommonApiCode


class FieldError(BaseModel):
    """字段级校验错误明细"""

    field: str
    message: str


class PageParams(BaseModel):
    """常规分页查询参数"""

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


class PageData[T](BaseModel):
    """常规分页数据载荷"""

    items: list[T]
    total: int
    page: int
    page_size: int


class ApiResponse[T](BaseModel):
    """统一接口响应体"""

    code: str
    message: str
    data: T | None
    errors: list[FieldError] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @classmethod
    def success(
        cls,
        data: T | None = None,
        *,
        api_code: ApiCode = CommonApiCode.SUCCESS,
        message: str | None = None,
    ) -> ApiResponse[T]:
        return cls(
            code=api_code.code,
            message=message or api_code.message,
            data=data,
        )

    @classmethod
    def error(
        cls,
        api_code: ApiCode,
        *,
        message: str | None = None,
        errors: list[FieldError] | None = None,
    ) -> ApiResponse[None]:
        return ApiResponse[None](
            code=api_code.code,
            message=message or api_code.message,
            data=None,
            errors=errors,
        )

    def to_json_response(self, status_code: int) -> JSONResponse:
        return JSONResponse(
            status_code=status_code,
            content=self.model_dump(mode="json"),
        )
