# Design: G-WORK Desktop APP 下载

**关联**: [spec.md](./spec.md) · [tasks.md](./tasks.md)
**版本**: v3.1.0
**最后更新**: 2026-12-15

---

## 1. 目标与非目标

- **目标**：给部署提供一个「管理员上传 → 发布 → 公开下载」的 G-WORK Desktop 安装包通道：管理端在 `/dsh` 新增「APP下载」页签（列表含上传时间、拖拽与后台异步上传、「发布」列开关控制发布/下线、操作列仅删除），上传时保存安装包 SHA-256，供上传去重与客户端获新升级判断及下载校验；公开页 `域名/zh/enterprise/` 免登录展示已发布安装包。
- **非目标**：Linux、客户端自动下载安装流程、下载统计、CDN/外链、按租户分发、安装包签名校验（仅提供 SHA-256 摘要）。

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
- **原因**：需要内容去重（`sha256` 唯一约束）、发布状态、删除单条与对象键管理；JSON 方案在并发上传与删除对象时无法保证一致性。新表通过 `create_all` 创建；后续为已有表增加字段（`arch`、`sha256`）、调整约束使用 Alembic 修订（版本唯一约束已按同版本不同内容可共存的要求移除）。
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

### 决策 5：SHA-256 由服务端在上传时分块计算并持久化

- **备选**：
  - A. 服务端上传时流式计算并保存 `sha256`，列表接口返回、下载响应附带校验头。
  - B. 由前端计算后随 multipart 提交；C. 下载时临时计算。
- **选定**：A。
- **原因**：摘要必须来自服务端实际保存的字节，不能信任客户端自报值（B 既不能防篡改，也容易与存储内容脱节）；下载时计算（C）无法在下载前告知客户端期望摘要，且每次下载重复读取大文件。
- **实现约束**：上传文件是落盘临时文件，服务端按 1 MiB 分块读取计算 SHA-256，随后 `seek(0)` 再交给 MinIO 流式写入，避免整包进内存或指针停在文件尾导致上传空对象。
- **历史数据**：新增列可为空，早于本功能上传的记录 `sha256=null`；下载仍可用但不发送校验头，重新上传同版本可生成摘要。

### 决策 6：拖拽上传与跨页进度放全局 Store + 页面外上传管理器

- **备选**：
  - A. 全局 Zustand store 存上传任务状态，页面同级的 `clientPackageUpload.ts` 负责 API/进度；MainLayout 挂载固定进度面板。
  - B. 状态留在 `ClientDownloadAdmin` 组件内；C. 后端 Celery 异步任务。
- **选定**：A。
- **原因**：当前上传请求本身由浏览器 XHR 完成，SPA 路由切换不会中断请求，但组件卸载会丢失本地进度状态。把任务状态放到全局 store 后，离开 `/dsh` 或其他管理页仍能看到进度；上传完成时递增 `revision`，列表页仍在挂载时自动刷新。后端已流式落盘/MinIO，不需要为一次浏览器上传额外引入任务队列。
- **约束**：C7 禁止 store 直接调用 HTTP，store（`src/store/clientPackageUploads.ts`）只提供状态动作，API 调用留在 `src/pages/DshPage/client-download/clientPackageUpload.ts`。上传进度只保证 SPA 页面切换期间可见；整页刷新/关闭会中止浏览器请求，本方案不承诺跨刷新续传。
- **拒绝/校验**：拖拽区与文件选择共用本地类型/大小校验（1024 MiB），服务端仍做最终校验；进度面板区分“上传中（X%）→ 上传完成、正在保存 → 已上传/上传失败”，失败保留错误原因并支持清除已完成任务。

### 决策 7：上传只按 SHA-256 去重；版本冲突在发布时人工解决

