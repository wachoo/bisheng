# F032 商业配置入口与高级仪表盘开关设计

[需求 v1.1](spec.md) · [v3.1.0 版本契约](../release-contract.md) · [任务清单](tasks.md) · 2026-12-24 · v1.1 已确认，已实现

## 1. 目标与非目标

在未部署商业网关的实例上独立提供工作台审查。超级管理员可打开默认关闭的配置入口，租户管理员按原权限管理策略。收起入口后已生效的策略仍执行。

本期不安装网关，不授予许可，不改变登录方式、仪表盘权限、知识空间或频道审查。不开辟第二套租户策略，不新增独立的后台开关。

## 2. 关键约束与宪章检查

遵循[架构宪章](../../../docs/constitution.md)和版本契约 INV-7、INV-BMT-1、INV-HOME-1。本版本按 F032 AC-19 至 AC-24 修订 F063 AC-01、AC-02 的适用范围。保留 F120 AC-24 和 F070 AC-05。

| 条款 | 本次落实 |
|---|---|
| C1、C2 | 能力判断归 common 服务，审查领域单向调用。沿用配置仓储、主库事务、LargeText 和行锁。无新表、迁移版本或数据库专有 JSON 查询。 |
| C3、C4 | 实例偏好由平台作用域的真实全局超管维护。策略管理沿用已验证的管理租户及租户管理员权限，执行按原业务所属租户。仪表盘继续经 F048 授权。 |
| C5、C6 | 复用现有错误码。部署只增加布尔量，审计不写入词表、登录凭据、许可或系统配置正文。 |
| C7、C8 | 平台请求留在 controllers/API。偏好持久化在共享主库，所有 API 和 Worker 副本须接收一致的部署变量。 |

部署能力变更需要重建对应容器。超管保存入口偏好以主库提交为界，新请求立即采用新值，当前页面立即更新，其他联网前台相关页在 5 秒内同步。

## 3. 方案对比与选定

### 决策 1　单独声明本地工作台审查能力

- **备选**　直接打开 BISHENG_PRO，或仅在页面解除禁用。
- **选定**　增加默认关闭的 BISHENG_WORKBENCH_CONTENT_SAFETY。原网关部署也继续支持工作台审查。入口受部署能力和实例偏好共同限制，审查执行只取决于部署能力与租户策略。
- **原因**　WeComLoginService.availability 在商业网关模式会关闭独立企微入口。仅改页面又无法通过 SensitiveWordPolicyService 的执行判断。工作台已有本地策略及扫描器，无需接入另一套服务。
- **重新考虑条件**　登录、许可和工作台能力均具备独立的权威发现机制时，可替代部署变量。

### 决策 2　保留旧页面依赖的网关条件

- **备选**　把公开 commercial_controls 扩展为任一能力可用。
- **选定**　保留该字段的网关配置语义，新增 workbench_controls 给工作台。管理详情用 enabled.controls 表示总入口状态，用 gateway_supported 标识范围。
- **原因**　现有工作流、助手、企业客户端、部门页面都直接用 commercial_controls 判定能否访问网关。放宽它会使旧页面向不存在的网关发送请求。本地开启时只有工作台字段变为真。
- **重新考虑条件**　网关按业务分别授权且提供独立的配置能力列表时再细分。

### 决策 3　保留偏好记录格式，升级前核对旧值

- **备选**　把全部旧 true 当作主动开启、统一清零，或每次轮询都查询审计。
- **选定**　沿用 Config 的 commercial_features 记录，只改缺省值。升级前按 §7.2 一次性核对有歧义的旧记录。正常读请求不查审计。
- **原因**　v1.0 在只改仪表盘时也写入默认 controls=true。成功审计的 changed 才能区分提交项。统一清零会丢掉超管主动保存的选择。原格式可供旧镜像读取。
- **重新考虑条件**　偏好增加来源、继承或多项独立版本时重新设计记录格式。

### 决策 4　复用独立保存和三秒同步

- **备选**　随系统 YAML 整体保存并刷新页面，或增加推送服务。
- **选定**　沿用独立记录的整数版本、行锁、同事务成功审计。相关页每 3 秒只取生效状态，保留 2 秒请求和渲染预算。
- **原因**　YAML 整体替换会覆盖草稿，原配置缓存最长 100 秒。现有接口可以一次返回三个布尔值，N 个前台相关页约每秒读取 N/3 次。
- **重新考虑条件**　峰值主库读压或实测同步时延超出预算时评估共享缓存或已有推送通道，仍需保证提交后的读一致性。

