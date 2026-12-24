# F032 任务清单

v3.1.0 · [需求](spec.md) · [设计](design.md) · 2026-12-24
## 状态 · v1.0

| 步骤 | 状态 | 备注 |
|---|---|---|
| spec.md | ✅ 已评审 | 需求范围及 v1.0 已确认 |
| design.md | ✅ 已评审 | 已确认独立记录与三秒查询 |
| tasks.md | ✅ 已拆解 | 逐条追溯 AC |
| 实现 | 已发布到阿里云 UAT | 服务器端验证通过，开发机外部 HTTPS 连接被重置 |

## Wave 1 基础设施和测试

- [x] **T001** 基础设施。依赖: 无。docker/docker-compose.yml 的 API、Worker 传入独立仪表盘变量，默认关闭。src/backend/bisheng/common/errcode/server.py 增加 10032，并从 src/frontend/packages/locales/src/api_errors 生成三语资源。现有表无需迁移，回滚沿用原部署值。
- [x] **T002** 服务测试。依赖: T001。src/backend/test/common/test_commercial_features.py 在隔离配置表验证默认、能力上限、保存重读、冲突、审计及事务回滚。覆盖 AC: AC-03, AC-04, AC-05, AC-16, AC-17, AC-18
- [x] **T003** 接口测试。依赖: T001。在同一测试模块用测试客户端覆盖 /api/v1/settings/commercial-features 及公开生效状态的成功、身份拒绝、错误数据与更新可见性。覆盖 AC: AC-01, AC-02, AC-04, AC-14, AC-16, AC-17
- [x] **T004** 仪表盘测试。依赖: T001。src/backend/test/telemetry_search/test_dashboard_feature_gate.py 模拟授权和资源，检验基础可读、关闭时高级读写与分享受限及重新授权。覆盖 AC: AC-11, AC-12, AC-13

## Wave 2 后端

- [x] **T005** 服务。依赖: T002。src/backend/bisheng/common/services/commercial_features.py 和 common/repositories/implementations/config_repository_impl.py 实现按键读、原子版本核验、平台偏好与同事务审计，提供 read 和 save。仅写 F032。
- [x] **T006** API。依赖: T003、T005。src/backend/bisheng/api/v1/endpoints.py 与 api/router.py 注册平台超管 GET/PUT 和公开 /env/commercial-features，保留原 pro 和登录判断。
- [x] **T007** 仪表盘。同步 src/backend/test/permission/test_f048_dashboard_permissions.py 两个复制用例的高级能力前置条件。依赖: T004、T005。src/backend/bisheng/telemetry_search/domain/{utils.py,services/dashboard.py} 按 §4.1 对资源、组件与数据集校验，保留 F048。

## Wave 3 Platform 与验收

- [x] **T008** 平台。依赖: T006、T007。src/frontend/platform/src/controllers/API、contexts/locationContext.tsx、pages/SystemPage、BuildPage、DshPage、Dashboard 对接独立保存、恢复同步、入口收起与旧数据清理。public/locales 三语同步。Client 无业务改动，Worker 无任务或租户上下文变更。
- [x] **T009** 平台验证。依赖: T008。src/frontend/platform/src/pages/SystemPage/components 与 contexts 下 Vitest 检查禁用、保存、错误恢复、草稿和同步。按设计 §7 在 /sys 切换并检查第二窗口 /dashboard、/dsh、/build/client，验证角色、原策略与登录入口不变。覆盖 AC: AC-01, AC-02, AC-03, AC-04, AC-05, AC-06, AC-07, AC-08, AC-09, AC-10, AC-11, AC-12, AC-13, AC-14, AC-15, AC-16, AC-17, AC-18
- [x] **T010** 交付。依赖: T009。对 feat/3.1.0 做架构守卫、回归和 SDD 审查，独立工作树移植到 wa/uat/ecs-ali，按设计 §7 验证发布。

## 实际偏差记录

- 本地已有同名发版线引用，使用仓库 F005 先例的连字符分支名。

## 检查记录

