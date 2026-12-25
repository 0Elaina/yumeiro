# API 通用规范与公共业务码

本文档定义 `yumeiro` 后端 API 的统一响应协议、请求追踪约定与跨模块公共业务码（`ApiCode`）。各业务模块接口与模块专属业务码随代码落地后归档至 `docs/04-api-design/NN-<模块名>-api.md`。

## 1. 路径与传输约定

- **版本前缀**：业务 API 统一挂载在 `/api/v1` 前缀下；健康检查探针（如 `/health`）可置于根路径且不强绑定业务版本。
- **数据格式**：请求与响应体默认使用 `application/json; charset=utf-8`。
- **时间格式**：所有时间字段统一以 ISO 8601 UTC 字符串传输（如 `2026-12-25T05:30:00Z`），由前端按用户本地时区展示。
- **请求追踪**：统一通过 HTTP Header `X-Request-Id` 传递与回写链路标识，并注入 `structlog` 日志上下文；响应体 JSON 中不重复放 `requestId` 字段。

## 2. 统一响应体（`ApiResponse`）

所有常规业务接口统一返回 `ApiResponse` 结构，后端统一通过 `ApiResponse.success(...)` 与 `ApiResponse.error(...)` 工厂方法构造，由全局异常处理器将 `BusinessException(api_code)` 与框架校验异常映射为一致响应。

**成功响应示例**

```json
{
  "code": "SUCCESS",
  "message": "响应成功",
  "data": {}
}
```

**参数校验失败响应示例（含 `errors`）**

```json
{
  "code": "VALIDATION_ERROR",
  "message": "请求参数校验失败",
  "data": null,
  "errors": [
    {
      "field": "slug",
      "message": "格式不合法"
    }
  ]
}
```

**响应字段说明**

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| code | string | ✅ | 与代码 `ApiCode.code` 一致的大写下划线业务码 |
| message | string | ✅ | 面向调用方的中文半角提示文案 |
| data | any \| null | ✅ | 成功时的业务载荷，无数据时为 `null` |
| errors | array | ❌ | 仅参数校验失败等需要字段级明细时返回，元素含 `field` 与 `message` |

## 3. 分页响应约定

列表接口在无特殊游标分页需求时，统一在 `ApiResponse.data` 中返回标准分页对象：

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "page_size": 20
}
```

- 分页查询参数统一命名为 `page`（从 1 开始）与 `page_size`（设默认上限防止单次拉取过大）。
- 无限滚动或高频变更流场景按需采用游标分页（`items` + `next_cursor` + `has_more`），在对应模块接口文档中注明。

## 4. 公共业务码（`CommonApiCode`）

公共业务码在公共层 `CommonApiCode` 中以 `ApiCode` 实例声明，三要素为 `http_status`、`code`（与常量名同名）、`message`。各业务模块不得重复定义以下通用状态，仅在模块内以 `ApiCode` 声明自身专属业务码。

| HTTP 状态码 | 业务码 | 默认提示 | 适用场景 |
| --- | --- | --- | --- |
| 200 | `SUCCESS` | 响应成功 | 请求正常处理完成 |
| 400 | `BAD_REQUEST` | 请求参数异常 | 请求语义或格式不合法（非字段级校验错误） |
| 401 | `UNAUTHORIZED` | 未认证或登录已失效 | 缺少凭证、Access Token 无效或过期 |
| 403 | `FORBIDDEN` | 无权访问该资源 | 已认证但无对应角色或资源操作权限 |
| 404 | `NOT_FOUND` | 目标资源不存在 | 请求的对象或接口路由不存在 |
| 405 | `METHOD_NOT_ALLOWED` | 请求方法不允许 | 路径存在但 HTTP 方法不受支持 |
| 409 | `CONFLICT` | 资源状态冲突 | 唯一键冲突或状态机不允许当前操作 |
| 422 | `VALIDATION_ERROR` | 请求参数校验失败 | Pydantic 请求体、路径或查询参数校验未通过 |
| 429 | `TOO_MANY_REQUESTS` | 请求过于频繁, 请稍后再试 | 触发 Redis 滑动窗口限流 |
| 500 | `INTERNAL_ERROR` | 服务器内部异常 | 未预期服务端错误，不向客户端暴露堆栈细节 |
| 503 | `SERVICE_UNAVAILABLE` | 服务暂不可用 | 依赖基础设施不可达或系统维护中 |