## 4. 系统现状与实施范围

基线为特性分支 01abd0e3ca 和 UAT 6dea78eba9。升级前入口和工作台执行均依赖 BISHENG_PRO，缺少偏好时两个选项均默认为开。UAT 上该变量及仪表盘变量均为 false，独立企微可用。以下为 v1.1 实现。

### 4.1 数据流与判断

1. docker/docker-compose.yml 给 backend、backend_worker 传入新变量，在 docker/.env.example 标注默认 false。和既有变量一样，只有小写 true 生效。BISHENG_PRO 仍只代表已有网关部署身份，BISHENG_DASHBOARD_PRO 仍单独控制高级仪表盘上限。
2. 服务计算工作台部署支持 W = 网关已部署或单独启用本地能力。入口偏好 P 首次为 false。下表的「网关配置」仅表示可显示，访问仍受原网关权限与许可约束。

| 网关 | 本地能力 | 入口偏好 P | supported.controls | enabled.controls / workbench_controls | commercial_controls |
|---|---|---|---|---|---|
| 否 | 否 | 任意 | 否 | 否 | 否 |
| 否 | 是 | 关 | 是 | 否 | 否 |
| 否 | 是 | 开 | 是 | 是 | 否 |
| 是 | 任意 | 关 | 是 | 否 | 否 |
| 是 | 任意 | 开 | 是 | 是 | 是 |

3. 超管在「系统管理 → 系统配置」即时保存。两项 Switch 保存期间均锁定。支持本地能力时显示可切换的入口，说明仅含工作台，列明工作流、助手、企业客户端审查和部门流控仍需网关。关闭前后常驻显示策略继续执行的提示，网关实例补充流控提示。三语同步，保留开关的可访问名称和说明。系统 YAML 草稿独立。
4. 服务校验全局超管、字段、支持范围和版本。先锁 initdb_config 再锁偏好行，合并提交项，版本加一，与成功审计同事务提交。首次写入竞争由唯一键兜底。无能力时拒绝修改该项，保留历史偏好。冲突和失败不自动重放，前端重新查详情。数据库或记录异常时公开状态全部收起，管理页报错，不能重置偏好或停用既有策略。
5. 保存响应立即更新本页三个值。locationContext 保留原请求序号保护，丢弃保存前的迟到响应。相关前台页轮询，切回前台或恢复联网立即重查。DailyChatConfig 按工作台状态和 canManageWorkbenchConfig 同时控制面板挂载与随表单保存。收起后跳过策略保存，保留同页其他编辑。网关页面沿用原判断，旧链接继续收起相关配置。
6. 工作台策略管理沿用租户接口。在原租户管理员检查后，仅对 workbench_chat 的管理读写复核工作台入口状态，关闭时拒绝旧页新请求。异步入口使用线程池调用现有同步状态服务，避免阻塞事件循环。工作台策略请求单独处理关闭时的拒绝，避免全页跳转或提交空策略。知识空间、频道和运行时策略读取不走此检查。
7. 执行时 SensitiveWordPolicyService.is_workbench_content_safety_active 只判断 W 和 is_effective(tenant_id, WORKBENCH_CHAT)，不查询入口偏好。run_send 及任务入口复用 evaluate_workbench_user_text，direct_run 保留最终回答扫描。继续按原逻辑处理任务提交、已有会话、自动回复、空词表及租户隔离。停用配置入口不会停止运行中的审查。
8. 仪表盘生效值仍为部署支持且偏好允许。DashboardService 限制高级列表、详情、分享、写入、默认项、组件和数据集。关闭时 DashboardGate 卸载旧视图、清理查询，基础列表回到 PRESET_OSS，保留原内容、默认项和权限，重开后重新鉴权。

### 4.2 字段与示例

| 结构 | 约定 | 消费方 |
|---|---|---|
| Config.value | JSON 含 revision 非负整数、controls 和 dashboard 严格布尔值。仅缺行时取 0、false、true。未知或缺损字段报错 | 偏好服务 |
| supported、enabled | 各含 controls 与 dashboard 两个布尔值，分别表示部署支持和当前生效。gateway_supported 为只读布尔值 | 系统配置页 |
| pro、commercial_controls、workbench_controls、dashboard_pro | 网关部署身份、网关配置可见、工作台配置可见、高级仪表盘可用，均为布尔值 | 平台启动，后三项用于实时同步 |

