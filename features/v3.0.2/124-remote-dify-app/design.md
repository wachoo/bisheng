# F124 远端 Dify 应用接入设计

**版本** v3.0.2 · **设计基线** `origin/dev@78e3a7964` · **日期** 2026-12-08

[需求与验收标准](./spec.md) · [开发任务](./tasks.md) · [版本契约](../release-contract.md)

## 1. 目标

为 G-Work 的应用资源接入远端 Dify WebApp。构建页管理配置和上下线，具备发布权限的用户发布已保存的 URL 版本，工作台将生效版本交给浏览器嵌入。Dify 负责应用运行、页面内容、终端认证和会话历史，G-Work 看板按上线事实计入数字员工数量。

## 2. 实现约束

遵循 [架构宪章 C1–C8](../../../docs/constitution.md) 和 F114 应用授权契约。后台与处理存量审批的 worker 读取同一数据库中的 URL 版本和发布记录。Dify 实例来源由应用配置按环境注入，经 API 与 worker 同步加载，空配置时禁止新建、发布及解析正式地址。

采用 `remote_dify.sources` 配置，每项包含 `origin`、`webapp_path_prefixes` 和可空的 `allowed_query_keys`。例如允许一个 Dify 站点的 `/chat/`、`/chatbot/` 和 `/workflow/`，最终前缀和常规页面参数以实例发布样本为准。接受 HTTP 与 HTTPS 绝对 URL，按协议、主机和端口匹配来源，按路径段匹配发布入口。HTTP 的默认端口为 80，HTTPS 的默认端口为 443。拒绝用户名或密码、认证参数、未登记参数、片段、控制字符、反斜杠及不明确编码的路径。Dify 使用与工作台不同的主机名。浏览器的工作台 Cookie 按主机匹配，换端口无法隔离 Cookie。生产配置可空，测试配置同时支持隔离样本和明确登记的联调来源。

构建保存、发布、恢复和工作台每次打开都重新核对站点配置。地址校验为本地解析，服务端仅处理登记和授权，不访问用户填写的 URL。应用卡片、日志、审计载荷和工作台路径仅带应用或发布标识。授权后的构建、工作台和存量审批详情按其用途取得地址，相关响应禁止缓存。

## 3. 主要决策

| 决策 | 采用方式与理由 | 何时重审 |
| --- | --- | --- |
| 应用身份 | 复用 `app` ID、所有者、F048 授权与在线状态，以 `app_kind` 区分 `hosted` 和 `remote_dify`。保持同一个 `35` 会让既有列表开关和客户端把远端当作托管运行入口，因此向构建和工作台列表单独投影 `40`。授权及资产键继续使用原应用身份。 | 外部应用出现独立的组织归属、权限模型或生命周期。 |
| 发布 | 对齐工作流和助手，保存检查 `edit`，发布检查 `publish`，下线检查 `unpublish`。发布事务写入 URL 快照和生效指针。远端此前的审批记录继续使用原有处理入口，托管应用使用自己的包预检和部署审批。 | 远端应用需要同步 Dify 自身的上线或回滚。 |
| 使用入口 | 工作台独立路由读取受控地址，浏览器直接加载跨域 iframe。原生 `AppRoot` 和 `AppChatEntry` 会初始化平台会话，托管 `/apps/{slug}` 走 app-proxy 与 OBO，均对应其它运行方式。 | 两套实例无法按目标工作台域、SSO 或浏览器策略提供稳定嵌入；届时根据实际限制重新确认接入方式。 |
| 统计 | 沿用 `app:<id>` 和 F122 正式上线采集，监控目录携带远端来源以排除执行指标。工作台访问只是个人最近使用记录。Dify 查询真实运行需控制台权限或单独的应用 API Key，WebApp URL 无法提供统一调用数据。 | 增加经授权的 Dify 统计数据源并明确调用定义与归因。 |

## 4. 源码现状与目标流程

### 4.1 构建、身份和列表

