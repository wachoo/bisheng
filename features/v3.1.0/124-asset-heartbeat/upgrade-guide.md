# 远端链接与心跳升级说明

## 发布前

先在隔离测试环境核对当前应用目录、管理权限和调用量。保留原有 Dify 来源配置。检查哪些来源仅限嵌入、哪些确需禁止访问。将禁止访问的主机名写入 `remote_dify.disabled_hosts`，该规则包含子域。移出 `remote_dify.sources` 只会改变打开方式，已保存的普通链接仍可外跳。普通链接应填写面向使用者的正式入口，避免携带登录信息。

## 服务配置

Compose 的 API 和 Worker 共用下列环境变量。Helm 通过后端服务名生成默认健康入口，其他配置通过组件的 extraEnv 同步提供。影响检查目标的配置须在 API 和 Worker 一致，否则页面会把不同目标的快照视为过期版本。

| 变量 | 默认值 | 用途 |
| --- | --- | --- |
| BS_HEARTBEAT_ENABLED | true | 设为 false 后停止派发新检查。已在途的任务仍可能完成 |
| BS_HEARTBEAT_SERVICE_ORIGIN | http://backend:7860 | 原生助手和部门小助手的服务地址。只附加 /health |
| BS_HEARTBEAT_WORKFLOW_ORIGIN | 同上 | 工作流独立部署时填写实际承载服务。共用默认值只能证明公共服务在线 |
| BS_HEARTBEAT_ALLOWED_ORIGINS | 空 | 空格分隔的协议、主机和端口。内网或非标准端口需要逐个批准，包括 Dify、工具和托管实例。不得填写凭据、路径或通配符 |
| BS_HEARTBEAT_REFERENCE_URL | 空 | 可选的同网络参照页。站点失联且参照页也无法验证时记为采集异常 |
| BS_HEARTBEAT_SHARED_SKILL_CACHE | false | 仅当采集节点与实际加载节点共享技能缓存时启用。默认通过对象存储核验当前包 |

公网 HTTP/HTTPS 的标准端口默认允许检查。探测端独立校验出站地址，禁用回环、链路本地地址和高风险管理端口。禁止访问的目标显示未知。发布前按组织出口策略核对网络隔离及 DNS 设置。用户点击合法网页不受心跳状态控制。

## 升级顺序

1. 通过现有迁移入口升级至 `f124_asset_pulse`。父版本为 `v310_f029_client_package_changelog`。新增快照表 `board_asset_pulse`、变更表 `board_pulse_change`，为 `app_remote_dify_config` 增加可空的 `resume_token`。已有链接无需重录。
2. 先更新工作流和普通 Worker，再更新 API、单实例 Beat、管理端和工作台。新 API 可能在预览或选择历史工作流时传递 skip_run_evidence 参数。确认实际执行的启动脚本已更新，消费队列含 `asset_heartbeat`。默认 Compose 将宿主机脚本挂载进 Worker，只更新镜像无法更新挂载内容。
3. 核对 Beat 每 15 秒派发、每租户仅一轮在跑、资产与业务执行范围分别正确。高负荷下尚未检查的目标排入后续轮次。按[验收清单](e2e-checklist.md)检查复核、恢复、统计和隐私。
4. 关闭采集时不补造正常数据。需要整体回退时先停止派发、排空在途任务，再配套回退 API、工作台、看板和 Worker，保留新增表和列。旧应用可能无法打开已新增的普通外链。回退期需明确标注旧版成功率口径，不与心跳覆盖率混用。降级迁移会删除监测历史和恢复标识，不能作为常规回退步骤。