仅本地审查、无高级仪表盘，首次主动打开入口的管理响应 data 示例如下。

```json
{
  "revision": 1,
  "supported": {"controls": true, "dashboard": false},
  "enabled": {"controls": true, "dashboard": false},
  "gateway_supported": false
}
```

### 4.3 模块职责

| 模块 | 承担 | 排除 |
|---|---|---|
| common/services/commercial_features.py、ConfigRepositoryImpl | 统一能力、偏好、锁、审计与事务 | 不读取租户词表，不改变登录 |
| api/v1/endpoints.py、api/router.py | 沿用公开和平台路由、响应封装 | 不在路由拼装查询 |
| sensitive_word/api/endpoints/policies.py、sensitive_word_policy_service.py | 分开检查管理请求与实际执行 | 不修改词表算法、租户归属和其他业务策略 |
| CommercialSettings、controllers/API、locationContext、DailyChatConfig | 展示范围、即时保存、状态同步、控制工作台策略面板 | 不用入口状态推断授权或登录 |
| CreateApp、助手 Setting、DshPage、Departments | 继续只看网关配置状态和原权限 | 不接收工作台状态作为替代 |
| LoginBridge、LicenseBanner、useAppLog、DashboardGate | 沿用原部署身份、许可、审查日志与仪表盘判断 | 不新增对本地工作台的依赖 |

## 5. 已知坑

| 事实 | 忽略后的结果 | 处理位置 |
|---|---|---|
| 旧版只保存仪表盘也可能存入 controls=true | 单独启用本地能力时意外开放工作台配置 | §7.2 核对旧审计，commercial_features._parse 修改缺省值 |
| get_admin_user 允许的身份范围大于全局超级管理员 | 非超管可影响全实例 | endpoints.get_commercial_features 与 commercial_features.save 检查 is_global_super |
| CommercialSettings 保存后直接写入公开状态 | 把 enabled.controls 原样复制给 commercial_controls 会短暂打开网关配置 | CommercialSettings.handleChange 按 §6.1 映射，locationContext 同步三个值 |
| 旧工作台面板挂载即读，保存首页时会一并提交策略 | 隐藏样式仍会读写，可能覆盖原策略 | DailyChatConfig 同步卸载并跳过保存，策略管理接口拒绝旧页请求 |
| 原请求封装可能将 GET 的 403 跳转到错误页 | 在入口收起时可能丢失其他草稿 | controllers/API/sensitiveWordPolicy.ts 仅对工作台管理请求使用 silent，WorkbenchSensitivePolicy 就地处理错误 |
| 审查运行条件和配置页入口不同 | 用偏好替换运行判断会导致关入口即停审 | SensitiveWordPolicyService.is_workbench_content_safety_active 只用部署能力与租户策略 |
| 原只读冒烟要求 commercial_controls 为真时 pro 必为真 | 直接放宽旧字段会破坏网关契约 | test_e2e_commercial_features.py 保留该断言并验证 workbench_controls |
| 两条分支有独立部署配置，服务器 TLS 有本地改动 | 整分支覆盖会混入无关变更或丢失代理配置 | §7.3 独立工作树移植特性提交，先备份并比对 TLS |

## 6. 对外契约与依赖

### 6.1 对外提供

以下路径以 /api/v1 为前缀。成功沿用 resp_200，管理响应和轻量状态均为 no-store。

| 入口 | 契约与消费方 |
|---|---|
| GET /settings/commercial-features | 仅平台超管，返回 §4.2 的管理详情。部署能力不由客户端提交 |
| PUT /settings/commercial-features | 超管提交如 `{"revision":0,"controls":true}`，至少一个可用偏好，禁止未知键。返回完整管理详情。未登录沿用 401，无权 403，非法值或不支持 10031，版本冲突 10032 |
| GET /env | 保留 pro 和原启动信息，合并轻量状态。新前端连接旧后端时 workbench_controls 缺失才回退到 commercial_controls，再按旧版 pro 兼容，显式 false 不回退 |
| GET /env/commercial-features | 公开只读。仅本地且已打开入口时返回 data 为 `{"commercial_controls":false,"workbench_controls":true,"dashboard_pro":false}`（假设无高级仪表盘） |
| GET、PUT /sensitive-word-policies/workbench_chat | 保留原租户权限、请求体和响应体。新增管理条件，入口关闭或不可用时不读写策略，返回已有权限拒绝。运行时不调用此管理接口 |
| commercial_features.supported()、read()、save(user, data)、runtime() | 分别返回两项支持值、管理详情、保存后的详情及三个公开值。新增 workbench_supported() 只判定部署能力，复用于审查服务 |

