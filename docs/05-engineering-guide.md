# 本地开发与生产部署指南

本文档记录 `yumeiro` 的仓库结构约定、本地开发编排、端口规划、环境变量清单与生产环境部署基线。

## 1. 仓库组织约定

项目采用单仓双端结构，前后端各自维护独立技术栈配置与 `.gitignore`：

- `backend/`：Python 3.12 + `uv` 后端工程，按业务模块/feature 组织源码，公共底座与业务模块解耦；内含 FastAPI 应用、Alembic 迁移、Taskiq 任务与单测。
- `frontend/`：`pnpm` Workspace Monorepo，内含 `apps/web`（Next.js 公开前台）、`apps/admin`（Vite React 管理后台）与 `packages/*`（共享类型、请求封装与公共工具）。
- `deploy/`（待初始化）：生产容器编排（`compose.prod.yml`、`Caddyfile`）。
- `docs/`：长期稳定项目文档，仅记录架构、需求边界、已确认库表与接口及工程指南。

## 2. 本地开发环境

### 2.1 前置工具

- Python `3.12` 与 `uv`
- Node.js（LTS）与 `pnpm`
- Docker 与 Docker Compose

### 2.2 本地服务与端口规划

本地开发直接复用宿主机共享基础设施（`/home/nep/01-Own/infra`）中的 PostgreSQL、Redis 与 RustFS 容器，不重复在本项目启动本地依赖容器；通过独立 PostgreSQL 数据库、独立 Redis 前缀/DB 与独立 RustFS 桶实现项目数据隔离，前后端在宿主机分别运行以获得最佳热重载与调试体验。

| 服务 | 运行方式 | 默认端口 | 说明 |
| --- | --- | --- | --- |
| PostgreSQL | 宿主机共享 Docker | `5432` | 复用本机共享实例，使用 `yumeiro` 独立数据库 |
| Redis | 宿主机共享 Docker | `6379` | 复用本机共享实例，按 DB 或键前缀隔离 |
| RustFS S3 API | 宿主机共享 Docker | `9000` | 复用本机共享实例，使用项目独立公开/私有桶 |
| RustFS Console | 宿主机共享 Docker | `9001` | 本地对象存储管理界面（生产不对外暴露） |
| FastAPI (`backend`) | 宿主机 `uv run` | `8000` | 后端 API 与 `/docs` OpenAPI 文档 |
| Taskiq Worker / Scheduler | 宿主机 `uv run` | 无监听端口 | 本地按需启动异步任务消费与定时调度 |
| Next.js (`apps/web`) | 宿主机 `pnpm` | `3000` | 公开前台 SSR 开发服务 |
| Vite (`apps/admin`) | 宿主机 `pnpm` | `5173` | 管理后台 SPA 开发服务 |

### 2.3 代码质量与常用命令

- **后端质量与 CI**：提交前执行 `ruff check`、`ruff format --check`、`basedpyright` 与轻量 `pytest`；GitHub Actions 流水线定义在 `.github/workflows/backend-ci.yml`（仅 `backend/**` 变更触发，含离线 Alembic 单头校验）。
- **后端常用运行命令**：
  - API 服务：`uv --directory backend run uvicorn yumeiro.app:create_asgi_app --factory --reload`
  - Taskiq Worker：`uv --directory backend run taskiq worker yumeiro.infra.tasks:broker`
  - Taskiq Scheduler：`uv --directory backend run taskiq scheduler yumeiro.infra.tasks:scheduler`
  - RustFS 双桶初始化：`uv --directory backend run python -m yumeiro.cli init-storage`
- **前端**：提交前执行 TypeScript 类型检查（`tsc --noEmit`）与前端 Lint/Format 检查（具体规则随 `frontend/` 脚手架初始化落定）。

## 3. 环境变量来源与分类

环境变量按子项目与部署层隔离管理，提交 `.env.example` 模板到版本控制，真实 `.env` 严禁入库。

### 3.1 后端核心环境变量（`backend/.env`）

