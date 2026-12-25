# 实现与验证记录

[规格](./spec.md) · [设计](./design.md) · [回归用例](./test-cases.md)

| 任务 | 内容及文件范围 | 依赖 | 覆盖 AC | 状态 |
| --- | --- | --- | --- | --- |
| T001 | 首页切换与全名展示。KnowledgeHomePage、home/vnext 的卡片及样式、sidebar/KnowledgeSpaceCardItem | 无 | AC-01、AC-02 | 完成 |
| T002 | 工作台搜索接口与祖先批查。knowledge_space.py、knowledge_space_service.py | 无 | AC-03、AC-05、AC-06 | 完成 |
| T003 | 请求和结果展示。api/knowledge、useFileManager、CompoundSearchInput、FileListRow、FileCard、SearchResultPath、KnowledgeSpaceToolbar 和中英日文案 | T002 | AC-03、AC-05、AC-06 | 完成 |
| T004 | 选中路径的位置和计算。KnowledgeSpacePresentation、SelectionPathBreadcrumb、useSelectionPath | T003 | AC-04、AC-05 | 完成 |
| T005 | 后端测试 test_search_parent_paths、test_file_visible_candidate_pagination，覆盖批查、越权、分页和兼容 | T002 | AC-03、AC-05、AC-06 | 通过 |
| T006 | 前端测试 KnowledgeHomePage、knowledge、SearchResultPath、CompoundSearchInput.errors、KnowledgeSpaceToolbar.mobile、useFileManager、useFileManager.loading 及浏览器交互 | T001、T003、T004 | AC-01 至 AC-06 | 通过 |

## 验证边界

使用 `feat/knowledge-space-navigation` 工作树的本地构建。Chrome 通过本机 19343 端口访问隔离样本。后端在本地镜像 `local/gwork-backend:dev-65757f5e8` 中只读挂载当前代码，禁用外网，模拟数据仓库和权限，84 项通过。尚未在共享测试环境联调真实搜索引擎和权限服务。

Windows 运行 Jest 时仅在测试进程补充模块路径映射。知识模块 62 个套件通过。42 条模拟标签结果分两页加载，滚动与页尾检测同时触发时第二页只请求一次。另两个套件在未修改的基线也失败。上传测试缺少租户范围响应，预览工具栏测试默认无法解析模块，补充转译后仍有一条对权限调用的旧断言失败。保留这些无关逻辑和断言。此次同步更新了分页检查引用的组件路径，以及两项管理员测试的公开空间样本。
