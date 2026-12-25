from dataclasses import dataclass
from http import HTTPStatus


@dataclass(frozen=True, slots=True)
class ApiCode:
    """统一业务状态码定义"""

    http_status: int
    code: str
    message: str


class CommonApiCode:
    """跨模块公共业务码"""

    SUCCESS = ApiCode(HTTPStatus.OK, "SUCCESS", "响应成功")
    BAD_REQUEST = ApiCode(HTTPStatus.BAD_REQUEST, "BAD_REQUEST", "请求参数异常")
    UNAUTHORIZED = ApiCode(HTTPStatus.UNAUTHORIZED, "UNAUTHORIZED", "未认证或登录已失效")
    FORBIDDEN = ApiCode(HTTPStatus.FORBIDDEN, "FORBIDDEN", "无权访问该资源")
    NOT_FOUND = ApiCode(HTTPStatus.NOT_FOUND, "NOT_FOUND", "目标资源不存在")
    METHOD_NOT_ALLOWED = ApiCode(
        HTTPStatus.METHOD_NOT_ALLOWED, "METHOD_NOT_ALLOWED", "请求方法不允许"
    )
    CONFLICT = ApiCode(HTTPStatus.CONFLICT, "CONFLICT", "资源状态冲突")
    VALIDATION_ERROR = ApiCode(
        HTTPStatus.UNPROCESSABLE_ENTITY, "VALIDATION_ERROR", "请求参数校验失败"
    )
    TOO_MANY_REQUESTS = ApiCode(
        HTTPStatus.TOO_MANY_REQUESTS, "TOO_MANY_REQUESTS", "请求过于频繁, 请稍后再试"
    )
    INTERNAL_ERROR = ApiCode(HTTPStatus.INTERNAL_SERVER_ERROR, "INTERNAL_ERROR", "服务器内部异常")
    SERVICE_UNAVAILABLE = ApiCode(
        HTTPStatus.SERVICE_UNAVAILABLE, "SERVICE_UNAVAILABLE", "服务暂不可用"
    )
