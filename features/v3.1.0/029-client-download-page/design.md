# Design: G-WORK Desktop 客户端下载

**关联**: [spec.md](./spec.md) · [tasks.md](./tasks.md)
**版本**: v3.1.0
**最后更新**: 2026-12-10

---

## 1. 目标与非目标

- **目标**：给部署提供一个「管理员上传 → 发布 → 公开下载」的 G-WORK Desktop 安装包通道：管理端在 `/dsh` 新增「客户端下载」页签，公开页 `域名/zh/enterprise/` 免登录展示已发布安装包。
- **非目标**：Linux、客户端自动更新协议、下载统计、CDN/外链、按租户分发、安装包签名校验。

## 2. 关键约束

- 全局铁律：`docs/constitution.md` C1（分层）/ C3（租户隔离）/ C4（权限）/ C5（错误码）。
- **部署级数据**：安装包属于整个部署，不按租户区分，表内**不设 `tenant_id`**；管理写操作只允许全局管理员（`UserPayload.get_admin_user`），公开读接口不要求登录。这与 C3 不冲突：C3 约束的是带 `tenant_id` 的业务表，本表刻意没有该列。
- **请求体上限**：edge nginx 与前端容器 nginx 的 API location 都是 `client_max_body_size 1024m`（`docker/nginx/tls/conf.d/bisheng.conf:46`、`docker/nginx/conf.d/default.conf:216`、`src/frontend/nginx.conf:171`）。后端上限取 **1024 MiB**，与部署一致，不额外改 nginx。
- **存储**：复用 MinIO（`bisheng.core.storage.minio.minio_manager.get_minio_storage_sync`），对象键由服务端生成，不接受客户端传入。
- **对象直链不可用**：MinIO 的 sharepoint 地址不保证公网可达，因此下载走后端流式代理，**不返回预签名 URL**。
- **平台枚举**：本期 `windows` / `macos`；扩展名白名单：Windows `.exe/.msi/.zip`，macOS `.dmg/.pkg/.zip`。

## 3. 方案对比与选定

### 决策 1：安装包元数据放独立表，而不是 Config JSON

- **备选**：
  - A. 新建 `dsh_client_package` 表（SQLModel，自动 `create_all`）。
  - B. 复用 `config` 表存 JSON 列表。
- **选定**：A。
- **原因**：需要唯一约束（平台 + 版本）、发布状态、删除单条与对象键管理；JSON 方案在并发上传与删除对象时无法保证一致性。新增表无需手写 Alembic 修订（表创建走 `create_all`）。
- **何时该重新考虑**：安装包数量进入数百条、需要分页/审计时，再加索引或独立模块。

### 决策 2：下载走后端流式代理，不用预签名 URL

- **备选**：
  - A. 后端 `StreamingResponse` 代理 MinIO 对象。
  - B. 返回 MinIO 预签名 URL，浏览器直连。
- **选定**：A。
- **原因**：`object_storage.minio.sharepoint` 是客户端访问 MinIO 的地址，很多部署不暴露公网；预签名 URL 还会把内部 endpoint 暴露给未登录页面。代理还便于加 `Content-Disposition` 与访问控制。
- **代价**：下载流量经过后端与 nginx；installer 数百 MiB 时可接受（同一部署的同类下载如 finetune 数据包已走同一路径）。
- **何时该重新考虑**：安装包下载量级增大到后端带宽成为瓶颈时，改为 CDN/对象直链并加短期签名。

### 决策 3：管理入口挂 `/dsh` 新页签，公开页挂平台 SPA 的公开路由

- **备选**：
  - A. `/dsh?tab=client-download` 新页签 + 平台 SPA 新增公开路由 `/zh/enterprise`。
  - B. 独立静态 HTML 页面；C. 放进 client 应用。
- **选定**：A。
- **原因**：`/dsh` 已经是桌面端相关配置的归属页，`sys` 权限与 `get_admin_user` 已就绪；平台 SPA 的 nginx 已把未匹配路径回退到 `index.html`，`域名/zh/enterprise/` 天然可用，不必新增静态站点或改 nginx。
- **关键坑**：平台 App 在登录/未登录时使用两套路由器（`publicRouter` / `privateRouter`）。公开页**必须同时注册到两套**，否则登录后的管理员会看到 404 或登录页。

### 决策 4：上传后默认「未发布」，发布/下线是显式动作

