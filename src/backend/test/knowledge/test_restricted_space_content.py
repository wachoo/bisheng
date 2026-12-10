from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bisheng.common.errcode.knowledge_space import SpacePermissionDeniedError
from bisheng.knowledge.domain.models.knowledge import AuthTypeEnum, Knowledge, requires_space_content_grant
from bisheng.knowledge.domain.services import selected_knowledge as selections
from bisheng.permission.application import business_authorization as auth
from bisheng.permission.domain.schemas import VerifiedPermissionTarget
from bisheng.permission.domain.services.permission_action_service import F048PermissionService, PermissionActor


def target(resource, tenant=1, *, restricted=True):
    return VerifiedPermissionTarget.from_business_service(
        tenant_id=tenant,
        resource_type=resource,
        resource_id="10",
        resource_version=1,
        context_version="1",
        requires_content_grant=restricted,
    )


@pytest.mark.parametrize(
    ("resource", "action"),
    [
        ("knowledge_space", "visible"),
        ("folder", "visible"),
        ("knowledge_file", "visible"),
        ("knowledge_file", "download"),
    ],
)
async def test_restricted_content_checks_actual_grant_before_access(monkeypatch, resource, action):
    actor = PermissionActor(user_id=9, current_tenant_id=1, super_admin=True)
    registry = SimpleNamespace(resolve=AsyncMock(return_value=target(resource)))
    runtime = SimpleNamespace(
        check_action=AsyncMock(return_value=False), batch_check_actions=AsyncMock(return_value=(False,))
    )
    monkeypatch.setattr(auth, "get_f048_resource_registry", AsyncMock(return_value=registry))
    monkeypatch.setattr(auth, "get_f048_runtime", AsyncMock(return_value=runtime))
    params = {"resource_type": resource, "resource_id": 10, "action": action, "actor": actor}
    assert not await auth.check_business_action(actor, **params)
    assert not (
        await auth.batch_check_business_actions(
            actor, resource_type=resource, resource_ids=[10], actions=[action], actor=actor
        )
    )["10"]
    runtime.check_action.return_value = True
    assert await auth.check_business_action(actor, **params)
    registry.resolve.return_value = target(resource, tenant=2)
    assert not await auth.check_business_action(actor, **params)
    for admin in (actor, PermissionActor(user_id=9, current_tenant_id=1, tenant_admin_tenant_ids=frozenset([1]))):
        assert await F048PermissionService._identity_shortcut(None, admin, target(resource), action=action) is None


@pytest.mark.parametrize("mode", [AuthTypeEnum.PRIVATE, AuthTypeEnum.APPROVAL])
async def test_restricted_space_selection_uses_verified_type_tenant_and_grant(monkeypatch, mode):
    user = PermissionActor(user_id=5, current_tenant_id=1, super_admin=True)
    space = Knowledge(id=10, tenant_id=1, type=3, name="space", auth_type=mode)
    assert requires_space_content_grant(space)
    monkeypatch.setattr(selections.KnowledgeDao, "aget_list_by_ids", AsyncMock(return_value=[space]))
    grants = AsyncMock(return_value={"10": frozenset()})
    monkeypatch.setattr(selections, "batch_check_business_actions", grants)
    with pytest.raises(SpacePermissionDeniedError):
        await selections.selected_knowledge(user, [], [10], actor=user)
    with pytest.raises(SpacePermissionDeniedError):
        await selections.selected_knowledge(user, [10], [], actor=user)
    grants.return_value = {"10": frozenset(["visible"])}
    assert await selections.selected_knowledge(user, [], [10], actor=user) == [space]
    space.tenant_id = 2
    with pytest.raises(SpacePermissionDeniedError):
        await selections.selected_knowledge(user, [], [10], actor=user)
