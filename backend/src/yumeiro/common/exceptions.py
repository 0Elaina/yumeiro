from yumeiro.common.codes import ApiCode
from yumeiro.common.responses import FieldError


class BusinessException(Exception):
    """基于 ApiCode 构造的统一业务异常"""

    def __init__(
        self,
        api_code: ApiCode,
        message: str | None = None,
        *,
        errors: list[FieldError] | None = None,
        cause: Exception | None = None,
    ) -> None:
        self.api_code = api_code
        self.message = message or api_code.message
        self.errors = errors
        self.cause = cause
        super().__init__(self.message)
