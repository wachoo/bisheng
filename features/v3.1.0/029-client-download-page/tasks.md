# Tasks: G-WORK Desktop APP 下载

**关联规格**: [spec.md](./spec.md)
**版本**: v3.1.0

---

## 状态

| 步骤 | 状态 | 备注 |
|------|------|------|
| spec.md | ✅ 已评审 | 2026-12-10 用户确认 |
| design.md | ✅ 已评审 | 2026-12-10 用户确认 |
| tasks.md | ✅ 已拆解 | 2026-12-10 |
| 实现 | ✅ 已完成 | 12 / 12；验证记录见文末 |
| 2026-12-15 迭代 | ✅ 已完成 | 3 / 3；APP下载改名、上传时间列、SHA-256 保存与返回 |

---

## Tasks

### Wave 1 — 后端基础

- [x] **T001**: 表模型 `dsh_client_package`
  **文件**: `src/backend/bisheng/dsh/domain/models/client_package.py`
  **逻辑**: SQLModel 表；字段见 design §4.2；`(platform, version)` 唯一约束；自动被 `model_discovery` 发现（启动 `create_all` 建表）。
  **回滚**: 新表无既有数据；回滚删除代码后手动 `DROP TABLE dsh_client_package` 即可（对象文件可另行清理）。
  **覆盖 AC**: AC-02, AC-04
  **依赖**: 无

- [x] **T002**: 错误码 26177–26179
  **文件**: `src/backend/bisheng/common/errcode/dsh.py`
  **逻辑**: `DshClientPackageInvalidError(26177/400)`、`DshClientPackageConflictError(26178/409)`、`DshClientPackageNotFoundError(26179/404)`；加入 `DSH_ERROR_TYPES`。
  **覆盖 AC**: AC-03, AC-04, AC-12
  **依赖**: 无

- [x] **T003**: 错误码三语文案
  **文件**: `src/frontend/packages/locales/src/api_errors/{zh-Hans,en,ja}.json`
  **逻辑**: 26177/26178/26179 各一条；`pnpm --filter @bisheng/locales build` 已生成产物。
  **覆盖 AC**: AC-03, AC-04, AC-12
  **依赖**: T002

### Wave 2 — 后端服务与接口

- [x] **T004**: Repository
  **文件**: `src/backend/bisheng/dsh/domain/repositories/client_package.py`
  **逻辑**: list(published_only) / get / create(唯一冲突转 26178) / set_published / delete。
  **依赖**: T001, T002

- [x] **T005**: Service + 单元测试
  **文件**: `src/backend/bisheng/dsh/domain/services/client_package.py`、`src/backend/test/dsh/test_client_packages.py`
  **逻辑**: 平台/版本/扩展名/大小校验；存储适配器；发布/下线；删除；公开列表过滤；下载仅允许已发布。
  **测试**: 10 项通过（SQLite + FakeStorage，不依赖中间件）。
  **覆盖 AC**: AC-02, AC-03, AC-04, AC-05, AC-06, AC-07, AC-09, AC-11, AC-12
  **依赖**: T004

- [x] **T006**: API 端点 + 路由作用域
  **文件**: `src/backend/bisheng/dsh/api/endpoints/client_packages.py`、`src/backend/bisheng/dsh/api/router.py`
  **逻辑**: 管理 4 个端点（`get_admin_user`）；公开 2 个端点（scope PUBLIC，`no-store`）；下载 `StreamingResponse` + 附件头。
  **覆盖 AC**: AC-01, AC-02, AC-03, AC-04, AC-05, AC-06, AC-07, AC-08, AC-09, AC-10, AC-11, AC-12, AC-13
  **依赖**: T005

### Wave 3 — 前端

- [x] **T007**: API 客户端
  **文件**: `src/frontend/platform/src/controllers/API/clientPackages.ts`
  **逻辑**: 公开列表/下载 URL + 管理列表/上传(multipart)/发布切换/删除。
  **依赖**: T006

