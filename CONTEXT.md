# yumeiro 项目上下文

## 项目简介

`yumeiro` 是一个可上线、可长期维护与持续迭代的个人网站，用于承载个人相关的各类公开展示与记录内容。

- **访问与角色定位**：C 端公开前台面向游客开放浏览，不设访客注册登录体系；管理后台面向站长本人，用于内容与站点资产管理。
- **仓库形态**：单仓双端布局，顶层划分为 `backend`（Python 后端）与 `frontend`（pnpm Workspace Monorepo）。

## 技术栈总览

### 后端（`backend`）

- **语言与包管理**：Python 3.12、`uv`
- **Web 与 ASGI**：FastAPI、`uvicorn[standard]`
- **配置与校验**：Pydantic v2、`pydantic-settings`
- **数据库与迁移**：PostgreSQL、SQLAlchemy 2.0（全异步）、`psycopg[binary]`（v3，覆盖运行时异步与 Alembic 同步迁移）、Alembic
- **缓存与限流**：Redis、`redis`（`redis.asyncio`）、`limits`（异步 Redis 滑动窗口限流）
- **对象存储**：RustFS（S3 兼容）、`boto3`（dev 配 `boto3-stubs[s3]`）
- **认证与 HTTP**：`authlib`（GitHub OAuth2 / Google OIDC）、`pyjwt[crypto]`（双 JWT）、`httpx`
- **异步任务与调度**：`taskiq`、`taskiq-redis`、`taskiq-fastapi`
- **日志与工具**：`structlog`、`uuid-utils`（RFC 9562 UUIDv7）
- **开发与质量（dev）**：`ruff`、`basedpyright`、`pytest`、`pytest-asyncio`

### 前端（`frontend`）

- **基础底座**：`pnpm` Workspace Monorepo、TypeScript、Tailwind CSS
- **框架生态**：React 生态
  - 公开前台（`apps/web`）：Next.js（SSR，保障 SEO、首屏速度与社交分享卡片）
  - 管理后台（`apps/admin`）：Vite + React（纯 SPA，静态构建托管）
  - 共享包（`packages/*`）：跨端复用的类型契约、请求封装与基础工具
- **前端细粒度选型**：UI 组件库、状态管理、编辑器等细节留待前端开发启动阶段结合交互需求最终确认。

### 基础设施与部署

- **本地开发**：复用宿主机共享 Docker 基础设施（PostgreSQL、Redis、RustFS，通过独立数据库、Redis 前缀/DB 与独立桶做项目隔离）；前后端在宿主机分别用 `uv` 与 `pnpm` 启动以获得最快热重载。
- **生产部署**：单机 VPS + Docker Compose + Caddy（自动 HTTPS，多子域分流）。

## 核心长期约定

1. **认证与会话**：后台采用 GitHub / Google 双 OAuth 互为备用登录，不自建密码注册与找回链路；身份核验通过后由 FastAPI 签发自有双 JWT，持久化落 `user_accounts` 与 `auth_sessions` 表（`auth_sessions` 仅存刷新令牌 `jti` 等会话元信息，不存令牌明文值），另配第三方 OAuth 身份绑定表；Redis 承接 OAuth state 临时态与限流等运行时能力。
2. **对象存储**：统一采用预签名直传模式。RustFS 划分「公开桶」与「私有桶」双桶隔离；私有桶配置临时目录前缀并启用生命周期规则自动清理过期未确认文件，业务确认后再归档至正式路径；公开资源经反向代理对外暴露，私有资源走后端签发短期预签名读 URL。
3. **契约与校验**：后端作为 API 契约单一事实源，统一使用 `ApiResponse` 响应体与 `ApiCode` 业务码，`X-Request-Id` 仅走 HTTP Header 与日志上下文；前端通过 FastAPI 自动产出的 OpenAPI Schema 同步强类型定义。
4. **数据库原则**：主键规则按表语义决定（不设全库默认规则）；需 UUID 时采用 PostgreSQL `UUID` 类型并由 `uuid-utils`（`uuid_utils.compat.uuid7()`）生成 UUIDv7；时间统一 `TIMESTAMPTZ`（UTC）。
5. **工程纪律**：代码按模块/feature 组织且保持依赖单向；应用统一使用 `structlog` 输出日志（开发彩色终端、生产 JSON 打 `stdout` 并由 Docker 日志驱动控制切分与容量上限）；所有敏感配置与调优参数入环境变量，不硬编码。

## 文档索引

- [项目概览与技术架构](docs/01-project-overview.md)
- [数据库通用规范](docs/03-database-design/00-conventions.md)
- [API 响应规范与公共业务码](docs/04-api-design/00-api-codes.md)
- [本地开发与生产部署指南](docs/05-engineering-guide.md)
