import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bisheng.common.errcode.knowledge_space import SpacePermissionDeniedError
from bisheng.knowledge.domain.models.knowledge import AuthTypeEnum, Knowledge, requires_space_content_grant
from bisheng.knowledge.domain.services import selected_knowledge as selections
from bisheng.permission.application import business_authorization as auth
from bisheng.permission.application.identity import get_current_permission_actor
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


async def test_tenant_admin_business_visibility_cannot_bypass_restricted_content(monkeypatch):
    actor = PermissionActor(user_id=9, current_tenant_id=1, tenant_admin_tenant_ids=frozenset({1}))
    restricted = target("knowledge_file")
    registry = SimpleNamespace(resolve=AsyncMock(return_value=restricted))
    runtime = SimpleNamespace(
        check_action=AsyncMock(return_value=False), batch_check_actions=AsyncMock(return_value=(False,))
    )
    monkeypatch.setattr(auth, "get_f048_resource_registry", AsyncMock(return_value=registry))
    monkeypatch.setattr(auth, "get_f048_runtime", AsyncMock(return_value=runtime))

    assert not await auth.check_business_action(
        actor, resource_type="knowledge_file", resource_id=10, action="visible", actor=actor
    )
    assert await auth.batch_check_verified_business_actions(actor=actor, targets=[restricted], actions=["visible"]) == {
        ("knowledge_file", "10"): frozenset()
    }
    runtime.check_action.assert_awaited_once()
    runtime.batch_check_actions.assert_awaited_once()


async def test_hybrid_tool_rechecks_restricted_space_as_the_task_actor(monkeypatch):
    from bisheng.tool.domain.langchain.linsight_knowledge import SearchKnowledgeBase
    from bisheng.workstation.domain.services.workstation_service import WorkStationService

    actor = PermissionActor(subject_type="service_account", subject_id=27, tenant_id=1)
    space = Knowledge(id=10, tenant_id=1, type=3, name="space", auth_type=AuthTypeEnum.PRIVATE)
    monkeypatch.setattr(selections.KnowledgeDao, "aquery_by_id", AsyncMock(return_value=space))
    monkeypatch.setattr(selections.KnowledgeDao, "aget_list_by_ids", AsyncMock(return_value=[space]))
    grants = AsyncMock(return_value={"10": frozenset()})
    monkeypatch.setattr(selections, "batch_check_business_actions", grants)

    async def retrieve(_, selection, __, login_user, *, sort_by_source_and_index):
        assert get_current_permission_actor() is actor
        assert selection.knowledge_space_ids == [10]
        assert login_user.user_id == 9
        assert not sort_by_source_and_index
        return [], [], []

    retrieval = AsyncMock(side_effect=retrieve)
    monkeypatch.setattr(WorkStationService, "queryChunksFromDB", retrieval)
    tool = SearchKnowledgeBase(
        allowed_knowledge_ids={"10"}, login_user=SimpleNamespace(user_id=9), knowledge_actor=actor
    )
    context_before = get_current_permission_actor()
    request = {"query": "example", "knowledge_id": "10"}
    assert json.loads(await tool.ainvoke(request))["状态"] == "失败"
    retrieval.assert_not_awaited()
    assert get_current_permission_actor() is context_before

    grants.return_value = {"10": frozenset({"visible"})}
    assert json.loads(await tool.ainvoke(request))["状态"] == "无结果"
    retrieval.assert_awaited_once()
    assert get_current_permission_actor() is context_before


@pytest.mark.parametrize("kind", [0, 1])
async def test_library_and_space_selection_require_visible_for_each_resource(monkeypatch, kind):
    user = PermissionActor(user_id=5, current_tenant_id=1)
    library = Knowledge(id=20, tenant_id=1, type=kind, name="library")
    space = Knowledge(id=10, tenant_id=1, type=3, name="space")
    monkeypatch.setattr(selections.KnowledgeDao, "aget_list_by_ids", AsyncMock(return_value=[space, library]))
    grants = {"knowledge_library": {"20": {"visible"}}, "knowledge_space": {"10": {"visible"}}}

    async def check(_, *, resource_type, resource_ids, actions, actor):
        assert actor == user
        assert actions == ("visible",)
        return grants[resource_type]

    monkeypatch.setattr(selections, "batch_check_business_actions", check)
    assert await selections.selected_knowledge(user, [20], [10], actor=user) == [space, library]
    grants["knowledge_library"]["20"] = {"use"}
    with pytest.raises(SpacePermissionDeniedError):
        await selections.selected_knowledge(user, [20], [10], actor=user)
    grants["knowledge_library"]["20"] = {"visible"}
    grants["knowledge_space"]["10"] = set()
    with pytest.raises(SpacePermissionDeniedError):
        await selections.selected_knowledge(user, [20], [10], actor=user)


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