- **备选**：
  - A. 上传即发布；B. 上传为草稿，管理员显式发布。
- **选定**：B。
- **原因**：上传完成不代表可以对外分发（可能传错包），与用户「上传发布」的描述一致；发布/下线只是布尔切换，成本极低。
- **何时该重新考虑**：上传流程加入校验/审批后，可合并为一次提交。

## 4. 系统现状

### 4.1 数据流

**上传**：`/dsh`「客户端下载」页签 → `POST /api/v1/dsh/admin/client-packages`（multipart）→ 校验平台/版本/扩展名/大小 → MinIO `client-packages/<id>/<filename>` → 写 `dsh_client_package`（`published=false`）→ 列表刷新。

**发布**：`PATCH /api/v1/dsh/admin/client-packages/{id}` `{published:true|false}` → 更新状态与 `published_at`。

**公开下载**：`域名/zh/enterprise/` → `GET /api/v1/client-packages` → 只返回 `published=true` 且平台在 `windows/macos` 的记录 → 点击下载 → `GET /api/v1/client-packages/{id}/download` → 校验已发布 → 流式读取 MinIO → 附件响应。

### 4.2 关键数据结构

表 `dsh_client_package`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | str(32) PK | uuid4 hex |
| `platform` | str(16) | `windows` / `macos` |
| `version` | str(64) | 管理员填写，如 `3.1.0` |
| `file_name` | str(255) | 上传文件名（已取 basename） |
| `object_key` | str(512) | `client-packages/<id>/<file_name>` |
| `size` | int | 字节数 |
| `published` | bool | 默认 false |
| `created_at` / `published_at` | datetime | UTC，去时区存储（沿用项目约定） |

唯一约束：`(platform, version)`。

公开响应（`GET /api/v1/client-packages`，包在 `resp_200` 的 `data` 里）：

```json
[{ "id": "...", "platform": "windows", "version": "3.1.0", "file_name": "G-WORK-Desktop-3.1.0.exe",
   "size": 123456789, "published_at": "2026-12-10T02:00:00", "download_url": "/api/v1/client-packages/<id>/download" }]
```

管理响应在公开字段上增加 `published`、`created_at`。

### 4.3 关键模块职责

| 模块 / 文件 | 职责 | 不做什么 |
|---|---|---|
| `dsh/api/endpoints/client_packages.py` | HTTP：multipart、流式响应、权限依赖 | 不写校验细节 |
| `dsh/domain/services/client_package.py` | 校验平台/版本/文件、存储、发布/删除、列表 | 不碰 HTTP |
| `dsh/domain/repositories/client_package.py` | 表读写、唯一约束冲突转换 | 不访问对象存储 |
| `dsh/domain/models/client_package.py` | SQLModel 表声明 | — |
| `platform/.../DshPage/client-download/*` | 管理页签 UI | 不直连 axios（走 API 层） |
| `platform/src/pages/ClientDownload/*` | 公开下载页 | 不依赖登录态 |

## 5. 已知坑 / 反直觉事实

| # | 反直觉事实 | 如果不知道会怎样 | 在哪处理 |
|---|---|---|---|
| 1 | 平台 SPA 有两套路由器，按登录态切换 | 公开页只注册 `publicRouter` 时，登录用户访问会落到 404/登录页 | `routes/index.tsx` 两处都注册 |
| 2 | `UploadFile.size` 是 multipart 解析时得到的字节数，但大文件会落临时文件，不要 `await file.read()` 读整包 | 数百 MiB 安装包直接 OOM | 服务层用 `file.size` + `file.file` 流式 put |
| 3 | MinIO 的 `get_object_sync` 会读完整对象；流式必须用 `download_object_sync` 并负责 `close()/release_conn()` | 下载接口占满内存、连接泄漏 | 端点里 `StreamingResponse` + `finally` 释放 |
| 4 | 对象键若加 `tenant_` 前缀语义会与租户隔离混淆，而本表是部署级 | 子租户读不到、跨租户可见性错乱 | 固定 `client-packages/...`，不经过租户前缀逻辑 |
| 5 | 前端 locale 源文件在 `packages/locales/src/api_errors/*.json`，产物是生成的 | 手改产物会被 CI 拒绝 | 改源文件后 `pnpm --filter @bisheng/locales build` |
| 6 | `/dsh` 整页以 `browser-config.management_enabled` 为门 | DSH 关闭时新页签自然不可用，这是预期 | 不额外加开关 |
| 7 | `Link to` / `<a>` 打开公开页时不要带登录跳转 | 免登录体验被拦截 | 公开页不依赖 `user`，API 走 PUBLIC scope |
| 8 | 平台前端 `@bisheng/api-client` 的 `needsBrowserScope` 会在业务请求前强制先做管理租户 bootstrap，**名字里不认识的新 PUBLIC 命名空间也会被要求 bootstrap** | 上线首版真实出现：公开页对未登录访客请求 `/api/v1/admin/request-scope/bootstrap` 得 401，拦截器中止请求，页面永远显示「暂时无法获取下载信息」（后端接口本身是好的） | 在 `browserScope.ts` 的免 bootstrap 正则中加入 `client-packages`，并在 `browserScope.test.ts` 固定 `/api/v1/client-packages` 与 `.../download` 两条断言；**新增免登录 PUBLIC 接口时必须同步这一步** |

