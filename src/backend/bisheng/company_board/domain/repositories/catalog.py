import json

from sqlalchemy import case, func
from sqlmodel import select

from bisheng.company_board.domain.repositories.asset_departments import (
    assignment_department_names,
    department_overrides,
)
from bisheng.company_board.domain.repositories.planning_departments import board_departments
from bisheng.company_board.domain.repositories.space_attribution import department_by_space
from bisheng.company_board.domain.repositories.workbench_employees import workbench_assets
from bisheng.core.database import get_async_db_session
from bisheng.database.models.app import APP_STATE_ONLINE, App
from bisheng.database.models.assistant import Assistant, AssistantStatus
from bisheng.database.models.department import Department, UserDepartment
from bisheng.database.models.flow import Flow, FlowStatus, FlowType
from bisheng.knowledge.domain.models.knowledge import AuthTypeEnum, Knowledge, KnowledgeTypeEnum
from bisheng.linsight.domain.models.linsight_skill import LinsightSkill
from bisheng.tool.domain.const import ToolPresetType
from bisheng.tool.domain.models.gpts_tools import GptsTools, GptsToolsType

EXTERNAL_EXECUTION_OBSERVATION = "external"


def personal_skill_name(ident: int) -> str:
    return f"个人 Skill #{ident}"


async def remote_dify_asset_keys(tenant_id: int, asset_keys) -> set[str]:
    app_ids = [key.removeprefix("app:") for key in asset_keys if key.startswith("app:")]
    if not app_ids:
        return set()
    async with get_async_db_session() as session:
        query = select(App.id).where(App.tenant_id == tenant_id, App.app_kind == "remote_dify", App.id.in_(app_ids))
        return {f"app:{app_id}" for app_id in (await session.exec(query)).all()}


def mcp_display_name(metadata, operation):
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except ValueError:
            return operation
    if isinstance(metadata, dict):
        annotations = metadata.get("annotations")
        for title in (metadata.get("title"), annotations.get("title") if isinstance(annotations, dict) else None):
            if isinstance(title, str) and title.strip():
                return title.strip()
    return operation


def employee_sources(tenant_id):
    return [
        (
            "employee",
            "assistant",
            select(Assistant.id, Assistant.name, Assistant.desc, Assistant.create_time, Assistant.user_id).where(
                Assistant.tenant_id == tenant_id,
                Assistant.status == AssistantStatus.ONLINE.value,
                Assistant.is_delete == 0,
            ),
        ),
        (
            "employee",
            "flow",
            select(Flow.id, Flow.name, Flow.description, Flow.create_time, Flow.user_id).where(
                Flow.tenant_id == tenant_id,
                Flow.status == FlowStatus.ONLINE.value,
                Flow.flow_type == FlowType.WORKFLOW.value,
            ),
        ),
        (
            "employee",
            "app",
            select(App.id, App.name, App.description, App.create_time, App.owner_user_id, App.app_kind).where(
                App.tenant_id == tenant_id, App.state == APP_STATE_ONLINE
            ),
        ),
    ]