管理保存成功后，workbench_controls 取 enabled.controls，commercial_controls 取 gateway_supported 与 enabled.controls 的交集，dashboard_pro 取 enabled.dashboard。旧服务缺少 gateway_supported 时沿用原 pro，尚未获取网关身份时不展示网关配置。管理详情订阅工作台和仪表盘状态，确保仅本地切换也能触发其他管理页同步。轮询旧服务缺少 workbench_controls 时按 commercial_controls 同步。保存中不接受旧详情覆盖。

### 6.2 依赖与风险

| 依赖 | 约束及风险 |
|---|---|
| Config.key 唯一性、initdb_config 和主库锁 | 首次保存须处理并发，不能依赖秒级时间戳。配置损坏时禁止推断为默认值 |
| AuditLog 的 update_system_settings | 成功记录与偏好同事务，含操作者、时间、提交项、前后生效值及结果。拒绝、冲突或校验失败在原事务外记录，数据库不可用时记脱敏错误。旧审计不完整时按 §7.2 处理 |
| F063 租户词表与策略 | 独立部署后，已启用且有效的历史策略可参与审查。部署前核对，不复制策略、不改策略开关 |
| F120、F070、Java Gateway | 网关身份不能由入口偏好推导。网关可用性与许可仍由原服务负责，部署标志不代表许可有效 |
| F048、仪表盘服务与数据集 | 保持业务授权和数据范围，不能用本地能力解锁高级读写 |
| Docker Compose、Workbench CLI、现有三语资源与请求封装 | 保持所有进程环境一致。前后端混用可能让旧页面错误映射保存结果，须协调发布。无新运行依赖 |

## 7. 验证、发布与观测

### 7.1 测试与手动验收

- 后端单测覆盖 §4.1 矩阵、首次只保存仪表盘、能力撤下与恢复、非法输入、冲突和审计回滚。集成测试区分全局超管、租户管理员、普通用户及未登录者，验证关闭入口后旧请求被拒、策略仍执行。沿用日常输入、最终回答、任务提交及跨租户用例，回归企业微信可用性和高级仪表盘。双库实测由集中回归承担。
- 平台 Vitest 验证本地说明、保存响应、轮询与迟到请求、旧服务兼容、关闭后保留其他编辑。对工作流、助手、企业客户端和部门相关请求做零调用断言。执行三语、类型、架构守卫、E2E 和特性审查。
- 在隔离环境以全局超管打开 http://localhost:3001/sys ，用另一前台窗口以租户管理员进入「构建 → 工作台 → 首页」。仅启用本地能力时，核实首次关闭且可操作。超管打开入口后记录第二窗口出现面板的时间，核对不超过 5 秒。保存测试词及回复，使用本租户普通用户发送命中文本、提交任务，并以另一租户重复。收起入口再测，原租户仍应拦截，其他租户沿用各自策略。重开后核对原配置并恢复测试数据。
- 同步核对 /dsh?tab=content-safety、工作流创建、助手编辑、部门设置均不发出 /api/sensitive/ 或 /api/department-limit/ 请求。检查 /dashboard、/log、系统配置草稿及登录页。单独在具备网关的环境回归网关入口及原登录分工。
- 观察 /env、轻量状态、管理详情、审计事件和脱敏错误日志。公开状态不包含租户策略或操作记录。共享 UAT 不切换超管偏好，不写入测试词表。

| 需求 | 设计依据 | 验收重点 |
|---|---|---|
| AC-01、AC-02、AC-03、AC-04、AC-05 | §4.1、§6.1、§7.2 | 部署矩阵、真实身份、首次偏好、能力恢复与重启 |
| AC-06、AC-07、AC-08、AC-09、AC-10 | §4.1、§5、§6.2 | 关闭提示、旧页、策略、日志、登录与许可 |
| AC-11、AC-12、AC-13 | §4.1 第 8 步 | 基础回退、高级读写和权限恢复 |
| AC-14、AC-15、AC-16、AC-17、AC-18 | §3 决策 4、§4.1、§6 | 同步、断线恢复、冲突、回滚及审计 |
| AC-19、AC-20、AC-21、AC-22 | §3 决策 1–2、§4.1、§7.1 | 本地审查、网关零请求、跨租户隔离与企微 |
| AC-23、AC-24 | §4.1、§7.2 | 旧偏好甄别、无能力时保持关闭 |