- [x] **T008**: 管理页签
  **文件**: `src/frontend/platform/src/pages/DshPage/client-download/ClientDownloadAdmin.tsx`、`sections.ts`、`index.tsx`
  **逻辑**: `/dsh?tab=client-download`：上传表单（平台/版本/文件）、列表、发布/下线、删除确认；仅全局管理员可写（子租户管理员只读）；i18n。
  **覆盖 AC**: AC-01, AC-02, AC-03, AC-04, AC-05, AC-06, AC-07, AC-08
  **依赖**: T007

- [x] **T009**: 公开下载页
  **文件**: `src/frontend/platform/src/pages/ClientDownload/ClientDownloadPage.tsx`
  **逻辑**: 免登录页面，按平台分组展示已发布包、空状态、失败提示、下载按钮。
  **覆盖 AC**: AC-09, AC-10, AC-11, AC-13, AC-14
  **依赖**: T007

- [x] **T010**: 路由注册（两套路由器）
  **文件**: `src/frontend/platform/src/routes/index.tsx`
  **逻辑**: `/zh/enterprise` 同时注册到 `publicRouter` 与 `privateRouter`。
  **覆盖 AC**: AC-09, AC-14
  **依赖**: T009

- [x] **T011**: 文案（管理页签 + 公开页，三语）
  **文件**: `platform/public/locales/{zh-Hans,en-US,ja}/bs.json`
  **逻辑**: `dsh.clientDownload`、`dsh.clientDownloadForm.*`、`dsh.clientDownloadPage.*`。
  **依赖**: T008, T009

### Wave 4 — 验证

- [x] **T012**: 质量门禁与回归
  **逻辑**: 见下方「验证记录」。
  **依赖**: T006, T010, T011

---

## 已完成的其他改动（同批提交）

- 帮助文档链接替换：`platform/src/layout/MainLayout.tsx`（2 处）、`platform/src/pages/LoginPage/login.tsx`（1 处），改为用户提供的微信 smartpage 链接。
- `features/v3.1.0/release-contract.md` 登记 F029 领域对象与变更记录。

## 验证记录（2026-12-10）

- 后端：`uv run pytest test/dsh/test_client_packages.py` → 10 passed；`ruff check` / `ruff format --check` 通过（改动文件）。
- 前端：`pnpm --filter bisheng typecheck` → 全量 strict 通过；`eslint` 改动文件通过；`pnpm check-i18n` → no new drift。
- 前端测试：`src/test/clientDownloadPage.test.tsx`、`src/test/clientDownloadAdmin.test.tsx`、`src/pages/DshPage/dshPageNavigation.test.tsx` → 25 passed。
- 全量 platform vitest：22 个文件 / 70 项失败，均为既有失败（例如 `dshMarket.test.tsx` 引用不存在的 `dsh.unified.usage` 标签、`f114ConcreteScope` 2 项、知识空间/审批相关）；与本次改动无交集。`test/dsh` 全量因本机缺 `fakeredis` 在既有 `test_mobile_access.py` 收集失败，亦与本次无关。

## 实际偏差记录

- T008 增加可见性/只读门禁：页签只对全局管理员显示；组件内仍保留 `canEdit` 门禁作为纵深防御，后端由 `get_admin_user` 拒绝。已回写 design §7（不推翻已确认决策）。
- 实现细节：公开页文案 key 放在 `dsh.clientDownloadPage.*`（复用 bs 命名空间，避免新增顶层命名空间）。

## 上线后修复与部署记录（2026-12-10）

