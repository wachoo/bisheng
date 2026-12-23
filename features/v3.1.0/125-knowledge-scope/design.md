# Design: 按目录和文件限定知识空间问答范围

**关联** [spec.md](./spec.md) · [版本契约](../release-contract.md)

**版本** v3.1.0

**最后更新**: 2026-12-23

## 1. 目标与非目标

目标是让工作台和智能助手在已有知识空间权限模型上增加可持久化、可传递的文件夹/文件检索范围，确保检索、引用和连续追问都不能越过用户或构建者选择的边界。

非目标包括 `@` 文件引用、工作流节点和开放接口的全新选择交互，以及对 QA 知识库增加目录层级。

## 2. 关键约束

- 复用 `KnowledgeFile.file_level_path` 的目录层级和现有 `get_children_by_prefix` 递归查询。
- 复用 `knowledge_file_visibility_service`、`space_flow_retrieval` 和现有 PermissionService/OpenFGA 授权校验。
- 范围过滤必须在服务端最终检索前执行，前端选择不能作为安全边界。
- 旧配置只带空间 ID 时继续表示整个空间，保持历史会话和已发布助手兼容。
- 依据 [架构宪章](../../../docs/constitution.md) C1–C8。查询由 Repository 承担，助手配置使用可空 JsonType 和双库迁移。沿用工作台主属租户和助手授权身份，业务服务验证资源归属后走 permission.application。复用现有业务错误，提示提供中英日三语。请求走各应用 API 封装，跨进程状态随持久化消息传递。日志只记计数和原因。

## 3. 方案对比与选定

### 决策 1：范围表达

- **备选**：
  - A. 继续只传空间 ID，在每次请求中临时拼接前端文件 ID。
  - B. 在现有知识选择中增加空间/目录/文件条目，保存一个可向后兼容的范围数组。
- **选定**：B。
- **原因**：A 无法跨页面、历史会话和助手发布稳定传递，也不能让服务端验证选择项归属。B 可以保留空间 ID 旧格式，并让服务端重新解析目录递归和权限。
- **何时重新考虑**：范围数组在实际会话大小或序列化限制下无法承载多选项时，再引入服务端范围快照。

### 决策 2：目录范围的运行时解析

- **备选**：
  - A. 保存选择时固化全部文件 ID。
  - B. 保存目录/文件节点，检索时按目录路径重新解析文件。
- **选定**：B。
- **原因**：目录新增、移动和删除后，下一次检索应反映当前目录内容。固化文件 ID 会遗漏新增文件并保留移出目录的文件。
- **何时重新考虑**：需要严格的版本化快照或审计重放时，另行增加范围快照能力。

### 决策 3：工作台和助手是否各自实现选择器

- **备选**：
  - A. 两个应用各写一套树选择器和范围转换。
  - B. 保持两个应用现有 UI 边界，复用统一的范围协议和后端解析服务。
- **选定**：B。
- **原因**：client 使用 Recoil/既有 shadcn 体系，platform 使用 Zustand/bs-ui，强行共享组件会违反两个 SPA 的边界。共享协议和后端逻辑可以避免检索语义分叉。
- **何时重新考虑**：两个应用迁移到同一组件包且设计规范批准后，再抽取视觉组件。

### 决策 4：空范围行为

- **备选**：
  - A. 范围无命中时回退到整个空间。
  - B. 返回无命中并阻止范围外检索。
- **选定**：B。
- **原因**：用户明确要求应用后不能超出选择范围。回退会造成数据越权和回答不可解释。
- **何时重新考虑**：产品明确增加“扩大范围”操作并要求二次确认时。

## 4. 系统现状

### 4.1 数据流

工作台选择 → client 会话草稿/提交请求 → workstation chat service → `UseKnowledgeBaseParam` 解析 → `aretrieve_space_documents` / `KnowledgeSpaceChatService` 范围过滤 → Milvus/ES 检索。

助手构建选择 → platform `assistantState.knowledge_list` → assistant API 保存知识引用 → `assistant_agent.py` 创建知识工具 → `space_flow_retrieval` 按调用身份和授权检索。

当前工作台请求主要传 `knowledge_space_ids` 和 `knowledge_space_tag_filters`。助手保存主要传知识空间 ID。知识空间服务已有 `chat_folder`、`get_children_by_prefix` 和 `candidate_file_ids` 能力，但工作台和助手选择协议尚未把目录/文件范围贯穿到运行时。

### 4.2 关键数据结构与字段约定

拟新增 `knowledge_space_scopes`，类型为可空数组。示例为 `[{"space_id":1,"type":"folder","node_id":42},{"space_id":1,"type":"file","node_id":63},{"space_id":2,"type":"space"}]`。ID 为正整数，目录和文件必须有节点 ID，整空间必须显式选中。只存标识，名称与路径按当前可见性读取。缺失或 null 兼容旧空间 ID 列表，显式空数组代表零个空间。格式错误拒绝请求。新数组决定范围，旧 ID 仅用于兼容与绑定校验，禁止并入额外空间。

