# 项目概览与技术架构

## 1. 项目定位

`yumeiro` 是面向长期运营与持续演进的个人网站，用于统一承载个人相关的公开内容与数字资产。

- **C 端公开前台**：面向匿名游客提供内容浏览，强调首屏加载性能、搜索引擎收录（SEO）与社交分享卡片（Open Graph），不引入访客账号注册负担。
- **管理后台**：面向站长本人提供内容编排、资源管理与站点运维能力，与公开前台在构建产物、运行时与访问域名上清晰隔离。
- **架构目标**：单人长期可维护、依赖选型成熟稳定、前后端职责边界清晰、基础设施可一键容器化复现与迁移。

## 2. 技术栈与选型依据

### 2.1 后端（`backend`）

后端采用全异步 Python 3.12 架构，由 `uv` 统一管理虚拟环境与锁定依赖。

| 类别 | 选型 | 职责与选型说明 |
| --- | --- | --- |
| 运行时与包管理 | Python 3.12、`uv` | 现代类型语法支持完整，`uv` 锁包与环境复现速度快 |
| Web 与 ASGI | `fastapi`、`uvicorn[standard]` | 原生异步、OpenAPI 3.1 自动导出，`uvicorn` 内置 `uvloop` / `httptools` |
| 配置与校验 | `pydantic`、`pydantic-settings` | 强类型 DTO 与环境变量集中管理，所有调优参数入配置 |
| ORM 与驱动 | `sqlalchemy[asyncio]`、`psycopg[binary]` | SQLAlchemy 2.0 `Mapped` 强类型映射与 PostgreSQL 高级特性完整；`psycopg` v3 单驱动覆盖运行时异步与 Alembic 同步迁移 |
| 数据库迁移 | `alembic` | 成熟的 Schema 版本演进工具，配合版本控制管理 DDL 变更 |
| 缓存与限流 | `redis`、`limits` | `redis.asyncio` 承接缓存与临时态；`limits` 提供原生异步 Redis 滑动窗口限流 |
| 对象存储 | `boto3`（dev 配 `boto3-stubs[s3]`） | 对接 RustFS S3 协议；预签名 URL 为纯本地计算零 I/O，少量服务端对象操作经 `asyncio.to_thread` 执行，稳定性优于第三方异步封装 |
| 认证与 HTTP | `authlib`、`pyjwt[crypto]`、`httpx` | `authlib` 覆盖 GitHub OAuth2 与 Google OIDC；`pyjwt` 负责双 JWT 签发与校验；`httpx` 承担异步外部 HTTP 调用与测试请求 |
| 异步任务与调度 | `taskiq`、`taskiq-redis`、`taskiq-fastapi` | 原生异步任务队列与定时调度，复用 Redis 作为 Broker，支持复用 FastAPI 依赖注入范式，后续可平滑扩展多 Broker |
| 日志 | `structlog` | 开发彩色控制台，生产输出结构化 JSON 至 `stdout` 并交由 Docker 日志驱动控轮转与容量，通过 `ProcessorFormatter` 原生接管 Uvicorn 与标准库日志 |
| ID 工具 | `uuid-utils` | Rust 实现的 RFC 9562 高性能 UUID 库，经 `uuid_utils.compat.uuid7()` 输出标准 `uuid.UUID` 对象，兼容 ORM 与 Pydantic |
| 质量与测试（dev） | `ruff`、`basedpyright`、`pytest`、`pytest-asyncio` | 统一 Lint/格式化、高速严格静态类型检查、轻量快速异步测试 |

### 2.2 前端（`frontend`）

前端以 `pnpm` Workspace Monorepo 组织，采用统一 React + TypeScript + Tailwind CSS 技术体系，降低跨端心智与类型共享成本。

| 应用 / 包 | 选型 | 职责与选型说明 |
| --- | --- | --- |
| 公开前台（`apps/web`） | Next.js（SSR） | 面向游客的内容展示站点，提供 SSR/ISR、元信息与 OG 卡片支持 |
| 管理后台（`apps/admin`） | Vite + React（SPA） | 面向站长的管理端，构建为纯静态产物交由 Caddy 直接托管，零额外 Node 运行时开销 |
| 共享包（`packages/*`） | TypeScript + pnpm Workspace | 抽离 OpenAPI 生成的接口类型、公共请求层与通用工具，避免前后台重复实现 |