- 部署首版后公开页报「暂时无法获取下载信息」：`needsBrowserScope` 把 `/api/v1/client-packages` 当作需要管理租户 bootstrap 的业务接口，未登录访客先打 `/api/v1/admin/request-scope/bootstrap` 得 401 后中止请求。修复：`packages/api-client/src/browserScope.ts` 免 bootstrap 命名空间加入 `client-packages`，`browserScope.test.ts` 固定两条断言（commit `b56627d4d2`）。已回写 design §5 #8。
- 部署验证（ai.cggc.tech，uat/ecs-ali 分支）：启动日志 `Created 1 missing model tables: dsh_client_package`；`/zh/enterprise/` 200；匿名 `GET /api/v1/client-packages` 返回 `{"data":[]}`；匿名 `GET /api/v1/dsh/admin/client-packages` 401；`dsh/browser-config` 的 `download_url` 已指向 `https://ai.cggc.tech/zh/enterprise/`；无痕窗口渲染空状态「暂无可下载版本，请稍后再来」。
- 部署期间 demo 盘曾到 96%，构建清理后回到 85%；ES 触发 flood-stage 把 17 个索引置为 `read_only_allow_delete=true`，已清除并复核为 0（单节点 yellow 属正常）。
- 上传慢优化（2026-12-10）：两层 nginx（edge 与 frontend）默认把整个 multipart 请求体先攒盘再转发，数百 MiB 安装包会在服务器上多写/读两遍盘。已为 `/api/v1/dsh/admin/client-packages` 增加精确匹配 location，关闭 `proxy_request_buffering`，边收边转发；`docker/nginx/conf.d/default.conf`、`docker/nginx/tls/conf.d/bisheng.conf`、`src/frontend/nginx.conf` 三处同步，线上两跳已 reload 验证（匿名 POST 仍 401，公开列表/页面 200）。剩余耗时由客户端上行带宽决定，属链路限制。

## 迭代任务（2026-12-15）

- [x] **T013**: 后端保存并返回安装包 SHA-256
  **文件**: `src/backend/bisheng/dsh/domain/models/client_package.py`、`src/backend/bisheng/dsh/domain/services/client_package.py`、`src/backend/bisheng/dsh/api/endpoints/client_packages.py`、`src/backend/bisheng/core/database/alembic/versions/v3_1_0_f029_client_package_sha256.py`、`src/backend/test/dsh/test_client_packages.py`
  **逻辑**: 模型新增可空 `sha256` 列（历史记录兼容）；上传时按 1 MiB 分块计算 SHA-256 并在 finally 中 `seek(0)` 回绕文件流；公开/管理视图返回 `sha256`，下载响应在摘要存在时带 `X-Checksum-Sha256`；Alembic 修订基于 3.1.0 发布线当前 head `v310_merge_uat310_heads`。
  **覆盖 AC**: AC-02, AC-15
  **依赖**: 无

- [x] **T014**: 前端页签改名与上传时间列
  **文件**: `src/frontend/platform/public/locales/{zh-Hans,en-US,ja}/bs.json`、`src/frontend/platform/src/pages/DshPage/client-download/ClientDownloadAdmin.tsx`、`src/frontend/platform/src/controllers/API/clientPackages.ts`、`src/frontend/platform/src/test/clientDownload{Admin,Page}.test.tsx`
  **逻辑**: `dsh.clientDownload` 三语分别改为「APP下载」/「APP download」/「アプリのダウンロード」；管理列表新增「上传时间」列并展示 `created_at`（UTC 转本地时间）；前端包类型增加 `sha256: string | null`。
  **覆盖 AC**: AC-01, AC-02, AC-15
  **依赖**: T013

- [x] **T015**: 文档同步与验证
  **文件**: `features/v3.1.0/029-client-download-page/{spec,design,test-cases,tasks}.md`
  **逻辑**: 更新 AC、数据表/接口契约、已知坑、测试用例与验证记录。
  **依赖**: T013, T014

## 验证记录（2026-12-15）

- 后端：`BISHENG_GATEWAY_HMAC_SECRET=test-only .venv/bin/python -m pytest test/dsh/test_client_packages.py test/database/test_alembic_single_head.py -q` → 15 passed（本地 `bisheng/config.yaml` 的 `!env` 要求该环境变量，仅测试进程注入占位值）；`ruff check` / `ruff format --check` 通过（改动文件）；`.venv/bin/python -m alembic heads` → 单 head `v310_f029_client_package_sha256`。
- 前端：`pnpm exec vitest run src/test/clientDownloadAdmin.test.tsx src/test/clientDownloadPage.test.tsx src/pages/DshPage/dshPageNavigation.test.tsx` → 3 files / 25 passed；`pnpm --filter bisheng typecheck` → 1136 strict files 通过；改动文件 ESLint 通过；`pnpm check-i18n` → no new drift。
- `bash scripts/arch-guard.sh` 通过（无输出）。

## 迭代任务（2026-12-15 第二批）