## 6. 对外契约与依赖

### 6.1 提供给别人的

- `GET /api/v1/client-packages`（PUBLIC）— 已发布安装包列表，`Cache-Control: no-store`。
- `GET /api/v1/client-packages/{id}/download`（PUBLIC）— 附件流；未发布/不存在返回 404（错误码 26179）。
- `GET/POST /api/v1/dsh/admin/client-packages`、`PATCH/DELETE .../{id}`（PLATFORM，全局管理员）— 管理端使用。

### 6.2 我依赖的

- `dsh` 模块的请求作用域装配（`dsh/api/router.py`）与 `UserPayload.get_admin_user`。
  - 风险：若 dsh 路由改挂载前缀或作用域，管理端接口路径会一起变。
- MinIO 存储客户端与 bucket 初始化（`core/storage/minio`）。
  - 风险：`get_minio_storage_sync` 的租户前缀/桶选择变化会影响对象键解析；本功能不使用租户前缀，改动时要回归下载。
- 平台 SPA 路由与 i18n（`bs` 命名空间）。
  - 风险：登录态路由器切换逻辑变化时，公开页可能掉进登录页（见 §5 #1）。

### 6.3 错误码（模块 261，新增 26177–26179）

| 码 | 场景 | HTTP |
|---|---|---|
| 26177 | 平台/版本/扩展名/大小非法 | 400 |
| 26178 | 同平台同版本已存在 | 409 |
| 26179 | 安装包不存在或未发布 | 404 |

新增文案写入 `packages/locales/src/api_errors/{zh-Hans,en,ja}.json` 并生成产物。

## 7. 非功能与安全

- 安装包是部署级对象：页签只对全局管理员（`role === "admin"` 或 `is_global_super`）显示，后端管理接口用 `get_admin_user` 再拒绝一次；子租户管理员看不到该页签。
- 文件名取 basename 并过滤控制字符；对象键服务端生成，杜绝路径穿越。
- 大小上限 1024 MiB；超出返回 26177，不落对象。
- 下载响应带 `X-Content-Type-Options: nosniff`、`Content-Disposition: attachment`（含 RFC 5987 `filename*`）。
- 列表接口 `no-store`，发布/下线立即生效。
- 删除先删库再删对象；对象删除失败只记录日志（孤儿对象不影响正确性）。

## 8. 测试策略

- 后端：服务层单测（校验、重复版本、发布过滤、下载只允许已发布）；SQLite 内存库 + 假存储，不依赖 MinIO。
- 前端：公开页渲染已发布列表与空状态；管理页签的 API 解析与发布切换（vitest）。
- 手工：
  - 管理端 `https://<域名>/dsh?tab=client-download`：上传 Windows/macOS 安装包 → 发布。
  - 公开页 `https://<域名>/zh/enterprise/`（无痕窗口、不登录）：看到已发布版本并可下载。
  - 下线后刷新公开页：版本消失；非法扩展名/超大文件上传被拒。

## 9. 后续改进（本期不做）

- 分页/搜索：安装包数量按版本增长后再加；当前一次性列表足够。
- 下载次数统计与最近下载时间：需要额外的写入表，本期无业务诉求。
- Linux 平台：只需在平台枚举与扩展名白名单里增加一项，其余逻辑不变。
- 对象直链/CDN：见决策 2 的「何时该重新考虑」。