- **备选**：按 `(platform, arch, version)` 唯一约束拦截上传；或允许同版本不同 hash 共存、只阻止同版本同时发布。
- **选定**：上传只按服务端计算的 `sha256` 去重（唯一约束 `uq_dsh_client_package_sha256` + 服务层写对象前预检）；移除 `(platform, arch, version)` 唯一约束（Alembic `v310_f029_client_package_drop_version_unique`）；发布时由服务检查是否存在同平台/处理器/版本的已发布记录。
- **原因**：相同安装包改版本号/文件名重复上传会产生垃圾对象与重复记录，必须按内容 identity 拦截；但同版本号重打包（hash 不同）是合理重建场景，不能在上传阶段丢弃，否则管理员必须先删旧包才可以上传新包。允许先保留新包，列表/上传结果返回 `has_published_conflict`，管理员自行下线或删除旧已发布记录后再启用新包。
- **并发与约束**：`sha256` 唯一约束保证并发同内容上传只有一条成功，仓储层 `IntegrityError` 按 hash 命中返回 26180；`(platform, arch, version)` 不再唯一，故并发同版本不同内容均可入库，但发布前的服务检查（`has_published_version_conflict`）和开关禁用保证不会同时发布两条同版本记录。`sha256` 可空以兼容历史记录，MySQL/DM8 唯一约束允许多个 NULL。

### 决策 8：客户端获新升级接口按版本号 + SHA-256 判断

- **接口**：`GET /api/v1/client-packages/latest?platform=<windows|macos>&arch=<x64|arm64>&current_version=<version>&current_sha256=<64-hex>`（PUBLIC，`no-store`）。
- **响应**：
  ```json
  { "has_update": true, "package": { "...公开安装包视图..." } }
  ```
  无已发布包时 `package=null, has_update=false`；提供 `current_version` 时，最新版本更旧则不降级（`false`），更新则 `true`，版本相同则按 `current_sha256` 是否不同判定（未传摘要为 `false`）；仅传 `current_sha256` 时摘要相同 `false`、不同或未传 `true`；两者都未传时有已发布包即 `true`。
- **原因**：桌面客户端需要按自身版本号确认是否有更新，同时同一版本重打包时必须凭 SHA-256 识别内容变化；版本比较采用语义化比较（数字段逐段比较，正式版高于预发布版），不向更高版本客户端回退旧包。最新包排序沿用公开列表的 `created_at DESC, id DESC`，保证与公开页“最新版本”一致。
- **参数校验**：platform/arch 复用上传归一化规则；`current_version` 复用版本号规则；`current_sha256` 支持大小写十六进制但必须为 64 位；非法参数返回 26177。

## 4. 系统现状

### 4.1 数据流

**上传**：`/dsh`「APP下载」页签 → 拖拽/点击选择文件 → `startClientPackageUpload` 写入全局上传 store 并发起 `POST /api/v1/dsh/admin/client-packages`（multipart，携带 XHR 进度）→ 校验平台/处理器/版本/扩展名/大小 → 分块计算 SHA-256 并回绕文件流 → 按 hash 查重（26180）→ MinIO `client-packages/<id>/<filename>` → 写 `dsh_client_package`（`published=false`，含 `sha256`）→ 返回/列表附带 `has_published_conflict`；全局进度面板显示进度/结果，如冲突则提示先下线/删除旧版本，成功后列表自动刷新。

**发布/下线**：「发布」列 `Switch` → `PATCH /api/v1/dsh/admin/client-packages/{id}` `{published:true|false}` → 发布前检查同平台/处理器/版本是否已有其他已发布记录（冲突返回 26178）；无冲突则更新状态与 `published_at`（开关 loading 锁拨，失败回弹保留原状态并提示；冲突行开关禁用并展示提示，操作列仅保留删除）。

**公开下载**：`域名/zh/enterprise/` → `GET /api/v1/client-packages` → 只返回 `published=true` 且平台在 `windows/macos` 的记录（含 `sha256`）→ 点击下载 → `GET /api/v1/client-packages/{id}/download` → 校验已发布 → 流式读取 MinIO → 附件响应（摘要可用时带 `X-Checksum-Sha256`）。

**客户端获新升级判断**：`GET /api/v1/client-packages/latest?platform=...&arch=...&current_version=...&current_sha256=...` → Repository 取该平台/处理器最新已发布记录 → 按版本号与 `sha256` 对比得出 `has_update` → 返回最新包公开视图。

### 4.2 关键数据结构