- [x] **T016**: 前端拖拽上传与跨页面进度
  **文件**: `src/frontend/platform/src/store/clientPackageUploads.ts`、`src/frontend/platform/src/pages/DshPage/client-download/clientPackageUpload.ts`、`src/frontend/platform/src/components/ClientPackageUploadPanel.tsx`、ClientDownloadAdmin、MainLayout、`controllers/API/clientPackages.ts`、`test/clientDownloadAdmin.test.tsx`、`test/clientPackageUploadPanel.test.tsx`
  **逻辑**: 管理页上传区支持拖拽/点击选择并按平台校验扩展名/大小；提交后调用 `startClientPackageUpload` 立即释放表单；上传管理器用 XHR `onUploadProgress` 更新全局 Zustand store，进度面板挂载在 MainLayout，离开当前路由仍可见；上传成功递增 `revision` 触发列表刷新；store 遵守 C7 不直接调 HTTP。
  **覆盖 AC**: AC-01, AC-02, AC-16
  **依赖**: 无

- [x] **T017**: SHA-256 去重与客户端获新升级接口
  **文件**: `src/backend/bisheng/dsh/domain/models/client_package.py`、`repositories/client_package.py`、`services/client_package.py`、`api/endpoints/client_packages.py`、`api/router.py`、`common/errcode/dsh.py`、`core/database/alembic/versions/v3_1_0_f029_client_package_sha256_unique.py`、`test/dsh/test_client_packages.py`、`packages/locales/src/api_errors/*`
  **逻辑**: 模型/迁移新增 `uq_dsh_client_package_sha256` 唯一约束；上传先校验同版本（26178）再校验同 hash（26180 新错误码），仓库层并发冲突按 hash 区分；新增 PUBLIC `GET /api/v1/client-packages/latest`，按平台/处理器取最新已发布记录并用 `current_sha256` 与存储的 `sha256` 比较 `has_update`；错误码 26180 三语文案生成。
  **覆盖 AC**: AC-04, AC-15, AC-17, AC-18
  **依赖**: 无

- [x] **T018**: 操作列发布/下线改为开关控件与文档同步
  **文件**: `ClientDownloadAdmin.tsx`、`features/v3.1.0/029-client-download-page/{spec,design,tasks,test-cases}.md`、`platform/public/locales/{zh-Hans,en-US,ja}/bs.json`
  **逻辑**: 操作列使用 `@bisheng/ui` `Switch`（small）替代发布/下线文字按钮，带逐行 loading 与失败回弹；补充拖拽/上传进度/升级接口/开关操作相关三语文案与文档。
  **覆盖 AC**: AC-01, AC-05, AC-06
  **依赖**: T016, T017

## 验证记录（2026-12-15 第二批）

- 后端：`BISHENG_GATEWAY_HMAC_SECRET=test-only .venv/bin/python -m pytest test/dsh/test_client_packages.py test/database/test_alembic_single_head.py -q` → 19 passed；`ruff check` / `ruff format --check` 通过（改动文件）；`.venv/bin/python -m alembic heads` → 单 head `v310_f029_client_package_sha256_unique`。
- 前端：`pnpm exec vitest run src/test/clientDownloadAdmin.test.tsx src/test/clientDownloadPage.test.tsx src/test/clientPackageUploadPanel.test.tsx src/pages/DshPage/dshPageNavigation.test.tsx` → 4 files / 29 passed；`pnpm --filter bisheng typecheck` → 1614 strict files 通过；改动文件 ESLint 通过；`pnpm check-i18n` 与 `pnpm --filter @bisheng/locales check` 通过。
- `bash scripts/arch-guard.sh` 通过（无输出）。

## 迭代任务（2026-12-15 第三批）