- `AppTempSheet.tsx` 是新建类型入口。`CreateApp.tsx` 的现有 `formData.url` 是图标，远端地址单独用 `webapp_url`。`BuildPage/apps.tsx` 的类型过滤、标签和批量授权动作需识别远端应用。应用卡片和配置页按 F048 权限及状态展示发布、下线、恢复。配置页在保存后提供发布动作，存在存量审批时显示对应状态。
- `app_runtime/domain/services/app_provision_service.py` 已提供草稿、唯一标识、持久化的 F048 Owner Grant 与失败补偿。远端创建用 `UserPayload.get_app_creator_user` 门禁，复用应用与所有者登记，将远端草稿与应用记录一并写入。托管部署入口的额外发布权限校验保留在托管分支。应用源类型在创建后不可改。托管 `/apps/{slug}`、包部署、运行数据和预览子流程只接受 `hosted`。
- `database/models/flow.py` 的三段联合查询为构建页、广场和最近使用投影统一的 `flow_type`。保留托管 `35`，为 `remote_dify` 投影 `40`，通过 `App.app_kind` 区分，同一 app ID 仍对应权限资源 `app`。后端将两者都归入应用授权和非会话分类。`api/services/workflow.py` 的运行层开关只过滤托管类型，远端来源可用性独立配置。
- 管理列表在 SQL 分页前按类型、状态和管理租户筛选。无标签及含标签的广场分页保留托管应用的 `online/stopped`，远端仅包含活动租户内 `online` 且有 `use` 权限的应用。最近使用在排序前按在线和 `use` 筛选远端条目。即使托管运行层关闭，`_tag_resource_types` 仍将启用的远端类型映射到 `app` 标签。目录返回 `app_state` 与来源，只有托管应用投影 `slug`。

### 4.2 发布数据与状态

| 存储 | 字段与用途 |
| --- | --- |
| `app` | 添加 `app_kind`，历史行和旧代码创建的行默认 `hosted`。沿用 `state` 管理 `draft`、`online`、`stopped` 和 `deleted`。`current_version_id`、`pending_version_id` 继续表达托管包版本。 |
| `app_remote_dify_config` | 一应用一行，`app_id`、`tenant_id`、`draft_url`、可空 `inflight_release_id`、`current_release_id` 和 `staged_release_id`。草稿保存与发布按应用串行。存量审批继续使用在途版本指针。 |
| `app_remote_dify_release` | 发布 ID、应用 ID、租户、发布人 ID（沿用 `applicant_user_id` 字段）、发布时应用所有者、`version_no`、不可变 `webapp_url` 和上一生效版本 ID。直接发布的审批实例 ID 为空。终态字段记录已生效、待恢复或存量审批结束原因。应用 ID 与版本号的组合唯一，非空审批实例 ID 唯一。 |

MySQL 和 DM8 使用相同关系结构与 SQLAlchemy 语义。以 `uv run alembic heads` 实测得到的唯一基线 `f122_merge_assistant_heads` 为起点，落地时重新检查。远端查询由 Repository 使用当前租户、已验证 App 与同一应用的版本 ID；业务层和 API 层使用服务和应用接口。配置及版本表的租户注册、迁移、字段长度和索引一并实现。应用旧行迁移后可继续由既有 `AppVersionDao` 读取其托管版本。

1. `RemoteDifyPublishService` 从应用和登录用户解析当前租户，经 F048 检查 `publish` 后读取草稿。检查动作与工作流发布一致，编辑和保存仍由独立的 `edit` 入口检查。发布始终读取已保存的 URL，并在生效前重验来源配置。
2. 发布、编辑、下线和恢复共用 App 行锁。发布事务写入版本快照并更新对应指针，同地址重复请求复用当前目标版本。草稿首次上线沿用 `AppStateService.transition_remote_dify`，通过 `catalog_publication` 记录建设数量。发布失败回滚本次状态和版本变更。
3. 存量审批保留原来的详情阅读、撤回、异常处置和 worker 执行路径。审批执行依据冻结的应用、租户、发布 ID、地址和人工批准记录，重新核对申请人及权限。未终结的存量审批持有在途版本指针，直接发布遇到该指针时返回状态冲突。解除占位前需按原流程处理该单，直接发布不获取旧审批实例的行锁。