表 `dsh_client_package`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | str(32) PK | uuid4 hex |
| `platform` | str(16) | `windows` / `macos` |
| `arch` | str(16) | `x64` / `arm64` |
| `version` | str(64) | 管理员填写，如 `3.1.0` |
| `file_name` | str(255) | 上传文件名（已取 basename） |
| `object_key` | str(512) | `client-packages/<id>/<file_name>` |
| `size` | int | 字节数 |
| `sha256` | str(64) nullable | 安装包字节的 SHA-256 小写十六进制；历史数据为 null |
| `published` | bool | 默认 false |
| `created_at` / `published_at` | datetime | UTC，去时区存储（沿用项目约定） |

唯一约束：仅 `(sha256)`（`uq_dsh_client_package_sha256`，历史 NULL 允许多行）。(`platform, arch, version`) 可重复（hash 不同）。`sha256` 列由 Alembic 修订 `v310_f029_client_package_sha256` 添加，hash 唯一约束由 `v310_f029_client_package_sha256_unique` 添加，版本唯一约束由 `v310_f029_client_package_drop_version_unique` 移除；新库由 `create_all` 直接按当前模型建表。

公开响应（`GET /api/v1/client-packages`，包在 `resp_200` 的 `data` 里）：

```json
[{ "id": "...", "platform": "windows", "arch": "x64", "version": "3.1.0", "file_name": "G-WORK-Desktop-3.1.0.exe",
   "size": 123456789, "sha256": "<64-hex>", "published_at": "2026-12-10T02:00:00",
   "download_url": "/api/v1/client-packages/<id>/download" }]
```

管理响应在公开字段上增加 `published`、`created_at`、`has_published_conflict`（存在其他同平台/处理器/版本的已发布记录时为 `true`，用于禁用发布开关并提示先下线/删除旧记录）。

获新升级响应（`GET /api/v1/client-packages/latest`，包在 `resp_200` 的 `data` 里）：

```json
{ "has_update": true, "package": { "id": "...", "platform": "windows", "arch": "x64",
  "version": "3.1.1", "file_name": "G-WORK-Desktop-3.1.1.exe", "size": 123456790,
  "sha256": "<64-hex>", "published_at": "2026-12-15T02:00:00",
  "download_url": "/api/v1/client-packages/<id>/download" } }
```

### 4.3 关键模块职责