async def catalog_rows(session, tenant_id: int, *, employees_only=False) -> tuple[list[dict], list[dict]]:
    """Project board-visible assets, creation dates and current reporting departments."""
    sources = [
        *employee_sources(tenant_id),
        (
            "knowledge",
            "knowledge",
            select(
                Knowledge.id,
                Knowledge.name,
                case((Knowledge.auth_type == AuthTypeEnum.PUBLIC, Knowledge.description)),
                Knowledge.create_time,
                Knowledge.user_id,
                Knowledge.type,
            ).where(
                Knowledge.tenant_id == tenant_id,
                Knowledge.type.in_(
                    [KnowledgeTypeEnum.NORMAL.value, KnowledgeTypeEnum.QA.value, KnowledgeTypeEnum.SPACE.value]
                ),
            ),
        ),
        (
            "skill",
            "skill",
            select(
                LinsightSkill.id,
                case(
                    (
                        LinsightSkill.owner_user_id == 0,
                        func.coalesce(func.nullif(LinsightSkill.display_name, ""), LinsightSkill.name),
                    )
                ),
                case((LinsightSkill.owner_user_id == 0, LinsightSkill.description)),
                LinsightSkill.create_time,
                case((LinsightSkill.owner_user_id != 0, LinsightSkill.owner_user_id), else_=LinsightSkill.created_by),
                LinsightSkill.owner_user_id != 0,
            ).where(LinsightSkill.tenant_id == tenant_id, LinsightSkill.enabled == 1),
        ),
        (
            "tool",
            "tool",
            select(
                GptsTools.id,
                GptsTools.name,
                GptsTools.desc,
                GptsTools.create_time,
                GptsTools.user_id,
                GptsTools.type,
                case((GptsTools.is_preset == ToolPresetType.MCP.value, GptsTools.extra)),
                GptsToolsType.is_preset,
            )
            .join(GptsToolsType, GptsToolsType.id == GptsTools.type)
            .where(
                GptsTools.tenant_id == tenant_id,
                GptsToolsType.tenant_id == tenant_id,
                GptsTools.is_delete == 0,
                GptsToolsType.is_delete == 0,
            ),
        ),
    ]
    departments = await board_departments(session, tenant_id)
    assets = await workbench_assets(session, tenant_id, departments)
    owners = {}
    for kind, prefix, query in sources:
        if employees_only and kind != "employee":
            continue
        for ident, name, description, created_at, owner, *extra in (await session.exec(query)).all():
            asset = {
                "id": f"{prefix}:{ident}",
                "kind": kind,
                "name": name,
                "description": description,
                "created_at": created_at,
                "department_id": None,
            }
            if prefix == "app" and extra[0] == "remote_dify":
                asset["execution_observation"] = EXTERNAL_EXECUTION_OBSERVATION
            if prefix == "tool":
                asset["context_key"] = f"toolset:{extra[0]}"
                asset["builtin_tool"] = extra[2] == ToolPresetType.PRESET.value
                asset["name"] = mcp_display_name(extra[1], name)
            if prefix == "app" and extra and extra[0] == "remote_dify":
                asset["execution_observation"] = EXTERNAL_EXECUTION_OBSERVATION
            if prefix == "knowledge":
                asset["knowledge_type"] = extra[0]
            if prefix == "skill" and extra[0]:
                asset["name"] = personal_skill_name(ident)
                asset["personal_skill"] = True
            if owner:
                owners.setdefault(owner, []).append(asset)
            assets.append(asset)
    # Restrict and aggregate primary membership in SQL before mapping descendants.
    ordered_owners = sorted(owners)
    for offset in range(0, len(ordered_owners), 500):
        query = (
            select(UserDepartment.user_id, func.min(Department.id), func.min(Department.name))
            .join(Department, Department.id == UserDepartment.department_id)
            .where(
                Department.tenant_id == tenant_id,
                Department.is_deleted == 0,
                UserDepartment.is_primary == 1,
                UserDepartment.user_id.in_(ordered_owners[offset : offset + 500]),
            )
            .group_by(UserDepartment.user_id)
            .having(func.count(Department.id) == 1)
        )
        for owner, department, name in (await session.exec(query)).all():
            for asset in owners[owner]:
                asset["department_id"] = departments.resolve(department)
                if asset["kind"] == "skill":
                    asset["department_name"] = name
    spaces = {
        int(asset["id"].partition(":")[2]): asset
        for asset in assets
        if asset.get("knowledge_type") == KnowledgeTypeEnum.SPACE.value
    }
    if spaces:
        for ident, department in (await department_by_space(session, tenant_id)).items():
            if ident in spaces:
                # A departmental space is owned by its designated unit even
                # when an administrator from another unit created or published it.
                spaces[ident]["department_id"] = department
                spaces[ident]["department_space"] = True
    overrides = await department_overrides(session, tenant_id)
    if overrides:
        names = await assignment_department_names(session, tenant_id)
        for asset in assets:
            raw_department = overrides.get(asset["id"])
            if raw_department is not None:
                asset["department_id"] = departments.resolve(raw_department)
                asset["department_name"] = names.get(raw_department)
                asset["override_department_id"] = raw_department
    return departments.options, sorted(assets, key=lambda a: (a["kind"], a["name"], a["id"]))


async def load_catalog(tenant_id: int, *, employees_only=False) -> tuple[list[dict], list[dict]]:
    async with get_async_db_session() as session:
        return await catalog_rows(session, tenant_id, employees_only=employees_only)