- [x] **T019**: 上传去重仅按 hash，同版本不同 hash 允许保留并做发布冲突保护
  **文件**: `src/backend/bisheng/dsh/domain/models/client_package.py`、`repositories/client_package.py`、`services/client_package.py`、`api/endpoints/client_packages.py`、`common/errcode/dsh.py`、`core/database/alembic/versions/v3_1_0_f029_client_package_drop_version_unique.py`、`test/dsh/test_client_packages.py`、`packages/locales/src/api_errors/*`
  **逻辑**: 移除 `(platform, arch, version)` 唯一约束（取代 T017 的上传同版本拦截），上传仅按 `sha256` 查重（26180）；同版本不同 hash 的新包保存为未发布；管理视图返回 `has_published_conflict`；发布时服务检查同平台/处理器/版本是否已有其他已发布记录，冲突返回 26178；下线/删除旧记录后冲突解除；26178 文案更新为发布冲突说明。
  **覆盖 AC**: AC-04, AC-17, AC-19
  **依赖**: 无

- [x] **T020**: 列表「发布」列开关与操作列仅删除
  **文件**: `ClientDownloadAdmin.tsx`、`ClientPackageUploadPanel.tsx`、`store/clientPackageUploads.ts`、`clientPackageUpload.ts`、`controllers/API/clientPackages.ts`、`public/locales/{zh-Hans,en-US,ja}/bs.json`、`test/clientDownloadAdmin.test.tsx`、`test/clientPackageUploadPanel.test.tsx`
  **逻辑**: 「状态」列改「发布」列；开关移入「发布」列，冲突行禁用并显示提示；操作列只保留删除按钮；上传任务保存 `has_published_conflict` 并在全局面板成功态提示先下线/删除旧版本。
  **覆盖 AC**: AC-01, AC-05, AC-06, AC-19
  **依赖**: T019

## 验证记录（2026-12-15 第三批）

- 后端：`BISHENG_GATEWAY_HMAC_SECRET=test-only .venv/bin/python -m pytest test/dsh/test_client_packages.py test/database/test_alembic_single_head.py -q` → 21 passed；Ruff 通过；`.venv/bin/python -m alembic heads` → 单 head `v310_f029_client_package_drop_version_unique`。
- 前端：`pnpm exec vitest run src/test/clientDownloadAdmin.test.tsx src/test/clientDownloadPage.test.tsx src/test/clientPackageUploadPanel.test.tsx src/pages/DshPage/dshPageNavigation.test.tsx` → 4 files / 30 passed；`pnpm check-i18n`、`@bisheng/locales check` 通过。

## 迭代任务（2026-12-15 第四批）

- [x] **T021**: APP下载页增加客户端下载地址预览窗口
  **文件**: `src/frontend/platform/src/pages/DshPage/client-download/ClientDownloadPreviewPanel.tsx`、`ClientDownloadAdmin.tsx`、`DshPage/index.tsx`、`public/locales/{zh-Hans,en-US,ja}/bs.json`、`test/clientDownloadAdmin.test.tsx`
  **逻辑**: 参考外观设置 `BrandPreviewPanel` 的粘性 aside 与 mock 浏览器框架；从 DshPage 已有 `dsh/browser-config.download_url` 传入，在模拟浏览器框架内通过 iframe 渲染完整客户端下载页，并在页面顶部提供唯一一处「前往客户端下载地址」新窗口跳转超链接（预览地址栏仅展示文本）；未配置时展示空状态；管理页主区域改为左侧内容 + 右侧预览的响应式两栏布局。
  **覆盖 AC**: AC-20
  **依赖**: 无

## 验证记录（2026-12-15 第四批）

- 前端：相关 4 个测试文件 32 passed；1615 个 strict 文件类型检查通过；改动文件 ESLint、`pnpm check-i18n` 与 arch-guard 通过。

## 迭代任务（2026-12-15 第五批）

- [x] **T022**: 公开下载页去 BISHENG 品牌并补充分享元信息
  **文件**: `src/frontend/platform/vite.config.mts`、`src/frontend/platform/src/pages/ClientDownload/ClientDownloadPage.tsx`、`src/frontend/platform/public/assets/g-work-desktop.{svg,png}`、`src/frontend/platform/src/test/clientDownloadPage.test.tsx`
  **逻辑**: 新增 Vite `client-download-page-html` 构建插件，产出独立 `build/zh/enterprise/index.html`：静态 `<title>G-WORK Desktop</title>`、中文描述与 OG/Twitter 元信息、G-WORK Desktop 图标，并移除 `brand-runtime.js` 防止租户品牌覆盖；页面组件运行时同步设置标题与 favicon 并在卸载时恢复；原平台其他页面不受影响。
  **覆盖 AC**: AC-21
  **依赖**: 无