| 原状态与动作 | 结果 |
| --- | --- |
| `draft` 发布 | 设 `current_release_id`，进入 `online`。 |
| `online` 发布新地址 | 更新 `current_release_id`，保持 `online`。 |
| `online` 下线 | 进入 `stopped`，保留已生效版本。 |
| `stopped` 发布新地址 | 更新 `staged_release_id`，保持 `stopped`。 |
| `stopped` 由有发布权限的人恢复 | 优先将待恢复版本移到 `current_release_id` 并清空待恢复指针，否则沿用原当前版本。重验来源后进入 `online`。 |
| `deleted` 执行或恢复 | 拒绝转换，不提供工作台地址。 |

### 4.3 工作台

工作台登录后的 `MainLayout` 下新增 `apps/remote-dify/:appId`，浏览器路径为 `/workspace/apps/remote-dify/:appId`，复用 `MenuApprovalPluginGate` 的 `apps` 插件检查。桌面保留 `WorkbenchSidebar` 与右侧满高区域。移动端保留菜单和返回入口。`explore.tsx`、`AgentCard.tsx` 与 `useAppCenter.ts` 判别远端类型并导航到统一地址，使用工作台返回地址或可信的目录来源。应用切换器和原生会话入口只展示可创建原生会话的应用。

使用端根据应用 ID 向后端取 URL。员工启动、广场和最近使用走 `/api/v1/workbench/` 下的个人入口。广场和最近使用复用既有处理函数，通过个人入口避开构建端的管理租户。服务用登录用户的活动租户读取应用，并明确校验同租户、`app_kind`、在线、当前发布 ID、菜单可用性和 F048 `use`。管理员的跨租户授权捷径不能越过应用本身的同租户校验。个人最近使用沿用 `UserLink`，在授权成功后记录打开。远端最近使用列表重新检查在线和 `use`。将新路由加入 `MainLayout` 的实时页面判断，离开时卸载 iframe，返回时重新取地址。

React iframe 具有可访问标题和 `referrerPolicy="no-referrer"`，加载同源的专用嵌入文档。工作台通过同源消息传入已批准的地址，嵌入文档校验窗口、来源和 URL，并创建具有 `allow-scripts allow-forms allow-same-origin` 的 Dify iframe。地址只进入嵌入页面的运行内存及远端 iframe 的 `src`。两层文档都拒绝与工作台同主机名的地址。顶层导航和弹窗保持禁用。保留返回和手动重试，重试重新读取已发布入口。跨域 `load` 事件无法判断真实 HTTP、登录或执行结果。

Compose 挂载的 `docker/nginx/conf.d/default.conf`、镜像默认 `src/frontend/nginx.conf` 和 Helm 均在专用文档 `/workspace/remote-dify-frame.html` 的 `Content-Security-Policy: frame-src` 放行配置的 HTTP 与 HTTPS 来源。空配置使用 `frame-src 'none'`。后端精确校验初始地址，浏览器按 CSP 检查后续导航，其中 HTTP 来源可匹配同主机的 HTTPS 升级。这项策略的作用范围限于专用文档，工作台 SPA 的订阅文章和洞察产物沿用各自的 `srcdoc` 路径。专用文档绕开 Service Worker 预缓存与导航回退，每次加载读取网关当前策略。若已有统一网关策略，工作台应可以加载同源专用文档，并由该文档的响应约束远端来源。Dify 响应头、认证重定向和第三方 Cookie 结合真实用户浏览器验收。HTTP Dify 按公司内网 HTTP 工作台入口联验，HTTPS 工作台仍受浏览器的混合内容策略约束。

Compose 在 `.env` 设置空格分隔的 `BS_REMOTE_DIFY_ORIGINS`，Helm 使用 `remoteDifyOrigins`。后台 API、worker 和前端容器读取同一组 HTTP 或 HTTPS 来源，配置项只填协议、主机和可选端口。前端容器启动时生成 CSP 的 Nginx 映射，从允许范围中移除与请求主机或转发主机同名的全部来源，浏览器同时执行两项策略。后台默认使用 Dify 的聊天、工作流、文本生成及 Agent 发布路由。若两个实例有自定义路径，使用同来源的 `remote_dify.sources` 配置所需的路径前缀。升级环境的实际挂载 Nginx 配置须读取上述映射。外层代理传入单个浏览器访问主机名和可选端口，并在验收时核对最终响应头。

