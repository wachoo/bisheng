# F125 知识范围

[spec.md](spec.md) ✅ 已评审 · [design.md](design.md) ✅ 已评审 · v3.1.0 · 已拆解

## Wave 1 基础设施与测试

- [x] T001 基础设施。src/backend/bisheng/database/models/assistant.py 与 core/database/alembic 新增可空 JsonType knowledge_space_scopes。单头校验，回滚先备份并禁用受限助手再降级。依赖 无。
- [x] T002 Domain 测试。src/backend/test/knowledge 模拟两目录、跨空间、撤权、空集合和标签，验证双索引和返回文档边界。覆盖 AC: AC-03, AC-05, AC-09, AC-12, AC-13, AC-14, AC-15。依赖 无。
- [x] T003 API 与 Worker 测试。src/backend/test/workstation、test/assistant 验证范围提交、会话与任务恢复、助手复制、两驱动授权及旧数据。覆盖 AC: AC-06, AC-07, AC-08, AC-10, AC-11, AC-16。依赖 T001。
- [x] T004 前端测试。src/frontend/client/src/components/Chat/Input 和 platform/src/pages/BuildPage/assistant 使用目录样本验证展开搜索、多选取消及重开。覆盖 AC: AC-01, AC-02, AC-03, AC-04, AC-06, AC-10。依赖 无。

## Wave 2 共用契约及界面

- [x] T005 Domain。src/backend/bisheng/knowledge/domain/services/space_flow_retrieval.py 和 visibility 服务按空间解析设计 §4.2 knowledge_space_scopes，动态展开、预过滤及复核，缺省兼容工作流。依赖 T002。
- [x] T006 Client。src/frontend/client/src/components/Chat/Input/KnowledgeSpaceDialog.tsx、hooks/useAiChat.ts、pages/knowledge 接入逐层选择、路径、搜索、范围草稿和历史，三语提示。依赖 T004。
- [x] T007 Platform。src/frontend/platform/src/pages/BuildPage/assistant/editAssistant 和 apps.tsx 接入空间树、搜索、保存和复制，保留 QA 和其他 KnowledgeSelect 调用，三语提示。依赖 T004。

## Wave 3 运行时

- [x] T008 API。src/backend/bisheng/workstation/domain 与 api/services/assistant.py、assistant_agent.py 串联 POST /api/v1/workstation/chat/completions、PUT /api/v1/assistant、详情及两种运行驱动，持久化范围并限制调用。依赖 T003、T005。
- [x] T009 Worker。src/backend/bisheng/linsight/domain 与 tool/domain/langchain/linsight_knowledge.py 随任务保存并恢复范围，沿用队列 tenant_id 到 ContextVar，工具调用校验目标。依赖 T008。
- [ ] T010 联调测试。按 design.md §7 在工作台与助手核对目标和兄弟目录，检查范围、权限及历史。覆盖 AC: AC-01, AC-02, AC-03, AC-04, AC-05, AC-06, AC-07, AC-08, AC-09, AC-10, AC-11, AC-12, AC-13, AC-14, AC-15, AC-16。依赖 T006、T007、T009。

## 实际偏差记录

2026-12-23 本地验收

- T010 在本地私有空间「检索范围验收｜模拟差旅制度」创建 7 个目录和 5 个模拟文件。真实检索核对整空间、递归目录、同名目录、空目录、单文件、多选去重。项目组文件从 2026 年移到 2025 年再移回，两个目录的结果均随移动更新。
- 工作台搜索「财务部」可按完整路径区分两处同名目录。选华东得到 480 元及 HD-4826，追问华南查不到，切到华南后沿用上轮问题得到 620 元及 HN-6226。单选项目组文件得到 530 元及 XM-5326。知识空间从 2025 年目录提问得到 360 元及 HD-3625。
- 草稿「验收助手｜华东财务差旅」保存后回显华东 2026 年财务部路径，调试返回 480 元及 HD-4826。撤权、任务恢复及两种驱动有自动化覆盖，受限账号、真实任务恢复和发布后调用仍待实测。
- 沿用官方会话历史、助手状态管理和复制流程。范围解析和校验集中在 knowledge/domain 的独立模块，任务复用 api_meta。升级时重点检查助手表迁移的父版本、工具参数和检索过滤条件。
- 名称搜索覆盖选择器已加载的空间，每个空间返回前 20 条匹配项。目录树支持分页展开。