## 验证记录（2026-12-15 第五批）

- 前端：`clientDownloadPage.test.tsx` 与 `clientDownloadAdmin.test.tsx` 9 passed；通过 `vite build --outDir /tmp/gwork-enterprise-build` 验证生成 `zh/enterprise/index.html`（无 BISHENG 标题、无 brand-runtime、含新标题/描述/OG 元信息与 G-WORK 图标）。

## 迭代任务（2026-12-15 第六批）

- [x] **T023**: 公开下载页分享 logo 改为系统浏览器标签图标（上传/更新后生效）
  **文件**: `src/backend/bisheng/brand/domain/services/brand_service.py`、`src/backend/bisheng/brand/api/endpoints/brand.py`、`src/backend/bisheng/api/router.py`、`src/backend/test/brand/test_brand_service.py`、`src/backend/test/api/test_route_login_guard.py`、`src/frontend/packages/api-client/src/requestScopeRoutes.json`、`src/frontend/platform/vite.config.mts`、`src/frontend/platform/src/pages/ClientDownload/ClientDownloadPage.tsx`、`src/frontend/platform/src/test/clientDownloadPage.test.tsx`
  **逻辑**: 品牌服务新增 `get_favicon()` 读取当前配置的 favicon 对象；新增 PUBLIC `GET /api/v1/brand/favicon` 返回上传的图标字节（未上传/读取失败 302 到内置默认图标，`no-store`）；Vite 生成页的 `<link rel="icon">`、`og:image` 与页面运行时 favicon 统一指向该稳定地址；移除硬编码 `g-work-desktop.{svg,png}` 分享图文件。
  **覆盖 AC**: AC-21
  **依赖**: T022

## 迭代任务（2026-12-15 第七批）

- [x] **T024**: 预览支持点击刷新，下载地址改为「客户端下载地址」链接
  **文件**: `src/frontend/platform/src/pages/DshPage/client-download/ClientDownloadPreviewPanel.tsx`、`ClientDownloadAdmin.tsx`、`public/locales/{zh-Hans,en-US,ja}/bs.json`、`test/clientDownloadAdmin.test.tsx`
  **逻辑**: 预览标题改为可点击刷新按钮（同时显示刷新图标，点击通过重新挂载 iframe 重新加载预览）；移除主区域独立「前往客户端下载地址」按钮；预览头部「客户端下载地址」徽标在已配置地址时作为唯一跳转超链接在新窗口打开该地址，未配置时保持普通徽标且无链接。
  **覆盖 AC**: AC-20
  **依赖**: T021

## 迭代任务（2026-12-16 第八批）

- [x] **T025**: 获新升级接口支持按版本号 + SHA-256 检测最新版本
  **文件**: `src/backend/bisheng/dsh/domain/services/client_package.py`、`src/backend/bisheng/dsh/api/endpoints/client_packages.py`、`src/backend/test/dsh/test_client_packages.py`
  **逻辑**: `GET /api/v1/client-packages/latest` 新增可选参数 `current_version`，与 `current_sha256` 共同判断 `has_update`：提供版本号时按语义化版本比较、不降级，同版本按 hash 是否变化判定重建更新；仅 hash 时沿用旧逻辑；返回最新已发布安装包 `package`（含 `version`、`sha256`、`download_url`）。
  **覆盖 AC**: AC-18
  **依赖**: T017

## 迭代任务（2026-12-16 第九批）

- [x] **T026**: APP下载列表支持编辑与图标化操作，预览跳转文案调整
  **文件**: `src/backend/bisheng/dsh/domain/{repositories,services}/client_package.py`、`src/backend/bisheng/dsh/api/endpoints/client_packages.py`、`src/backend/test/dsh/test_client_packages.py`、`src/frontend/platform/src/controllers/API/clientPackages.ts`、`src/frontend/platform/src/pages/DshPage/client-download/{ClientDownloadAdmin,ClientDownloadPreviewPanel}.tsx`、`public/locales/{zh-Hans,en-US,ja}/bs.json`、`src/frontend/platform/src/test/clientDownloadAdmin.test.tsx`
  **逻辑**: 管理端新增 `PATCH /api/v1/dsh/admin/client-packages/{id}` 元数据编辑能力（可修改平台/处理器/版本号，保持文件/SHA-256 不变，校验扩展名与平台匹配，已发布冲突返回 26178）；列表操作列改为编辑、删除两个纯图标按钮（aria-label/title 保留可访问名称）；预览头部链接文案改为「前往客户端下载页」。
  **覆盖 AC**: AC-01, AC-20, AC-22
  **依赖**: T025