### 4.4 看板

`company_board/domain/repositories/catalog.py` 在线 `App` 投影保留 `app:<id>`，附带 `app_kind`，远端生成 `execution_observation="external"`。`publication.py` 在插入草稿时登记 `publication-watch`，实际首次进入 `online` 后记录首发日期和台账。`ledger.py` 和 `boards.py` 读取首次发布事实。用同一资产 ID 保留上线、变更、下架后再恢复的业务关系，数字员工数量与监控「纳入管理的资产」均包括在线远端应用。

远端应用排除在 `Activity.tsx` 的活跃排行、`Impact.tsx` 的任务明细和 `scene_usage.py` 的调用明细范围之外。主题、场景和台账等资产关系沿用原 ID。`monitoring.py::add_terminal_stats` 和 API 的 `BoardAsset`、`OperationalAsset` 保留适用性字段。健康、覆盖率和未监测计数及下钻复用 `execution_observation != "external"` 作为筛选条件，无采集证据的原生资产仍计未监测。远端在保留的资产或历史场景关联明细中展示「未接入统计」。`runtime.py` 继续从真实终态事实聚合调用。以一个有采集、一个未监测和一个远端在线样本验证覆盖率为 1/2，另验全部资产均为远端时覆盖率无分母。同步指标字典、页面文案及对账入口。

## 5. 容易触发的故障

| 容易忽略的事实 | 后果与处理入口 |
| --- | --- |
| 保存草稿和发布是不同操作。 | 持有编辑权限的用户能保存地址。只有发布权限通过检查后，已保存地址才进入生效或待恢复版本。 |
| 历史任务可能在换版后重试。 | 存量审批用原在途指针保护冻结地址，结束后才开放直接发布，避免旧 worker 覆盖新版。 |
| 当前托管权限适配器的可见状态不等于在线，应用运行层开关还会过滤类型 35。 | 使用入口另查在线与版本，远端类型独立于运行开关。保留托管 app-proxy 路径并保护它只接受托管应用。 |
| `admin_scope.py` 会向 `/api/v1/workstation` 和 `/api/v1/apps` 注入构建端选中的管理租户。 | 员工启动 API 走独立的工作台前缀，并回归当前活动租户与管理选中租户不同的管理员账号。 |
| 联合查询后的权限裁剪、分页和筛选在不同列表入口执行。 | 单改构建页可能导致广场、最近使用或标签列表缺项。对照 `WorkFlowService` 的三个列表路径、`FlowDao` 投影和工作台 `used` 路径做组合回归。 |
| 工作台直接进入原生应用路由会打开会话壳，站点根 `/apps/{slug}` 会被代理截获。 | 使用 `/workspace/apps/remote-dify/:appId` 和 SPA history fallback，覆盖目录点击、刷新、返回和移动端。 |
| 在线事件决定首发日期，单写审计或仅改状态字段可能失去采集。 | 状态转换保留 `catalog_publication` 执行选项，按首次实际可用对账。 |

## 6. 接口与模块契约