| 分组 | 变量名示例 | 说明 |
| --- | --- | --- |
| 基础运行 | `APP_ENV`、`CORS_ALLOWED_ORIGINS` | 环境标识（`development` / `staging` / `production`）与允许跨域来源 |
| 日志配置 | `LOG_LEVEL`、`LOG_JSON` | 开发默认彩色终端输出，生产默认结构化 JSON 输出至 `stdout` |
| 数据库 | `DATABASE_URL` | `postgresql+psycopg://user:pass@host:5432/yumeiro` |
| Redis | `REDIS_URL` | `redis://:pass@host:6379/0`（可按用途分 DB 或前缀隔离） |
| JWT 认证 | `JWT_SECRET_KEY`（或非对称密钥路径）、`JWT_ACCESS_EXPIRE_MINUTES`、`JWT_REFRESH_EXPIRE_DAYS` | 双 JWT 签发密钥与有效期配置 |
| OAuth 认证 | `GITHUB_CLIENT_ID`、`GITHUB_CLIENT_SECRET`、`GOOGLE_CLIENT_ID`、`GOOGLE_CLIENT_SECRET`、`OWNER_GITHUB_IDS`、`OWNER_GOOGLE_SUBS` | GitHub / Google 双 OAuth 凭证与站长白名单 |
| RustFS 存储 | `S3_ENDPOINT_URL`、`S3_PUBLIC_ENDPOINT_URL`、`S3_ACCESS_KEY`、`S3_SECRET_KEY`、`S3_REGION`、`S3_PUBLIC_BUCKET`、`S3_PRIVATE_BUCKET`、`S3_PUBLIC_BASE_URL` | 区分内网通信端点与浏览器预签名公网端点、双桶名称与公开访问基址 |

### 3.2 前端环境变量

- `apps/web`：`NEXT_PUBLIC_API_BASE_URL`、`API_INTERNAL_BASE_URL`（SSR 容器内网直连 FastAPI）、`NEXT_PUBLIC_ASSETS_BASE_URL`。
- `apps/admin`：`VITE_API_BASE_URL`、`VITE_ASSETS_BASE_URL`。

## 4. RustFS 分桶与安全配置要点

1. **双桶隔离**：
   - 公开桶（如 `yumeiro-public`）：仅开放匿名对象只读策略（`s3:GetObject`），严禁列出目录与匿名写入。
   - 私有桶（如 `yumeiro-private`）：完全禁止匿名访问，所有读写均通过后端签发短期预签名 URL 或服务端凭证完成。
2. **临时目录生命周期**：
   - 在私有桶配置对象生命周期规则，对临时上传前缀（如 `tmp/`）自动过期删除（如 24 小时），防止中断上传遗留孤儿对象。
3. **CORS 配置**：
   - RustFS S3 端点仅对管理后台（及按需前台）正式域名开放 `PUT` / `GET` / `HEAD` 跨域请求，避免配置宽泛通配符。
4. **内外网端点分离**：
   - 后端在容器内网调用 RustFS 时使用 `S3_ENDPOINT_URL`（如 `http://rustfs:9000`），而生成供浏览器使用的预签名 URL 时必须以公网 HTTPS 端点 `S3_PUBLIC_ENDPOINT_URL`（如 `https://s3.<domain>`）参与签名，避免 Host 头不一致导致 S3 签名校验失败。

## 5. 生产部署拓扑（VPS + Docker Compose + Caddy）

生产环境通过单机 Docker Compose 编排全部容器，由 Caddy 统一接管 `80` / `443` 端口并自动维护 Let's Encrypt HTTPS 证书。

### 5.1 子域路由规划

| 子域示例 | 目标服务 | 路由与安全策略 |
| --- | --- | --- |
| `<domain>` / `www.<domain>` | `apps/web`（Next.js SSR） | 反向代理至内部容器端口，`www` 301 重定向至主域 |
| `admin.<domain>` | `apps/admin` 静态产物 | Caddy `file_server` 直接托管，`try_files` 回退 `index.html` |
| `api.<domain>` | `backend`（FastAPI） | 反向代理至内部 `8000` 端口，透传 `X-Forwarded-*` 与 `X-Real-IP` |
| `assets.<domain>` | RustFS 公开桶 | 反向代理至公开桶只读路径，配合长期缓存头（后续可无痛接入 CDN） |
| `s3.<domain>` | RustFS S3 API | 仅用于浏览器预签名直传与私有资源临时下载，禁止暴露 RustFS 管理控制台 |

### 5.2 容器与数据持久化原则

- **零公网暴露有状态服务**：PostgreSQL、Redis、RustFS 管理控制台不映射宿主机公网端口，仅在 Docker 内网通信。
- **卷与备份**：PostgreSQL 数据目录、RustFS 存储目录与日志目录挂载宿主机持久化目录或命名卷，并规划定期异地备份（PostgreSQL `pg_dump` + RustFS 数据同步）。
- **进程划分**：后端镜像同时承载 `api`（Uvicorn）、`worker`（Taskiq Worker）与 `scheduler`（Taskiq Scheduler）三个容器实例，共享同一镜像与配置，按启动命令区分角色。
- **日志治理**：应用统一使用 `structlog` 输出 JSON 到容器 `stdout`，由 Docker 日志驱动（`max-size` / `max-file`）控制滚动切分与磁盘容量上限，防止长期运行写满磁盘。
