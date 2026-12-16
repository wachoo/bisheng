"""Bounded business-owned names for a verified tenant's authorization summary."""

from sqlmodel import col, select

from bisheng.core.context.tenant import strict_tenant_filter, tenant_execution_scope
from bisheng.core.database import get_async_db_session
from bisheng.database.models.group import Group
from bisheng.department.application.directory import department_display_records


class PermissionSubjectRepository:
    async def service_account_dependencies(self, tenant_id, resources, *, candidates):
        """Expose only enterprise metadata, never tool credentials or personal bundles."""
        from bisheng.linsight.domain.models.linsight_skill import LinsightSkill
        from bisheng.tool.domain.models.gpts_tools import GptsTools, GptsToolsType

        skill_ids = [int(key) for kind, key in resources if kind == "linsight_skill" and key.isdigit()]
        tool_ids = [int(key) for kind, key in resources if kind == "tool" and key.isdigit()]
        result = {}
        async with get_async_db_session() as session:
            for offset in range(0, len(skill_ids), 500):
                query = select(LinsightSkill.id, LinsightSkill.name, LinsightSkill.display_name).where(
                    LinsightSkill.tenant_id == tenant_id,
                    LinsightSkill.owner_user_id == 0,
                    LinsightSkill.source != "personal",
                    col(LinsightSkill.id).in_(skill_ids[offset : offset + 500]),
                )
                # Keep disabled dependencies visible on the granted list so they can be revoked.
                if candidates:
                    query = query.where(LinsightSkill.enabled == 1)
                for ident, name, display_name in (await session.exec(query)).all():
                    result["linsight_skill", str(ident)] = {"resource_name": display_name or name}
            for offset in range(0, len(tool_ids), 500):
                query = select(GptsToolsType.id, GptsToolsType.name).where(
                    GptsToolsType.tenant_id == tenant_id,
                    GptsToolsType.is_delete == 0,
                    col(GptsToolsType.id).in_(tool_ids[offset : offset + 500]),
                )
                groups = dict((await session.exec(query)).all())
                if not groups:
                    continue
                for ident, name in groups.items():
                    result["tool", str(ident)] = {"resource_name": name, "tool_names": []}
                items = (
                    select(GptsTools.type, GptsTools.name)
                    .where(
                        GptsTools.tenant_id == tenant_id,
                        GptsTools.is_delete == 0,
                        col(GptsTools.type).in_(groups),
                    )
                    .order_by(GptsTools.id)
                )
                for group_id, name in (await session.exec(items)).all():
                    result["tool", str(group_id)]["tool_names"].append(name)
        return result

    async def load(self, tenant_id, subjects):
        departments = await department_display_records(
            tenant_id, [int(ident) for typ, ident in subjects if typ == "department"]
        )
        result = {("department", str(row.id)): row for row in departments.values() if row.status == "active"}
        with tenant_execution_scope(tenant_id), strict_tenant_filter():
            async with get_async_db_session() as session:
                for kind, model in (("user_group", Group),):
                    ids = tuple({int(ident) for typ, ident in subjects if typ == kind})
                    for offset in range(0, len(ids), 500):
                        rows = (
                            await session.exec(select(model).where(col(model.id).in_(ids[offset : offset + 500])))
                        ).all()
                        for row in rows:
                            if row.tenant_id == tenant_id and getattr(row, "status", "active") == "active":
                                result[(kind, str(row.id))] = row
        return result