| 接口或数据 | 请求与响应 | 使用方 |
| --- | --- | --- |
| `POST /api/v1/remote-dify-apps` | `{name, description?, logo?, webapp_url}`，返回 `{id, app_kind, app_state}` | Platform 构建入口 |
| `GET /api/v1/remote-dify-apps/{app_id}` | 编辑权限可读元数据、草稿地址和生效地址。若有存量审批则返回相应发布状态，响应 `no-store`。 | Platform 配置面板 |
| `PATCH /api/v1/remote-dify-apps/{app_id}` | `{name?, description?, logo?, webapp_url?}`，返回保存状态 | Platform 配置面板 |
| `POST /api/v1/remote-dify-apps/{app_id}/publish` | 直接发布已保存草稿，返回 `{app_state, release_id, current_release_id, staged_release_id}` | Platform 发布按钮 |
| `POST /api/v1/remote-dify-apps/{app_id}/stop`、`/resume` | 返回 `{app_state, current_release_id?}`，状态改变与版本指针同事务提交 | Platform 下线与恢复 |
| `POST /api/v1/remote-dify-apps/{app_id}/withdraw` | `{expected_instance_id}`，返回审批状态，校验当前存量申请与业务绑定 | Platform 撤回存量审批 |
| `POST /api/v1/workbench/remote-dify/{app_id}/launch` | 使用登录会话，成功 `{name, webapp_url, release_id}`。无权限、跨租户和未知统一显示应用不可用，已授权且已下线可显示已下线。全部响应 `Cache-Control: no-store`，Client 在当前页面呈现结果。 | Client 嵌入页 |
| 审批详情 | `release_target="remote_dify"`。通过任务/实例/管理详情各自的阅读门禁后，追加 `remote_dify_review={submitted_url, previous_url}`，由 `AppPublishDetailPanel.tsx` 和 Platform 异常详情渲染。既有 `current_visibility` 保持其可见范围含义，通用冻结详情与申请载荷仅存标识。 | Client 审批中心、Platform 审批异常页 |
| 统一列表和看板 | `flow_type=40`、`app_kind="remote_dify"`、`app_state`。看板以 `execution_observation="external"` 派生指标参与规则。既有调用方应容忍缺少可选来源字段。 | 构建页、广场、最近使用、领导及监控看板 |

后端路由经端点、应用或领域服务进入仓储。`app_runtime` 管理应用资源、草稿、地址约束和状态。`app_publish` 管理版本、发布资格、审批绑定和审批详情，在 `AppPublishScenarioHandler` 按冻结发布来源分发。`approval` 负责通用审批与 outbox，业务衔接通过应用层接口。`workstation` 通过应用层读取已获准的工作台入口。前端 API 请求沿用 Platform `controllers/API` 和 Client `api`，列表和 i18n 资源按各自应用维护。

管理前缀 `/api/v1/remote-dify-apps` 在后端 `admin_scope.py` 纳入管理租户处理，写操作在后端期望范围和 Platform `controllers/managementScope.ts` 同步注册，沿用 `X-Management-Tenant`。创建时核对创建者的自然人归属与目标租户，避免在非成员租户创建所有者授权。构建页切换管理租户后清空地址详情和编辑状态，旧租户的迟到请求按既有范围校验拒绝。

## 7. 测试与可观测

单元和集成测试覆盖 URL 来源和路径、发布权限、当前租户、并发版本以及看板口径。分别验证直接首次上线、线上换址、下线后发布待恢复版本、显式恢复和存量审批占位。存量执行回归保留人工审批、outbox 补投、重试、撤回和撤权覆盖。MySQL 在隔离环境验证，DM8 纳入发布线回归。原生会话和托管应用用已有入口回归。

浏览器验收用独立 Compose 项目与独立卷，实际入口为 `http://127.0.0.1:13001/workspace/apps`，API 由同一网关转发。准备有创建、编辑、发布、下线权限的构建账号、审批账号、同租户 use 用户、无权和跨租户用户。分别用 HTTP 与 HTTPS 样本验证 iframe 消息或表单、返回、刷新、近期记录和权限。记录源码提交、镜像和数据。真实两套 Dify 验收用目标工作台域名分别完成至少一次实际交互，覆盖本期计划接入的聊天与工作流形态。以审批实例 ID、应用 ID 和发布 ID 串联诊断，URL 仅在经授权的详情阅读。

## 8. 外部运行边界

G-Work 能控制门户地址和可见范围。Dify 对源地址的直访、已打开会话以及同一 URL 的内容变更，按原实例自身权限和发布规则生效。运行数据源有正式授权后，再单独评估跨渠道调用量和去重规则。

## 修订记录

| 日期 | 内容 |
| --- | --- |
| 2026-12-08 | 依据已确认的 F124 规格建立设计，覆盖应用、发布、工作台和看板。 |
| 2026-12-08 | 按内网工作台与 Dify 均使用 HTTP 的实际部署条件，支持两种 WebApp 协议并增加表单示例。 |
| 2026-12-08 | 按用户确认的普通应用发布规则对齐。远端 Dify 使用同一应用发布权限直接发布已保存地址，兼容此前已提交的审批。 |
