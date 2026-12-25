"""Authorize a chat's explicit knowledge selection before exposing names, tags or content."""

from bisheng.common.errcode.knowledge_space import SpacePermissionDeniedError
from bisheng.knowledge.domain.models.knowledge import KnowledgeDao, KnowledgeTypeEnum
from bisheng.permission.application.business_authorization import batch_check_business_actions
from bisheng.permission.application.identity import resolve_permission_actor
from bisheng.permission.domain.services.data_scope import DATA_SCOPE_ALL
from bisheng.permission.domain.services.permission_action_service import PermissionActor


async def task_user_actor(user_id, tenant, *, data_scope=DATA_SCOPE_ALL):
    """Re-evaluate the submitting user's live roles when the queued task runs."""
    from bisheng.permission.application.relation_api import is_tenant_admin
    from bisheng.utils.http_middleware import _check_is_global_super

    global_admin = await _check_is_global_super(user_id)
    tenant_admin = not global_admin and await is_tenant_admin(user_id, tenant)
    return PermissionActor(
        user_id=user_id,
        current_tenant_id=tenant,
        super_admin=global_admin,
        tenant_admin_tenant_ids=frozenset({tenant}) if tenant_admin else frozenset(),
        data_scope=data_scope,
    )


async def selected_knowledge(user, libraries, spaces, *, actor=None, route_by_actual_type=False):
    libraries, spaces = set(libraries or []), set(spaces or [])
    ids = sorted(libraries | spaces)
    if not ids:
        return []
    actor = actor or await resolve_permission_actor(user)
    rows = await KnowledgeDao.aget_list_by_ids(ids)
    if {r.id for r in rows} != set(ids) or any(r.tenant_id != actor.current_tenant_id for r in rows):
        raise SpacePermissionDeniedError()
    if route_by_actual_type:
        # Legacy selectors may put a space in the organization list or still send
        # the retired personal KB. Route by the row's actual type and drop private KBs.
        visible_rows = []
        grouped: dict[str, set[int]] = {}
        for row in rows:
            if row.type == KnowledgeTypeEnum.PRIVATE.value:
                continue
            if row.type == KnowledgeTypeEnum.SPACE.value:
                resource_type = "knowledge_space"
            elif row.type in {KnowledgeTypeEnum.NORMAL.value, KnowledgeTypeEnum.QA.value}:
                resource_type = "knowledge_library"
            else:
                raise SpacePermissionDeniedError()
            grouped.setdefault(resource_type, set()).add(row.id)
            visible_rows.append(row)
        for resource_type, requested in grouped.items():
            grants = await batch_check_business_actions(
                user, resource_type=resource_type, resource_ids=requested, actions=("visible",), actor=actor
            )
            if any("visible" not in grants.get(str(ident), ()) for ident in requested):
                raise SpacePermissionDeniedError()
        return visible_rows
    if libraries & spaces:
        raise SpacePermissionDeniedError()
    for resource, requested, types in (
        ("knowledge_space", spaces, {KnowledgeTypeEnum.SPACE.value}),
        ("knowledge_library", libraries, {KnowledgeTypeEnum.NORMAL.value, KnowledgeTypeEnum.QA.value}),
    ):
        if not requested:
            continue
        if any(r.type not in types for r in rows if r.id in requested):
            raise SpacePermissionDeniedError()
        grants = await batch_check_business_actions(
            user, resource_type=resource, resource_ids=requested, actions=("visible",), actor=actor
        )
        if any("visible" not in grants.get(str(ident), ()) for ident in requested):
            raise SpacePermissionDeniedError()
    return rows
