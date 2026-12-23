"""Tenant-scoped, batch-only projection of live bindings for entry monitoring."""

from sqlalchemy import and_, case
from sqlmodel import select

from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyConfig, RemoteDifyRelease
from bisheng.app_runtime.domain.models.runtime_delivery import RuntimeRoute
from bisheng.core.context.tenant import strict_tenant_filter
from bisheng.core.database import get_async_db_session
from bisheng.database.models.app import APP_KIND_HOSTED, APP_KIND_REMOTE_DIFY, APP_STATE_ONLINE, App
from bisheng.database.models.assistant import Assistant, AssistantStatus
from bisheng.database.models.flow import Flow, FlowStatus, FlowType
from bisheng.knowledge.domain.models.knowledge import Knowledge, KnowledgeState, KnowledgeTypeEnum
from bisheng.linsight.domain.models.linsight_skill import LinsightSkill
from bisheng.tool.domain.const import ToolPresetType
from bisheng.tool.domain.models.gpts_tools import GptsTools, GptsToolsType


def _queries(tenant):
    yield (
        "assistant",
        select(Assistant.id, Assistant.update_time, Assistant.runtime_driver).where(
            Assistant.tenant_id == tenant, Assistant.status == AssistantStatus.ONLINE.value, Assistant.is_delete == 0
        ),
    )
    yield (
        "flow",
        select(Flow.id, Flow.update_time).where(
            Flow.tenant_id == tenant,
            Flow.status == FlowStatus.ONLINE.value,
            Flow.flow_type == FlowType.WORKFLOW.value,
            Flow.creation_state == "READY",
            Flow.is_delete == 0,
        ),
    )
    yield (
        "knowledge",
        select(Knowledge.id, Knowledge.update_time, Knowledge.collection_name, Knowledge.index_name).where(
            Knowledge.tenant_id == tenant,
            Knowledge.type.in_(
                [k.value for k in (KnowledgeTypeEnum.NORMAL, KnowledgeTypeEnum.QA, KnowledgeTypeEnum.SPACE)]
            ),
            Knowledge.state.in_([KnowledgeState.PUBLISHED.value, KnowledgeState.REBUILDING.value]),
        ),
    )
    yield (
        "skill",
        select(
            LinsightSkill.id,
            LinsightSkill.update_time,
            LinsightSkill.owner_user_id,
            LinsightSkill.name,
            LinsightSkill.content_hash,
            LinsightSkill.object_path,
        ).where(LinsightSkill.tenant_id == tenant, LinsightSkill.enabled == 1),
    )
    yield (
        "tool",
        (
            select(
                GptsTools.id,
                GptsTools.update_time,
                GptsTools.tool_key,
                GptsTools.is_preset,
                GptsTools.type,
                GptsToolsType.update_time.label("group_updated"),
                GptsToolsType.server_host,
                case((GptsTools.is_preset == ToolPresetType.PRESET.value, GptsTools.extra)).label("tool_extra"),
                case((GptsTools.is_preset == ToolPresetType.PRESET.value, GptsToolsType.extra)).label("group_extra"),
                case((GptsTools.is_preset == ToolPresetType.MCP.value, GptsToolsType.openapi_schema)).label("mcp"),
            )
            .join(GptsToolsType, GptsToolsType.id == GptsTools.type)
            .where(
                GptsTools.tenant_id == tenant,
                GptsToolsType.tenant_id == tenant,
                GptsTools.is_delete == 0,
                GptsToolsType.is_delete == 0,
            )
        ),
    )
    # Never fall back to a draft, staged replacement or history when a pointer is missing.
    yield (
        "app",
        (
            select(
                App.id,
                RemoteDifyRelease.create_time.label("update_time"),
                RemoteDifyRelease.id.label("release_id"),
                RemoteDifyRelease.webapp_url,
                RemoteDifyConfig.resume_token,
            )
            .join(RemoteDifyConfig, RemoteDifyConfig.app_id == App.id)
            .join(
                RemoteDifyRelease,
                and_(RemoteDifyRelease.app_id == App.id, RemoteDifyRelease.id == RemoteDifyConfig.current_release_id),
            )
            .where(
                App.tenant_id == tenant,
                App.state == APP_STATE_ONLINE,
                App.app_kind == APP_KIND_REMOTE_DIFY,
                RemoteDifyConfig.tenant_id == tenant,
                RemoteDifyRelease.tenant_id == tenant,
                RemoteDifyRelease.outcome.in_(["activated", "staged"]),
            )
        ),
    )
    yield (
        "app",
        (
            select(
                App.id,
                RuntimeRoute.update_time,
                RuntimeRoute.version_id,
                RuntimeRoute.generation,
                RuntimeRoute.route_epoch,
                RuntimeRoute.target,
                RuntimeRoute.route_key,
            )
            .join(RuntimeRoute, RuntimeRoute.app_id == App.id)
            .where(
                App.tenant_id == tenant,
                App.state == APP_STATE_ONLINE,
                App.app_kind == APP_KIND_HOSTED,
                RuntimeRoute.tenant_id == tenant,
                RuntimeRoute.status == "serving",
                RuntimeRoute.version_id == App.current_version_id,
            )
        ),
    )


async def read_bindings(tenant: int, asset_keys: set[str]) -> dict[str, dict]:
    if not asset_keys:
        return {}
    records = {}
    kinds = {key.partition(":")[0] for key in asset_keys}
    with strict_tenant_filter():
        async with get_async_db_session() as db:
            for prefix, query in _queries(tenant):
                if prefix not in kinds:
                    continue
                for row in (await db.exec(query)).all():
                    key = f"{prefix}:{row.id}"
                    fields = dict(row._mapping)
                    if key in asset_keys and fields.get("route_key", key) == key:
                        records[key] = fields
    return records