| 模块 / 文件 | 职责 | 不做什么 |
|---|---|---|
| `dsh/api/endpoints/client_packages.py` | HTTP：multipart、流式响应、权限依赖、返回 `sha256`/下载校验头/最新升级判断 | 不写校验细节与摘要计算 |
| `dsh/domain/services/client_package.py` | 校验平台/版本/文件、hash 去重、分块计算 SHA-256、存储、发布冲突检查/删除、列表、升级判断 | 不碰 HTTP |
| `dsh/domain/repositories/client_package.py` | 表读写、按 hash 查询、同版本已发布冲突查询、最新已发布查询、hash 唯一约束冲突转换 | 不访问对象存储 |
| `dsh/domain/models/client_package.py` | SQLModel 表声明（版本唯一 + hash 唯一） | — |
| `platform/.../DshPage/client-download/*` | 管理页签 UI：拖拽、「发布」列开关、删除、下载地址预览窗口 | 不直连 axios（走 API 层） |
| `platform/.../DshPage/client-download/ClientDownloadPreviewPanel.tsx` | 参考外观设置 `BrandPreviewPanel` 的粘性预览窗口，展示并跳转 `dsh/browser-config.download_url` | 不发起额外请求（由 DshPage 已有配置传入） |
| `platform/src/store/clientPackageUploads.ts` | 全局上传任务状态（C7：不调 HTTP） | 不发起请求 |
| `platform/src/pages/DshPage/client-download/clientPackageUpload.ts` | 上传管理器：调 API、上报进度、更新 store | 不渲染 UI |
| `platform/src/components/ClientPackageUploadPanel.tsx` | MainLayout 固定上传进度面板 | 不依赖当前路由 |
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
| 9 | 上传文件先算 SHA-256 再交给 MinIO，哈希后文件指针在 EOF | 忘记 `seek(0)` 会把空文件或截断内容写入对象存储 | 服务层分块读取后在 `finally` 中 `file.seek(0)`，测试中的假存储按当前指针读取以固定该行为 |
| 10 | 历史安装包在加列前已存在，服务器无法在 DDL 里安全回填摘要（迁移只允许 DDL） | 强制 `NOT NULL` 会导致升级失败或摘要失真 | `sha256` 列可空；历史行返回 `null`，下载不带校验头；重新上传生成新摘要 |
| 11 | 前端 store 受 C7 约束不能直接发起 HTTP，但上传进度/状态需要跨页面保留 | 把 API 调用放进 store 会违反架构守卫 RULE-6 | store 只存任务与进度动作，HTTP 调用集中在 `clientPackageUpload.ts` 管理器，由页面事件触发 |
| 12 | 浏览器刷新/关闭会中止 XHR，SPA 内路由切换不会 | 误以为“后台任务”可以跨刷新续传会导致进度面板与真实任务脱节 | 规格明确只保证 SPA 内离开当前页面仍可见/继续；面板成功后保留可清除，失败显示原因 |
| 13 | 升级判断若用 `version` 字符串会受手填错误或“换版本不换包/换包不换版本”影响 | 客户端误判是否需要更新 | 统一以数据库保存的 `sha256` 对比，最新包与公开页使用同一 `created_at DESC, id DESC` 排序 |
| 14 | 移除版本唯一约束后，同一 `(platform, arch, version)` 可同时存在多条记录（hash 不同） | 误以为版本仍唯一或同时发布两条同版本包，会导致客户端下载到哪条不确定 | 上传不按版本拦截；发布时服务检查 `has_published_version_conflict` 并拒绝，列表返回 `has_published_conflict` 禁用开关并提示；需人工下线/删除旧版本再启用新包 |
| 15 | 前端表格列需区分「发布」状态与「操作」动作 | 开关留在操作列/状态列显示文字不符合最新交互 | 「发布」列使用 `Switch`（冲突时禁用并显示提示），操作列仅保留「删除」按钮 |
| 16 | 平台 SPA 所有路由共用 `index.html`，静态 `<title>`/favicon 为 BISHENG；分享抓取不会执行 `brand-runtime.js` | 外部分享 `/zh/enterprise/` 时链接卡片仍显示 BISHENG 的 logo 与文案 | Vite 构建插件额外产出 `zh/enterprise/index.html`：G-WORK Desktop 标题/描述/OG 元信息、移除 `brand-runtime.js`；页面组件运行时设置标题；页面与分享 logo 统一由 PUBLIC `GET /api/v1/brand/favicon` 提供系统当前品牌 favicon（上传/更新后立即生效，`no-store`） |
| 17 | 品牌 favicon 上传到 MinIO 后 runtime-config 返回的是 7 天有效期的预签名 URL，而分享抓取需要稳定且可更新的公开图片地址 | 直接把预签名 URL 写进静态分享页会过期，且 Vite 构建时无法知道上传后的对象路径；分享抓取也不执行 JS | 新增 PUBLIC `GET /api/v1/brand/favicon`：按当前品牌配置从 public bucket 读取上传的 favicon 并直接返回字节与正确 Content-Type；未上传或读取失败时 302 到内置默认 favicon；响应 `Cache-Control: no-store`，静态分享页与页面运行时都引用该稳定地址 |

## 6. 对外契约与依赖

### 6.1 提供给别人的

- `GET /api/v1/client-packages`（PUBLIC）— 已发布安装包列表，`Cache-Control: no-store`；每条记录包含 `sha256`（历史记录可为 `null`）。
- `GET /api/v1/client-packages/latest`（PUBLIC）— 按 `platform`/`arch` 查询最新已发布安装包，可选 `current_version` / `current_sha256` 返回 `has_update` 与 `package`，`Cache-Control: no-store`。
- `GET /api/v1/client-packages/{id}/download`（PUBLIC）— 附件流；未发布/不存在返回 404（错误码 26179）；摘要存在时带 `X-Checksum-Sha256` 响应头。
- `GET/POST /api/v1/dsh/admin/client-packages`、`PATCH/DELETE .../{id}`（PLATFORM，全局管理员）— 管理端使用；上传成功后返回含 `sha256`、`created_at` 的管理视图。
- `GET /api/v1/brand/favicon`（PUBLIC）— 当前系统品牌 favicon 图片（外观设置上传/更新后即生效），公开下载页 `<link rel="icon">` 与分享图使用；未上传时 302 到内置默认图标；`Cache-Control: no-store`。

### 6.2 我依赖的