注：前端具体 UI 组件库、状态管理、Markdown/富文本编辑器等细粒度依赖留待前端开发启动阶段再行敲定。

### 2.3 基础设施

| 组件 | 选型 | 职责 |
| --- | --- | --- |
| 关系数据库 | PostgreSQL | 核心业务数据与认证会话持久化存储 |
| 缓存与消息代理 | Redis | 热点缓存、OAuth state 临时态、滑动窗口限流与 Taskiq Broker |
| 对象存储 | RustFS | S3 兼容媒体与附件存储，双桶隔离 + 临时目录生命周期清理 |
| 网关与反向代理 | Caddy | 自动申请/续期 HTTPS 证书、多子域路由分发、管理后台静态托管与 RustFS 代理 |

## 3. 系统架构与部署拓扑

生产环境以单机 VPS + Docker Compose 运行，Caddy 作为唯一公网入口按子域分发流量，数据库、缓存与对象存储控制台全部收口在内网。

```mermaid
flowchart LR
    Visitor["访客浏览器"] -->|"HTTPS 主域"| Caddy["Caddy 网关 (自动 HTTPS)"]
    Owner["站长浏览器"] -->|"HTTPS admin. / api. / s3."| Caddy

    subgraph Internal["Docker 内网"]
        Caddy -->|"反代"| Web["apps/web (Next.js SSR)"]
        Caddy -->|"静态文件"| Admin["apps/admin (Vite SPA 产物)"]
        Caddy -->|"反代 api."| API["backend (FastAPI + Uvicorn)"]
        Caddy -->|"反代公开桶 assets."| RustFS["RustFS (公开桶 / 私有桶)"]
        Caddy -->|"反代 S3 API s3. (配 CORS)"| RustFS

        Web -->|"SSR 数据请求"| API
        API --> PG["PostgreSQL"]
        API --> Redis["Redis"]
        API -->|"S3 协议 / 预签名"| RustFS
        API -->|"入队异步任务"| Redis

        Worker["Taskiq Worker / Scheduler"] --> Redis
        Worker --> PG
        Worker --> RustFS
    end

    API -->|"OAuth 2.0 / OIDC"| OAuth["GitHub / Google"]
```

## 4. 关键机制设计概览

### 4.1 认证与会话机制

- **身份来源**：后台登录仅支持 GitHub OAuth2 与 Google OIDC 双提供商互为备用，按配置白名单校验站长身份，不自建密码注册与找回流程；C 端纯游客访问。
- **令牌与会话**：OAuth 核验通过后，由 FastAPI 签发自有双 JWT（短期 Access Token + 长期 Refresh Token）。
- **持久化边界**：PostgreSQL 维护 `user_accounts`、`auth_sessions` 及第三方身份绑定表；`auth_sessions` 仅保存刷新令牌 `jti` 等会话元信息，不存令牌明文值，用于令牌轮换校验与主动吊销；OAuth 登录过程中的临时 `state` 存入 Redis 并设置短 TTL。

### 4.2 对象存储与预签名直传

- **分桶策略**：RustFS 划分「公开桶」与「私有桶」。公开桶用于已发布内容展示资源，经 Caddy 映射到独立静态资源子域（后续可无缝前置 CDN）；私有桶用于受控文件与上传中转。
- **上传闭环**：前端统一向后端申请 S3 预签名上传 URL，直接上传至私有桶临时目录前缀（如 `tmp/`）；私有桶对该临时前缀配置生命周期规则自动清理未确认的孤儿文件；业务提交确认后由后端经 S3 服务端拷贝/归档至目标正式路径（公开桶或私有桶正式目录）并入库元数据。
- **访问控制**：公开桶对象直接通过公开资源域访问；私有桶正式对象由后端鉴权后签发短期预签名读 URL。

### 4.3 异步任务与定时调度

- 依托 `Taskiq` + `taskiq-redis` + `taskiq-fastapi` 统一承接异步耗时任务（如通知投递、外部数据同步）与定时调度任务（如过期会话清理、周期统计），并与 FastAPI 共享一致的异步依赖注入模型。

### 4.4 契约与类型同步

- 后端通过 Pydantic 模型与 FastAPI 自动生成 OpenAPI Schema，作为前后端接口契约的单一事实源；前端共享包据此生成 TypeScript 类型定义，避免双端手工同步漂移。