### 7.2 升级前核对旧偏好（DBA 操作规程）

仅在 v1.0 首次升级到 v1.1 时执行，停止配置写入并备份 commercial_features 单条记录。普通请求不执行转换，禁止把数据修订写入 Alembic。

1. 无记录时跳过，v1.1 首读返回版本 0，入口关闭。已有 controls=false 时原样保留。记录无法解析时暂停升级并排查，不覆盖原文。
2. 旧 controls=true 时，核对平台范围内 system 模块、update_system_settings 事件、对象 commercial_features 的成功记录。仅解析 note 中该对象前缀后的 JSON，检查 result、changed 和 after.controls。失败记录、仅出现在 before 或 after 的 controls 均不算超管主动修改。
3. 记录完整且能确认最近一次显式修改为开启则保留。若从首条到当前 revision 的成功记录完整且全部只改 dashboard，属于旧默认值。由 DBA 在发布窗口锁定并复核原版本，仅把 controls 归为 false，revision 加一，保留 dashboard。事务内留存变更前后值、执行人、时间及升级原因，核对成功后提交。无需调整租户策略。
4. 若审计缺失、顺序不可判定或内容矛盾，禁止猜测偏好或直接覆盖，升级前由实例超管核对原选择。保留核对记录，重新读取后按 §4.1 验证。UAT 预查偏好数和生效候选策略数均为零，发布当次须重查。

### 7.3 UAT 发布和回滚

1. 在 feat/3.1.0-032-commercial-feature-switches 提交。使用以最新 wa/uat/ecs-ali 为基线的独立工作树，仅移植本次提交，核对差异、测试并推送。按[部署技能](../../../.claude/skills/aliyun-uat-deploy/SKILL.md)使用 Workbench CLI，目标以用户指定的 8.148.80.67 为准。
2. 复查分支、磁盘、容器、企微可用性和 §7.2。备份两份 TLS 配置、部署变量与当前两个镜像，保留回滚版本。只在目标实例启用 BISHENG_WORKBENCH_CONTENT_SAFETY=true，保持 BISHENG_PRO=false、BISHENG_DASHBOARD_PRO=false，不改登录及网关。若出现已有启用策略，先核对影响再切换部署能力。
3. 磁盘有限时在本地按 UAT 锁文件构建前端，校验上传摘要，复用原 Nginx 打包阶段。核对剩余空间能同时容纳候选及备份。暂停管理写入，协调更新 API、Worker 及前端，重载前端与 TLS 代理。提示旧管理页重新载入新版再操作。之后切换入口无需刷新。
4. 固定 ai.gzbwa.site 到目标 IP，验证 /、/workspace/、/sys、/api/v1/env、/api/v1/env/commercial-features、/api/v1/user/wecom/availability。检查镜像 ID、健康状态、Worker 运行、匿名管理拒绝。只读核对管理状态应为入口支持且关闭，公开三个状态均为 false，pro=false，企微 enabled=true。实际扫码登录与可用性接口分开记录。
5. 发布异常时恢复原环境变量及镜像，重建相同服务，重载代理，再验健康、环境和企微。若升级核对修订过数据，核实没有后续管理员写入后才可按备份恢复。回滚到 v1.0 会失去独立工作台审查能力，已配置的策略数据仍保留。已启用本地策略时须先评估停审影响。

## 8. 暂不实施

工作台已具备本地审查能力，本期不重写网关的工作流、助手、企业客户端审查或部门流控。入口不承担停止策略执行的职责。没有为低频配置变更增加新的推送通道或文件缓存。

## 修订历史

| 日期 | 改动 | 触发原因 |
|---|---|---|
| 2026-12-24 | v1.0 初版及实现核对，锁定首写并在仪表盘切换时卸载旧视图 | F032 首次交付 |
| 2026-12-24 | v1.1 分开工作台和网关配置，增加首次默认关闭、旧偏好核对和独立企微回归 | 无网关 UAT 无法操作入口，项目方确认 AC-01 至 AC-24 |
| 2026-12-24 | v1.1 实现核对，工作台策略路由通过 _policy_admin 复核入口，同步服务在线程池执行 | 保留租户管理员校验，拒绝旧页读写 |
