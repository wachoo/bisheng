# G-Work 看板下钻时间范围开发计划

> 实施时按任务执行 `superpowers:executing-plans` 或 `superpowers:subagent-driven-development`，逐项核对验证结果。

**目标**　领导看板和监控看板的下钻页默认查询全范围，可以切换本年和具体月份。以年度数字员工建设台账作为首个验收入口，逐个核对其余入口的汇总、图表和明细。

**设计**　由看板外层维护各层下钻的时间范围，后端把同一范围应用到归期、汇总和分页。年度计划和期末目录使用各自的业务日期规则。原有按年或按月 API 调用继续保持兼容。

**实现环境**　固定工作树 `codes/company-boards-ledger`。开始前记录当前提交、已有交付物采集改动与本机镜像版本，保留这批改动作为联调基线。管理端使用 React、TanStack Query 与项目组件库，后端使用 FastAPI、SQLAlchemy。验收覆盖隔离回归和经授权的本机 `3001` 页面。

**需求依据**　[交付任务与验收记录](tasks.md#交付物与下钻统计范围) · [看板功能规格](spec.md)

## 开发基线与完成条件

改造前，`CompanyBoardPage.tsx` 用同一个 `period=YYYY-MM` 驱动首页和大多数下钻页。`StrategyDetail.tsx` 仍从所选年度的台账中筛建设记录。资产目录、排行和生产明细另有各自的时间逻辑。后端 `/overview` 接受年度或月份，`/trends` 返回单年各月，`/monitoring` 与 `/asset-activity` 使用各自的年度和月份窗口。工时、交付物已经支持 `start_date`、`end_date` 和服务端分页。

改动范围以领导看板与监控看板的下钻路由为边界。普通点击入口默认全范围，首页仍以当前月为默认。总资产入口继续复用同一个目录页面。看板管理中的年度填报按填报年度运行。

## 时间范围与查询口径

| UI 选择 | 取数窗口 | 可复核示例 |
| --- | --- | --- |
| 全范围 | 左端开放，右端到查询时刻。逐项沿用数据源可核实的最早日期 | 年度数字员工建设台账可同时看到 2025 年和 2026 年的合格资产 |
| 本年 | 北京时间当年 1 月 1 日 00:00 至查询时刻 | 2026 年 12 月查看时，2025 年的资产离开台账，2026 年 11 月和 12 月的资产都保留 |
| 按月 | 已选北京时间自然月。历史月取整月，当月到查询时刻。可选历史年月 | 选 2026 年 11 月，只列 11 月归期记录 |
| 自选日期 | 工时、交付物等已有自选能力的下钻页保留单一入口。起止日期按北京时间含首尾，当天到查询时刻 | 选择 11 月 29 日至 12 月 2 日，四个自然日纳入筛选 |

- 统一控件放在下钻页标题右侧，文案为「统计范围」。本年选择以北京当前自然年计算。切到按月时展示年月，用户可以选历史月份。同一页只保留一个范围入口。
- URL 使用与 `detail` 对齐的重复参数 `detailRange`。值为 `all`、`year`、`month:YYYY-MM` 或 `dates:YYYY-MM-DD..YYYY-MM-DD`。打开下一级时压入新的路由与范围，前置缺项补齐。切换范围时替换当前 URL 并重置当前页码，保留部门、资产类型和搜索条件。浏览器前进、后退与刷新恢复各层的范围。
- 范围解析顺序为显式 `detailRange`、旧日期段、旧显式月份、全范围。显式值无效时，页面恢复全范围并纠正 URL。旧 `labor-range`、`deliveries-range` 及带起止日期的交付物链接保留合法日期段。旧图表点位及带 `window=month&month=11` 的资产月份链接从有效 `period` 取年份，例如 `detail=strategy:month:11&period=2025-11` 打开 2025 年 11 月，`labor:11`、`deliveries:11` 同理。原卡片链接 `strategy:annual`、`labor:year`、`deliveries:year` 默认全范围。工时跳转同期交付物时，传递当前范围到既有明细页。
- 同一 UTC 事件只归一个自然月。查询边界一次性将北京时间换算为事实表的时区。聚合计数、类型分组、趋势、排行和明细使用同一窗口。评价快照和交付物版本成员关系统一按所选范围终点评估，子桶按事实发生日期分配。历史交付物能证实存在而产出时间未知时，纳入全范围合计与类型明细，趋势单列为「产出时间未知」。
- 日期筛选发生在后端。高基数记录先过滤和去重，再排序、计数及分页。年内图按月，按月图按日。全范围或跨月自选有 24 个以内自然月时按月分桶，跨度更长时按年分桶。全范围趋势从第一条可归期事实起绘制。

## 按下钻入口核对

| 下钻入口 | 主数据源和归期规则 | 完成条件 |
| --- | --- | --- |
| 年度数字员工建设台账、月度新增资产、部门沉淀排行、专题已上线资产 | 资产首发解析结果。真实首次上线优先。符合存量纳入条件且无首发时按创建时间。日期解析完成后应用范围 | 同一资产在相同范围下，对应台账、月增和部门沉淀使用相同首发日期。类型、部门或专题过滤与分页同时生效 |
| 总资产目录、部门或专题的资产存量、资产当前资料 | 按现行可见性纳入资产，以范围右端和可核实的首发或兜底日期筛选。新增资产明细按发生区间计算。历史目录限于仍满足可见性的资产 | 三处总资产入口共用同一页面及结果。切换到早于资产首发的月份时，该资产从当期目录中排除 |
| 业务知识接入、场景计划、专题台账和代表案例 | 知识接入和场景投产按各自业务日期。年度计划按计划所属年。本年的计划额与该年已完成数据对应，按月看完成量时仍用该计划年度的计划额。全范围计划明细按年展示 | 同一分类的跨年计划可分辨，跨年数字不套当前年度目标。专题和代表案例通过范围终点查适用记录。知识空间另按其归口任务实施 |
| 场景服务次数与服务人数、资产使用、数字员工排行、部门使用、Token、好评率 | 运行和调用事实按发生时间。服务用户跨期按用户去重，好评率用所选范围的原始分子分母重算。按部门维度沿用公司下一级部门归并原则。带好评率门槛的排行延续原门槛，下钻入榜使用所选范围，首页近 90 天口径保留 | 同一用户跨月服务三次时，全范围为三次、一个服务用户。同一回复的既有评价去重和默认好评原则适用 |
| 数字员工总工时、交付物产出和二者的同期链接 | 复用现有 `/work-hours`、`/deliverables` 日期及分页能力，趋势读同一范围 | 更改范围后，工时、折算人天、折算创效、交付物类型和分页同步；同期链接打开既有交付物页面且保留范围 |
| 业务专题运行、运营监控、执行记录、资产历史、反馈处置队列 | 运行按执行发生时间，反馈按首次差评日期入列。处置状态按所选截止时刻判定。聚合账户和可查看明细账户沿用各自权限 | 监控汇总、趋势、异常排行和记录列表使用同一窗口。单次执行或单条反馈按其固定 ID 展示，范围通过返回链保留；更换范围时回到对应列表并重查 |

## 实施任务

勾选项有代码和隔离回归依据。共享开发库中的读数与仍需真实账号验证的操作见[本机交付记录](tasks.md)。

### 1. 下钻范围契约和统一控件

涉及 `src/frontend/platform/src/pages/CompanyBoards/CompanyBoardPage.tsx`、`boardPeriod.ts`、`prototype/types.ts`、`prototype/ProductionDateFilter.tsx`、三语 `companyBoards.json`。在相同模块新增 `drilldownRange.ts` 与 `DrilldownRangePicker.tsx`，供不同维度的下钻复用。

- [x] 在 `drilldownRange.test.ts` 锁定 URL 往返和默认值。覆盖普通入口为 `all`、图表 2026 年 11 月点位为 `month:2026-11`、无效显式值、父子范围独立恢复和已有日期段传递。
- [x] 定义 `DrilldownRange` 为 `all`、`year`、`month`、`dates` 的带区分字段类型，分别携带年月或起止日期。实现 `parseDrilldownRange(value, today)` 和 `serializeDrilldownRange(range)`。由 `CompanyBoardPage` 把选择传给 `PrototypeDetailProps`，现有 `ProductionDateFilter` 负责自选日期。
- [x] 在 `src/frontend/platform` 跑 `pnpm exec vitest run src/pages/CompanyBoards`，核对返回首页时仍显示当前月，旧月度图表入口仍能恢复月份，日期范围控件与筛选项在中文、英文和日文下均可操作。

### 2. 首发取数与年度数字员工建设台账

涉及后端 `company_board/api/router.py`、`domain/repositories/ledger.py`、`domain/repositories/catalog.py`、`domain/repositories/publication.py` 和 `domain/services/boards.py`，前端 `prototype/StrategyDetail.tsx` 与 `controllers/API/companyBoards.ts`。新增 `company_board/domain/schemas/drilldown_range.py` 和 `company_board/domain/services/drilldown_range.py`。

- [x] 在 `test/company_board/test_drilldown_range.py` 覆盖跨年、北京时间 00:00、当月截止和区间参数错误。时钟固定为 `2026-12-08 12:00` 北京时间。全范围的起始日期为空，本年为 `2026-01-01`。以同一输入运行其他下钻服务的窗口测试。
- [x] 定义后端 `resolve_drilldown_window(value: str, now: datetime) -> DrilldownWindow`，`now` 接收带时区的时间，返回可空 `start`、独占 `end`、`cutoff` 和适用分桶。显式 `detail_range` 优先，调用方可省略旧 `year`、`month`、`window`，非法显式范围返回 HTTP 422。省略 `detail_range` 的现有调用继续使用原参数规则及返回结构。已有工作记录接口保留其起止日期参数。
- [x] 在 `test_publication.py` 覆盖统一取数。A 于 2025 年首发，B 于 2026 年 11 月上线，C 于 11 月创建、12 月真实上线，D 是缺首发事件的已上线存量资产，创建于 12 月，E 是草稿，F 于 11 月创建，12 月只记录了真实首发标记。确认全范围 A/B/C/D/F，本年 B/C/D/F，11 月 B，12 月 C/D/F。校验 D 的部门归属，C 和 F 的 11 月查询均按真实首发时间排除。
- [x] 从首发台账、应用审计和 `publication-watch.business_date`、`publication-legacy` 标记抽出 `resolve_asset_first_publish(tenant_id, asset_keys)`。先查有效证据并保留可用的首发归属，再应用窗口。符合纳入条件且缺实际首发日期的资产取创建时间，部门优先使用已有资产归属并归并至公司下一级，超出该范围或无证据时沿用「未归属」规则。首页 `strategic_totals` 和 `StrategyModel.annualReleases` 与月新增、部门沉淀、专题上线、监控范围及资产目录共用解析结果。
- [x] 新增 `GET /api/v1/company-boards/employee-construction`，按租户与领导看板权限校验。支持 `detail_range`、`department`、`search`、`page`、`page_size`。保留名称、部门及专题名检索。在 MySQL 和 SQLite 中，常规列表在数据库过滤后按日期和资产标识排序、计数及分页。跨名称、部门、专题的组合搜索和历史专题归属在有序结果上每 200 行匹配一次，返回符合条件的总数与当前页。其他支持的数据库保留兼容查询。台账普通入口和按月入口共用查询，返回 `data` 与 `total`。
- [x] 在 `src/backend` 跑 `uv run pytest test/company_board/test_drilldown_range.py test/company_board/test_publication.py -q`，并从战略进展打开台账，确认切换时接口范围、总数与上述样本预期一致，范围变化时返回第一页。

### 3. 资产、专题、场景和运行类下钻

涉及 `prototype/Activity.tsx`、`ActivityData.ts`、`ActivityDirectory.tsx`、`ActivityRanking.tsx`、`StrategyDetail.tsx`、`Impact.tsx`、`SubjectDetail.tsx` 和 `controllers/API/activityTrends.ts`、`companyRegisters.ts`。后端涉及 `api/router.py`、`api/trends.py`、`api/subjects.py`、`api/supplement.py`、`domain/services/activity_trends.py`、`domain/services/scene_usage.py` 及相应仓储。

- [x] 在 `test_activity_trends.py` 和 `test_scene_usage.py` 加入跨年度的运行事实、跨月重复使用者、跨年度台账版本和同回复评价。验证全范围、年、月分别得出不同结果，跨期人数按用户去重，评价比例来自原始计数。目录同时验证选月早于发布时的可见性。
- [x] 将下钻查询接入任务 2 的 `DrilldownWindow`。为 `/overview` 和 `/registers` 增加显式范围查询，供战略、专题和场景下钻取数。资产运行、场景服务和专题明细查询从同一窗口取数。跨年台账读取适用年份和范围终点的有效版本，按年呈现目标。
- [x] `/trends` 的显式范围请求返回 `total`、`buckets` 和适用的 `undated_deliverables`。各桶含 `key`、`start_date` 和 `rows`。首页未传显式范围时保留现有 `months`、`year`、`last90` 响应字段。使用完整日期区分不同月份的同一日号。
- [x] 目录、排行及资产或部门明细改用标题上的统一控件，替换其已有的月份、年度、近 90 天二次筛选。父层保持挂载，数据查询通过 `enabled` 只在活动层执行。返回后复原父层范围、第 2 页等分页位置、本地筛选及未提交的处置草稿。
- [x] 核对资产总数三个入口、四类资产排行、部门使用、业务知识接入、场景建设和场景服务各一次。相同范围及对象的表格、图表、资产数量或排行值一致。测试运行 `uv run pytest test/company_board/test_activity_trends.py test/company_board/test_scene_usage.py -q`。

### 4. 生产明细与监控、反馈下钻

涉及 `prototype/ProductionDetail.tsx`、`ProductionDateFilter.tsx`、`Monitor.tsx`、`MonitorDetail.tsx`、`MonitorFeedback.tsx`、`MonitorTrend.tsx`、`SubjectDetail.tsx` 和 `controllers/API/companyProduction.ts`，以及后端 `api/work_records.py`、`api/monitoring.py`、`domain/services/work_records.py` 和 `domain/services/monitoring.py`。

- [x] 在 `test_work_records.py`、`test_activity_trends.py` 与 `test_monitoring.py` 核验月界、分页和权限。造一件 11 月产出、12 月归入项目版本的文件。单看 11 月计一份文件，覆盖至 12 月时计一个项目版本。趋势有日期的桶计数加未知日期数量等于同范围总数，并与类型汇总和分页对账。验证 25 条明细分两页、切范围回第一页。
- [x] 构造 1 月收到首次差评、2 月处置的记录。1 月单月显示待处置，处置后的全范围显示已处置，2 月单月按首次差评日期排除该记录。
- [x] 工时汇总和明细、交付物汇总和明细继续使用已有服务端日期条件和分页。统一控件把 `DrilldownRange` 转换为 `start_date`、`end_date`。现有交付物趋势使用任务 3 的同范围查询。监控、执行列表和反馈队列用 `detail_range` 传参。
- [x] 从工时跳至同期交付物，确认复用 `deliveries` 下钻。分别以仅能查看汇总的用户和有处置权的用户检查反馈、执行明细和企业范围。测试运行 `uv run pytest test/company_board/test_monitoring.py test/company_board/test_work_records.py -q`。

### 5. 本地部署和逐项验收

- [ ] 在隔离验证环境用可控时钟或隔离历史样本覆盖 2025、2026 两个自然年、至少三个自然月。通过正式发布、对话、工具调用、文件产出和反馈入口生成当天证据。按各入口完成条件逐项对照已知业务操作、实际 API 与实际页面结果。
- [x] 扩展 `acceptance/drilldown.cjs`，使用接口替身核验默认全范围、本年、历史按月、自选日期、刷新和层级返回涉及的交互与传参。
- [ ] 用登录后的共享 3001 页面核验年度数字员工建设台账的总数、部门和页码，保存切换前后的真实截图。
- [x] 在固定工作树构建前后端镜像并更新本机 `bisheng-dev`，核对 `7860/health`、`3001` 网页入口、容器版本和共享库的台账读数。
- [ ] 用授权账号在 3001 逐个核对登录后的实际入口，记录页面结果。

## 配套的 F122 开发任务

### 知识空间纳入看板和后台管理

涉及 `src/frontend/platform/src/pages/KnowledgePage/index.tsx`、看板管理、`src/backend/bisheng/knowledge/domain/services/department_knowledge_space_service.py`、`company_board/api/asset_context.py`、`domain/repositories/catalog.py`、`domain/services/knowledge_progress.py`。复用现有知识实体和管理服务，把批量归口规则保存到看板自有模块。

- [x] 打通知识库和知识空间的资产目录与知识接入统计。统一按来源类型与实体 ID 去重，按创建时间归期。文档库、QA 库和空知识空间各计一项，首次上传、索引完成和后续改类维持总量。领导看板接入数、分类汇总和明细对账。
- [x] 在「知识」新增「部门知识空间」页签，提供清单、运行状态和现有批建、隐藏、恢复操作。在「看板管理」提供按部门和按空间批量归口。解析优先级为单空间配置、葛洲坝供应链公司下一级部门配置、现行默认值，业务分类缺省为「其他」。批量更新前核验专题、分类、资产和部门均在当前租户。
- [x] 为后台新增空间状态接口。私有和受限空间计入当前租户总量，后台状态权限与文件、预览、下载、检索和会话知识源的内容授权分别校验。隔离回归覆盖跨租户以及授权与未授权用户。
- [x] 在隔离环境验证多部门归口及空间覆盖，并回归知识接入、部门空间和内容权限。
- [ ] 在具备部门空间样本的本机共享环境用真实管理员从后台修改归口，并回查领导看板。

### 全会话交付物补齐与验证

涉及 `company_board/domain/services/deliveries.py`、`delivery_backfill.py`、`domain/repositories/work_records.py` 和三类会话产物写入入口。现有 `3001` 已部署自动采集与历史补采基础。

- [x] 在隔离环境使用三个测试身份运行应用、工作流及个人工作台的产物处理器，实际保存并回读 CSV、Word、Excel。核验未调用登记工具时，汇总增加 3 件，明细包含来源、格式、原始产出时间。另以回归样本核对附件、引用及临时文件。
- [ ] 在共享 3001 用真实登录、模型、工作流和运行服务重复三入口生成测试。
- [x] 核对各入口的持久化产物记录，单列独立托管应用与历史解释器产物的覆盖情况。存在可信的文件标识、生产来源和时间证据时接入同一采集及去重链路。只留链接的历史会话记录以可补采范围和原因记录在验收中。
- [x] 用上一自然年的已知样本先跑补采预览，再在隔离库补采两次。核对原年月、重复登记一件、项目版本多文件合计一件及租户隔离。
- [ ] 登录共享环境，用两个账号验证领导看板权限覆盖当前租户的汇总与逐件统计。文件名、正文和下载地址仅从原会话访问，另核对原会话有权与无权两个场景。

## 交付顺序（计划基线）

先完成任务 1 和 2，验收年度数字员工建设台账及所有首发取数入口。随后实施任务 3 和 4，并合并核对交付物自动采集和跨期对账。任务 5 从本机真实入口逐项验收，按入口记录 API 范围、预期值、实测值和截图。知识空间的统计、后台和权限作为独立功能点交付。以上分别更新 `tasks.md`，业务代码提交使用项目约定的作者与提交者署名。