## 迭代任务（2026-12-16 第十批）

- [x] **T027**: 安装包编辑支持多段落变更日志
  **文件**: `src/backend/bisheng/dsh/domain/{models,repositories,services}/client_package.py`、`src/backend/bisheng/dsh/api/endpoints/client_packages.py`、`src/backend/bisheng/core/database/alembic/versions/v3_1_0_f029_client_package_changelog.py`、`src/backend/test/dsh/test_client_packages.py`、`src/frontend/platform/src/controllers/API/clientPackages.ts`、`src/frontend/platform/src/pages/DshPage/client-download/ClientDownloadAdmin.tsx`、`src/frontend/platform/src/pages/ClientDownload/ClientDownloadPage.tsx`、`public/locales/{zh-Hans,en-US,ja}/bs.json`、`src/frontend/platform/src/test/clientDownload{Admin,Page}.test.tsx`
  **逻辑**: `dsh_client_package` 新增可空 `TEXT` 字段 `changelog`（迁移 `v310_f029_client_package_changelog`）；PATCH 通过 `model_fields_set` 区分未提交与清空，服务端统一换行并 trim、限制 20000 字符；管理端编辑弹窗增加带字数统计的多行文本框；公开下载页以 `whitespace-pre-line` 保留段落与换行展示。
  **覆盖 AC**: AC-18, AC-22, AC-23
  **依赖**: T026

## 验证记录（2026-12-16 第十批）

- 后端：`test/dsh/test_client_packages.py`、`test/database/test_alembic_single_head.py` 29 passed；Ruff check/format 通过；Alembic head 为 `v310_f029_client_package_changelog`。
- 前端：`clientDownloadAdmin.test.tsx` 与 `clientDownloadPage.test.tsx` 10 passed；`pnpm --filter bisheng typecheck` 通过；改动文件 ESLint 通过；`pnpm check-i18n` 与 arch-guard 通过。

## 验证记录（2026-12-16 第九批）

- 后端：`test/dsh/test_client_packages.py` 24 passed；Ruff 通过。
- 前端：`clientDownloadAdmin.test.tsx` 与 `clientDownloadPage.test.tsx` 10 passed；`pnpm --filter bisheng typecheck` 通过；改动文件 ESLint 通过；`pnpm check-i18n` 与 arch-guard 通过。

## 验证记录（2026-12-16 第八批）

- 后端：`test/dsh/test_client_packages.py`（含版本号比较、同版本 hash 重建、不降级、预发布版本）通过；Ruff 通过。

## 验证记录（2026-12-15 第七批）

- 前端：`clientDownloadAdmin.test.tsx` 与 `clientDownloadPage.test.tsx` 9 passed；`pnpm --filter bisheng typecheck` 通过；改动文件 ESLint 通过。

## 验证记录（2026-12-15 第六批）

- 后端：`test/brand/test_brand_service.py` 7 passed（上传 favicon 字节/类型读取、默认回退 302、响应头）；`test/admin/test_request_scope_registry.py` 等 scope 元数据校验通过；Ruff 通过；`export_request_scopes.py` 已重新生成 `requestScopeRoutes.json`（新增 `GET /api/v1/brand/favicon`，scope `public`）。
- 前端：`clientDownloadPage.test.tsx` 4 passed；受影响 4 个前端测试文件 33 passed；`pnpm --filter bisheng typecheck` 通过；`vite build --outDir /tmp/gwork-enterprise-build-favicon` 产物校验 `<link rel="icon" href="/api/v1/brand/favicon">`、`og:image` 同地址、标题仍为 `G-WORK Desktop`。
