"""Administrative space inventory, without file metadata or storage addresses."""

from sqlmodel import select

from bisheng.core.context.tenant import bypass_tenant_filter
from bisheng.core.database import get_async_db_session
from bisheng.database.models.department import Department
from bisheng.department.domain.repositories.directory_repository import directory_condition
from bisheng.department.domain.schemas.directory_scope import DirectoryScope
from bisheng.knowledge.domain.models.department_knowledge_space import DepartmentKnowledgeSpace as Binding
from bisheng.knowledge.domain.models.knowledge import Knowledge, KnowledgeTypeEnum


async def space_status(
    tenant: int,
    *,
    department_only: bool = True,
    include_hidden: bool = True,
    order_by: str = "name",
    directory: DirectoryScope | None = None,
) -> list[dict]:
    # An ORM-wide tenant criterion on a nullable JOIN would drop ordinary spaces.
    # Query the department metadata separately, with a tenant predicate on each table.
    department_scope = directory_condition(directory) if directory else Department.tenant_id == tenant
    bindings = (
        select(
            Binding.space_id,
            Binding.department_id,
            Department.name.label("department_name"),
            Binding.is_hidden,
            Binding.approval_enabled,
            Binding.sensitive_check_enabled,
        )
        .join(Department, Department.id == Binding.department_id)
        .where(Binding.tenant_id == tenant, department_scope, Department.is_deleted == 0)
    )
    spaces = (
        select(Knowledge.id, Knowledge.name, Knowledge.state, Knowledge.auth_type, Knowledge.is_released)
        .where(Knowledge.tenant_id == tenant, Knowledge.type == KnowledgeTypeEnum.SPACE.value)
        .order_by(Knowledge.update_time.desc() if order_by == "update_time" else Knowledge.name, Knowledge.id)
    )
    if department_only:
        spaces = spaces.where(Knowledge.id.in_(select(Binding.space_id).where(Binding.tenant_id == tenant)))
    async with get_async_db_session() as db:
        with bypass_tenant_filter():
            metadata = {row.space_id: dict(row._mapping) for row in (await db.exec(bindings)).all()}
        result = []
        for row in (await db.exec(spaces)).all():
            binding = metadata.get(row.id)
            if department_only and not binding:
                continue
            if binding and binding["is_hidden"] and not include_hidden:
                continue
            fields = dict(binding or {})
            fields.pop("space_id", None)
            result.append({**row._mapping, **fields, "space_kind": "department" if binding else "normal"})
        return result