- `dsh` 模块的请求作用域装配（`dsh/api/router.py`）与 `UserPayload.get_admin_user`。
  - 风险：若 dsh 路由改挂载前缀或作用域，管理端接口路径会一起变。
- MinIO 存储客户端与 bucket 初始化（`core/storage/minio`）。
  - 风险：`get_minio_storage_sync` 的租户前缀/桶选择变化会影响对象键解析；本功能不使用租户前缀，改动时要回归下载。
- 平台 SPA 路由与 i18n（`bs` 命名空间）。
  - 风险：登录态路由器切换逻辑变化时，公开页可能掉进登录页（见 §5 #1）。

### 6.3 错误码（模块 261，新增 26177–26180）

| 码 | 场景 | HTTP |
|---|---|---|
| 26177 | 平台/版本/扩展名/大小/升级查询 hash 非法 | 400 |
| 26178 | 同平台/处理器/版本已有已发布记录，需先下线或删除 | 409 |
| 26179 | 安装包不存在或未发布 | 404 |
| 26180 | 相同 SHA-256 的安装包文件已存在 | 409 |

新增文案写入 `packages/locales/src/api_errors/{zh-Hans,en,ja}.json` 并生成产物。

## 7. 非功能与安全

- 安装包是部署级对象：页签只对全局管理员（`role === "admin"` 或 `is_global_super`）显示，后端管理接口用 `get_admin_user` 再拒绝一次；子租户管理员看不到该页签。
- 文件名取 basename 并过滤控制字符；对象键服务端生成，杜绝路径穿越。
- 大小上限 1024 MiB；超出返回 26177，不落对象。
- 下载响应带 `X-Content-Type-Options: nosniff`、`Content-Disposition: attachment`（含 RFC 5987 `filename*`）；摘要可用时带 `X-Checksum-Sha256`。
- 列表接口 `no-store`，发布/下线立即生效。
- 删除先删库再删对象；对象删除失败只记录日志（孤儿对象不影响正确性）。
- 安装包 SHA-256 由服务端对上传字节计算，不接受客户端提交值；管理端列表展示上传时间（`created_at`，UTC 转为浏览器本地时间）。
- 上传只按 SHA-256 去重并由数据库唯一约束兜底，前端拖拽区校验仅作即时反馈，不替代后端校验；同版本不同 hash 的发布冲突通过服务检查、开关禁用与 26178 拒绝处理，需管理员人工处理旧记录。
- 上传进度状态保存在内存 store，仅当前页面会话生命周期内有效；不持久化文件内容或跨刷新任务。

## 8. 测试策略

- 后端：服务层单测（校验、同 hash 内容去重、同版本不同 hash 允许上传、同版本已发布冲突拒绝发布、下线/删除旧记录后新包可发布、发布过滤、下载只允许已发布、上传后 `sha256` 与文件字节一致且流指针回绕、升级判断按 hash 匹配/不匹配/未提供、非法 hash 拒绝）；管理/公开视图返回 `sha256` 与冲突标记；SQLite 内存库 + 假存储，不依赖 MinIO；Alembic 单 head 测试。
- 前端：公开页渲染已发布列表与空状态；管理页签的拖拽选择、后台上传进度（上传中 → 处理中 → 成功）、上传时间列渲染、「发布」列开关切换与冲突禁用提示、操作列仅删除；全局上传面板进度、冲突提示与清除已完成；`store` 不直接调用 HTTP；vitest。
- 手工：
  - 管理端 `https://<域名>/dsh?tab=client-download`：拖拽 Windows/macOS 安装包 → 上传 → 切换页面仍看到进度 → 发布开关。
  - 公开页 `https://<域名>/zh/enterprise/`（无痕窗口、不登录）：看到已发布版本并可下载。
  - 关闭发布开关后刷新公开页：版本消失；非法扩展名/超大文件/重复 hash 上传被拒。

## 9. 后续改进（本期不做）

- 分页/搜索：安装包数量按版本增长后再加；当前一次性列表足够。
- 下载次数统计与最近下载时间：需要额外的写入表，本期无业务诉求。
- Linux 平台：只需在平台枚举与扩展名白名单里增加一项，其余逻辑不变。
- 对象直链/CDN：见决策 2 的「何时该重新考虑」。