- 2026-12-24，前端 10 个测试文件 73 项通过。覆盖开关、冲突、同步、仪表盘失效、配置草稿、部门设置、DSH、权限与原入口。三语校验通过。
- 后端针对性回归 221 项通过。另有运行时层 7 项及路由命名 1 项失败，在 f56531679f 独立副本复现。未改这些基线预期。Ruff 的既有导入顺序及四个全角标点提示在基线一致。架构守卫只有原 endpoints.py 的 RULE-3 提示。
- 独立配置测试使用 SQLite 和模拟角色验证真实路由、版本冲突、审计和回滚。共享环境仅执行只读发布冒烟 test/e2e/test_e2e_commercial_features.py，不拨动实际开关。不在共享环境构造测试租户。DM8、真实多角色浏览器及网关联动未实测。
- 交互复核清单见 design.md §7。补充核对 /dsh?tab=content-safety 和 /build/client 的入口，比较开关前后 /log 的历史记录、/sys 的未保存 YAML 和部门基本设置。

## UAT 交付记录 · 2026-12-24

- 特性提交 `23750284a9`，从 `cae2b72abe` 快进到 `wa/uat/ecs-ali@b313988993`。两个补丁的稳定 patch-id 相同。UAT 工作树 126 项后端测试、73 项前端测试及三语检查通过。主线平台 typecheck 和改动文件 ESLint 通过。
- 服务器空间有限。使用 UAT 锁文件在独立工作树构建两个前端，由 Workbench 上传并校验摘要。在服务器使用原 Dockerfile 的 Nginx 阶段打包，后端按原 Dockerfile 构建。回滚镜像后缀 `v3.1.0-bak-20261224-104934`。两份本地 TLS 配置保持不变。
- API、Worker、前端运行镜像与候选镜像一致。后端 healthy，Worker 有成功任务。服务器固定目标 IP 访问站点、工作台、系统配置、两个环境接口均返回 200，管理详情未登录返回 401。容器内直接执行只读 E2E 函数通过，两项部署能力均关闭。
- 开发机固定同一 IP 的 HTTPS 连接被重置，外部访问未验证通过。未改 DNS、网关、环境变量或线上策略，未用真实超管开启功能。

## v1.1 工作台本地审查 · 2026-12-24

| 步骤 | 状态 | 备注 |
|---|---|---|
| spec.md | ✅ 已评审 | 需求发现和 v1.1 规格均已确认，AC-01 至 AC-24 |
| design.md | ✅ 已评审 | 本地部署、入口范围、策略执行与升级兼容 |
| 测试用例与任务拆解 | ✅ 已拆解 | 21 条 QA 用例，T011 至 T017 |
| 实现与交付 | 已部署到阿里云 UAT | 服务端验收通过，开发机外部连接被重置 |

### Wave 4 部署能力与后端回归

- [x] **T011** 基础设施。无依赖。docker/.env.example、docker/docker-compose.yml 为 API 和 Worker 传入 BISHENG_WORKBENCH_CONTENT_SAFETY，缺省关闭。沿用 Celery headers → ContextVar 的 tenant_id。无表变更，回退见设计 §7.3。
- [x] **T012** 后端测试。依赖 T011。src/backend/test/common/test_commercial_features.py 隔离配置和策略路由，验证部署矩阵、旧偏好、权限、即时状态、冲突和回滚。test/sensitive_word/test_workbench_chat_policy.py、test/linsight/test_workbench_content_safety_task.py 检查运行条件、任务拦截，修复测试夹具。test/e2e/test_e2e_commercial_features.py 校验公开状态。覆盖 AC: AC-01, AC-02, AC-03, AC-04, AC-05, AC-07, AC-08, AC-09, AC-14, AC-16, AC-17, AC-18, AC-19, AC-20, AC-21, AC-23, AC-24
- [x] **T013** 后端服务。依赖 T012。src/backend/bisheng/common/services/commercial_features.py 新增 workbench_supported()，入口首次关闭，read/save 返回 gateway_supported，runtime 增加 workbench_controls。sensitive_word/domain/services/sensitive_word_policy_service.py 按部署支持与所属租户有效策略执行。
- [x] **T014** 后端 API。依赖 T013。src/backend/bisheng/sensitive_word/api/endpoints/policies.py 在租户鉴权后检查 workbench_chat 管理读写，关闭后拒绝旧页，不影响其他业务。

