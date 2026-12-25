# 全资产心跳与远端链接任务

| 步骤 | 状态 |
| --- | --- |
| spec.md | ✅ 已评审 |
| design.md | ✅ 已评审，沿用已确认轻量方案 |
| tasks.md | ✅ 已拆解 |
| 实现 | 已完成本地开发和隔离验证，部署验收见 [清单](e2e-checklist.md) |

## 任务

后端路径相对 src/backend，前端路径相对 src/frontend。

- [x] T001 在 bisheng/core/database/alembic 与 company_board/domain/models 增加快照、状态历史。依赖: 无。覆盖 AC: AC-05, AC-10
- [x] T002 在 test/app_runtime、test/app_publish 覆盖合法网页、受信嵌入、禁用与发布权限。依赖: 无。覆盖 AC: AC-01, AC-02, AC-03, AC-04
- [x] T003 在 app_runtime、app_publish、platform 构建页、client 工作台实现打开分流。依赖: T002。覆盖 AC: AC-01, AC-02, AC-03, AC-04
- [x] T004 在 test/company_board 覆盖真实成功、探测、复核、换版和权限。依赖: T001。覆盖 AC: AC-05, AC-06, AC-07, AC-08, AC-09, AC-10, AC-14
- [x] T005 在 company_board/domain、worker 实现目录、只读探测、调度与持久化。依赖: T004。覆盖 AC: AC-05, AC-06, AC-07, AC-08, AC-09, AC-10, AC-13
- [x] T006 在 company_board/api 和 platform/src 展示健康、筛选、历史与业务分离。依赖: T004。覆盖 AC: AC-11, AC-12, AC-13, AC-14
- [x] T007 联合验证新旧链接、计量、租户与状态，复核切换说明。依赖: T003, T005, T006。覆盖 AC: AC-01 至 AC-14