工作台 KnowledgeSpaceDialog 展开与勾选独立，按需加载子项，名称搜索显示完整可见路径。草稿与已应用值隔离。工作台与助手通过 @bisheng/knowledge 共用勾选规则。勾选空间或目录后，下级继承选中状态。取消其中一项时，沿目标路径分页读取各级兄弟项，保留其他分支，祖先显示半选。读取失败时保留草稿并阻止应用。已保留的目录继续递归包含新增文件，拆分后的父级只保留明确选中的分支。KnowledgeAskBar 将当前目录带入新对话。composerKnowledge 按空间聚合节点，useAiChat 提交完整选择；chat_service 恢复历史时保留空数组与不可用状态。任务提交和恢复携带同一约束，linsight_knowledge.py 在工具调用时校验目标空间，禁止模型另选未授权范围。

助手保留 knowledge_list 表达绑定关系，AssistantBase 新增同名范围字段，同事务保存。旧客户端更新已限定的助手时保留原范围，绑定冲突要求重新选择。Setting.tsx、编辑页保存和 apps.tsx 复制都传递范围。legacy 和 workstation 驱动均从可信配置读取上限，调试使用经校验的草稿。knowledge_auth 开启按使用者检查，关闭按构建者检查，叠加原有访问人限制。调用范围和助手范围分别展开再按文件取交集。

每次检索校验空间、节点类型、父级归属、状态和权限。按空间合并有效节点，目录按完整路径前缀展开，去重后叠加标签与当前版本约束。部分失效提示并仅使用有效项，全部失效或无命中给出明确提示。候选集为空直接结束。Milvus 和 ES 同时限制范围，返回文档再次核对文件 ID、权限和范围，再供模型与引用使用。切换目录沿用既有对话上下文，范围只约束本次新检索与新增引用。任务恢复时重新校验。

### 4.3 关键模块职责

| 模块 | 职责 | 委托边界 |
|---|---|---|
| client KnowledgeSpaceDialog / composer | 维护选择和草稿 | 权限交给服务端 |
| platform KnowledgeSelect / assistant editor | 保存与回显 | 节点展开交给知识服务 |
| workstation chat service | 恢复会话、排除默认空间 | 文件过滤交给检索服务 |
| knowledge visibility/retrieval service | 解析、过滤、复核 | 授权交给权限模块 |
| assistant reference/agent service | 绑定和运行时上限 | 文件查询交给知识模块 |

## 5. 已知坑 / 反直觉事实

| # | 反直觉事实 | 如果不知道会怎样 | 在哪处理 |
|---|---|---|---|
| 1 | `KnowledgeFile.get_children_by_prefix` 同时返回文件夹和文件 | 只按类型过滤会漏掉目录下的文件或把目录当索引文档 | 范围解析服务按节点类型处理 |
| 2 | 工作台有自动选中且可隐藏的知识空间 | 只改弹窗展示会导致隐藏空间仍随请求发送 | 提交和服务端都按已应用范围重建请求 |
| 3 | 助手每轮按 knowledge_auth 选择检索身份，默认关闭时用创建者，开启时用使用者 | 固定文件清单无法反映权限变化 | 运行时重新解析范围并叠加相应身份的权限。原文件预览和下载单独检查使用者权限 |
| 4 | 目录动态变化是需求的一部分 | 保存全量文件 ID 会遗漏新增文件和移出文件 | 保存目录节点，检索时解析 |
| 5 | client 与 platform 状态管理和组件边界不同 | 抽共享 React 选择器会混入两个 SPA | 共享协议和服务，不共享应用组件 |

## 6. 对外契约与依赖

### 6.1 提供给其他模块

- POST /api/v1/workstation/chat/completions 的 use_knowledge_base 携带 §4.2 数组。UseKnowledgeBaseParam 经 WorkStationService.queryChunksFromDB 传递范围。
- PUT /api/v1/assistant 与 GET /api/{version}/assistant/info/{id} 保存和回显同一字段。build_space_knowledge_tool 和 aretrieve_space_documents 增加可选范围参数，沿用原有调用者默认行为。

### 6.2 依赖

SpaceFileDao.get_children_by_prefix 的路径分隔符决定子树边界。KnowledgeFileVisibilityService.build_index_prefilter 区分无限定和空集合，post_filter_retrievable_files 负责复核。权限服务异常时中止检索。标签或索引过滤失败时禁止重试无约束查询。部署先迁移，再同步升级 API 和所有读写范围的 worker，最后上线前端，防止旧进程忽略范围。复用现有运行环境。

## 7. 测试与可观测

- 后端单元测试覆盖范围展开、重复合并、权限交集、空范围和旧格式兼容。
- API/服务测试覆盖工作台连续追问、任务模式和助手运行时的范围传递。
- 前端使用现有测试基础设施验证树展开、搜索、多选、取消/应用和编辑回显。
- 使用管理员与受限测试用户，打开 `/workspace/c/new` 和 `/assistant/{id}`。用隔离测试空间和助手副本，在兄弟目录放置不同唯一短语，仅选 A 并询问 B 的短语，核对候选、答案及引用。再选 B 做正向对照，重复追问、恢复任务和发布后调用。
- 记录最终候选文件数量和过滤原因的调试日志，不输出受限文件名或内容。

## 8. 后续改进

本次不实现 `@` 文件引用、工作流/桌面端独立范围选择和范围快照审计。若后续需要统一所有入口，再以同一范围协议扩展并单独评审。

## 修订历史

2026-12-23 基于 dev fffd72093 完成设计确认，按用户反馈保留历史上下文。