### Wave 5 平台和交付

- [x] **T015** Platform 测试。依赖 T012。src/frontend/platform/src/contexts/commercialSync.test.tsx、pages/SystemPage/components/CommercialSettings.test.tsx、pages/DshPage/dshPageNavigation.test.tsx、pages/BuildPage/bench/DailyChatConfig.test.tsx 验证本地保存、旧服务同步、网关隔离及恢复。回归工作台、仪表盘、企微和任务策略。覆盖 AC: AC-01, AC-03, AC-06, AC-07, AC-08, AC-09, AC-10, AC-11, AC-12, AC-13, AC-14, AC-15, AC-16, AC-17, AC-19, AC-20, AC-21, AC-22
- [x] **T016** Platform 实现。依赖 T014、T015。src/frontend/platform/src 下 controllers/API、types/api/app.ts、contexts/locationContext.tsx 兼容新旧状态，pages/SystemPage/components/CommercialSettings.tsx 与 public/locales 三语提示范围，pages/BuildPage/bench/DailyChatConfig.tsx 仅授权且开启时挂载并保存面板。Client 无变更。
- [x] **T017** 交付。依赖 T016。按设计 §7 验证、审查和移植至 wa/uat/ecs-ali，Workbench 复核偏好及部署变量，备份后发布并验证健康、状态与企微。

### v1.1 验证记录

- T011 至 T016 任务检查通过。后端基线 3 个测试缺少请求对象或审计身份，按真实签名补齐夹具并隔离流控和记忆服务。新增断言在旧实现失败，更新后 125 项通过。覆盖独立企微扫码与静默入口、租户词表、流式输出、任务拦截、入口收起后的策略读写及仪表盘。
- 隔离 HTTP 验证通过。使用本机临时 FastAPI、SQLite、模拟超管和配置，连续核对初始关闭、开启、恢复关闭，版本依次为 0、1、2。公开工作台状态随之变化，网关状态始终关闭。
- 平台 11 个文件 76 项测试通过，含工作台实际面板的读取、保存、收起及普通用户拒绝。类型、三语、改动文件 ESLint 和架构守卫通过。全量平台 ESLint 与 01abd0e3ca 副本逐条一致，777 个错误和 1 个警告。Ruff 保留原有 10 处中文标点 RUF001，其余检查通过。
- SDD 代码审查核对边界、认证与租户、并发、脱敏、测试、风格和文档。无新增阻断问题。DM8、真实网关、实际企微授权及多窗口真人验收未覆盖，手动步骤见设计 §7.1。共享 UAT 仅做只读验证。

### v1.1 UAT 发布记录 · 2026-12-24

- 352ea3d7d4 移植到 wa/uat/ecs-ali 的 beed68efc0，稳定 patch-id 一致。独立工作树复跑后端 125 项、平台 76 项及三语检查通过。使用 UAT 锁文件构建两端静态资源，Workbench CLI 上传后核对 SHA-256，通过仓库的 Nginx 打包阶段生成前端镜像。后端用原 Dockerfile 构建。
- Workbench 确认 8.148.80.67 的旧 F032 偏好和已启用工作台策略数均为 0，无需调整数据。仅增加 BISHENG_WORKBENCH_CONTENT_SAFETY=true。后端和 Worker 的 BISHENG_PRO、BISHENG_DASHBOARD_PRO 仍为 false。已备份环境和两份 TLS 配置，回滚镜像标签为 v3.1.0-bak-20261224-114619。
- 三个运行镜像与候选一致，代理重载成功。启动期间短暂出现 502，随后两个 API 进程均启动完成，/health 返回 200、Docker healthy、Worker 有成功任务。固定目标 IP 的服务器 HTTPS 验证通过，首页、工作台、系统配置页及两项环境接口均为 200，中文提示已更新，匿名管理详情为 401。
- 容器内只读 E2E 通过，服务读取 revision=0、supported.controls=true、enabled.controls=false、gateway_supported=false。企微可用性接口分普通浏览器和企微客户端返回 qr、silent。未在共享 UAT 实际拨动入口或登录。开发机固定 IP 访问 /sys 的 HTTPS 连接仍被重置，外部链路未实证。
