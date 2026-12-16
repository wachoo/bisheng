"""Service-account dependency grants from the management endpoint through SQL projection."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bisheng.common.errcode.open_api import ServiceAccountOperationForbiddenError
from bisheng.common.errcode.permission import (
    GrantLevelForbiddenError,
    PermissionDeniedError,
    PermissionInvalidResourceError,
)
from bisheng.linsight.domain.models.linsight_skill import LinsightSkill
from bisheng.linsight.domain.services.skill_permission import SkillPermissionAdapter
from bisheng.open_api.api.endpoints import service_account as accounts
from bisheng.open_api.domain.repositories.service_account_repository import ServiceAccountRepository
from bisheng.permission.application import resource_api
from bisheng.permission.application.control_state import SqlGrantMutationState
from bisheng.permission.application.resource_authorization import ResourceAuthorizationRegistry
from bisheng.permission.application.system_resource_reconcile import reconcile_system_owned_resources
from bisheng.permission.domain.models import ResourcePermissionMode
from bisheng.permission.domain.repositories.grant_repository import GrantRepository, ResourcePermissionModeRepository
from bisheng.permission.domain.schemas import GrantMutationRequest
from bisheng.permission.domain.services.grant_service import GrantService
from bisheng.permission.domain.services.grant_source_service import GrantSourceService
from bisheng.permission.domain.services.permission_action_service import PermissionActor
from bisheng.tenant.domain.repositories import permission_subject_repository
from bisheng.tenant.domain.services.f048_permission_subject import TenantPermissionSubjectDirectory
from bisheng.tool.domain.models import gpts_tools
from bisheng.tool.domain.services.f048_tool_permission import F048ToolPermissionAdapter, ToolDaoPermissionLoader
from test.permission.test_f048_system_resource_repair import _spec
from test.permission.test_f048_system_resource_repair import repair_env as repair_env


@pytest.fixture
async def deps(repair_env, monkeypatch):
    env = repair_env
    env.runtime._grants = GrantService(
        source_service=GrantSourceService(), projection=env.projection, state=SqlGrantMutationState(env.state)
    )
    registry = ResourceAuthorizationRegistry()
    registry.register("linsight_skill", SkillPermissionAdapter(env.runtime))
    registry.register(
        "tool", F048ToolPermissionAdapter(loader=ToolDaoPermissionLoader(env.runtime), permission=env.runtime)
    )
    env.api = resource_api.F048ResourcePermissionApi(
        resources=registry, runtime=env.runtime, subjects=TenantPermissionSubjectDirectory()
    )
    monkeypatch.setattr(permission_subject_repository, "get_async_db_session", env.factory)
    monkeypatch.setattr("bisheng.linsight.domain.repositories.skill_permission.get_async_db_session", env.factory)
    monkeypatch.setattr(gpts_tools, "get_async_db_session", env.factory)
    monkeypatch.setattr("bisheng.core.database.get_async_db_session", env.factory)
    monkeypatch.setattr(resource_api, "GrantRepository", lambda: GrantRepository(env.factory))
    monkeypatch.setattr(
        resource_api, "ResourcePermissionModeRepository", lambda: ResourcePermissionModeRepository(env.factory)
    )
    monkeypatch.setattr(
        ServiceAccountRepository, "get", AsyncMock(return_value=SimpleNamespace(id=8, tenant_id=1, is_enabled=True))
    )
    env.admin = PermissionActor(subject_id=15, tenant_id=1, tenant_admin_tenant_ids=frozenset({1}))
    monkeypatch.setattr(accounts, "permission_actor", AsyncMock(return_value=env.admin))
    async with env.factory() as session:
        session.add(gpts_tools.GptsToolsType(id=902, name="Group", tenant_id=1, is_preset=1))
        session.add(gpts_tools.GptsTools(id=1, name="Lookup", type=902, tenant_id=1, tool_key="lookup"))
        session.add(gpts_tools.GptsTools(id=2, name="Deleted", type=902, tenant_id=1, tool_key="old", is_delete=1))
        for ident, fields in (
            (902, {}),
            (903, {"owner_user_id": 15}),
            (904, {"source": "personal"}),
            (905, {"enabled": False}),
        ):
            session.add(
                LinsightSkill(
                    id=ident,
                    tenant_id=1,
                    name=f"skill-{ident}",
                    display_name=f"Skill {ident}",
                    description="test",
                    object_path="skill.zip",
                    **fields,
                )
            )
        await session.commit()
    await reconcile_system_owned_resources(
        env.runtime,
        (_spec(), *(replace(_spec(), resource_type="linsight_skill", resource_id=str(i)) for i in range(902, 906))),
        apply=True,
        operator_id=15,
    )
    return env


class _ResourceNormalizer:
    async def anormalize_permission_resource(self, resource_type: str, resource_id: str) -> str:
        return resource_type


async def _change(env, kind, key, change, *, version=1):
    return await accounts.mutate_service_account_resource_grants(
        8,
        GrantMutationRequest(
            idempotency_key=f"test-{kind}-{version}-{key}",
            expected_resource_version=version,
            expected_catalog_release_id=1,
            changes=[change],
        ),
        resource_type=kind,
        resource_id=key,
        admin=env.admin,
        api=env.api,
        resources=_ResourceNormalizer(),
    )


def _add(model="viewer", account="8"):
    return {"op": "ADD", "model_key": model, "subject": {"type": "service_account", "id": account}}


@pytest.mark.parametrize("kind,search", [("tool", "lookup"), ("linsight_skill", "Skill")])
async def test_service_account_dependency_grant_and_revoke(deps, kind, search):
    response = await accounts.list_service_account_grantable_resources(
        8, resource_type=kind, keyword=search, _admin=deps.admin, api=deps.api
    )
    [candidate] = response.data
    assert candidate["resource_id"] == "902"
    assert candidate["catalog_release_id"] == 1
    if kind == "tool":
        assert candidate["tool_names"] == ["Lookup"]
    else:
        assert candidate["resource_name"] == "Skill 902"
    visible = ("service_account:8", "visible", f"{kind}:902")
    assert visible not in deps.fga.present
    await _change(deps, kind, "902", _add(candidate["all_members_model_key"]), version=candidate["resource_version"])
    assert visible in deps.fga.present
    if kind == "linsight_skill":
        async with deps.factory() as session:
            row = await session.get(LinsightSkill, 902)
            row.enabled = False
            await session.commit()
    [grant] = await deps.api.list_service_account_grants(tenant_id=1, service_account_id=8)
    assert grant["resource_name"] == candidate["resource_name"]
    assert grant["catalog_release_id"] == 1
    if kind == "tool":
        with pytest.raises(GrantLevelForbiddenError):
            await _change(
                deps,
                kind,
                "902",
                {
                    "op": "MOVE",
                    "target_model_key": "owner",
                    "assignee_id": grant["assignee_id"],
                    "expected_assignee_version": grant["assignee_version"],
                },
                version=grant["resource_version"],
            )
    await _change(
        deps,
        kind,
        "902",
        {"op": "REMOVE", "assignee_id": grant["assignee_id"], "expected_assignee_version": grant["assignee_version"]},
        version=grant["resource_version"],
    )
    assert visible not in deps.fga.present
    assert ("tenant:1#member", "visible", f"{kind}:902") in deps.fga.present


@pytest.mark.parametrize("ident", ["903", "904", "905"])
async def test_reject_personal_or_disabled_skill_even_by_id(deps, ident):
    with pytest.raises(PermissionInvalidResourceError):
        await _change(deps, "linsight_skill", ident, _add())


async def test_reject_other_subject_or_privileged_grant(deps):
    with pytest.raises(ServiceAccountOperationForbiddenError):
        await _change(deps, "tool", "902", _add(account="9"))
    with pytest.raises(GrantLevelForbiddenError):
        await _change(deps, "tool", "902", _add(model="owner"))
    assert ("service_account:8", "visible", "tool:902") not in deps.fga.present


async def test_nonmanager_cannot_assign_a_dependency(deps, monkeypatch):
    actor = PermissionActor(subject_id=4, tenant_id=1)
    monkeypatch.setattr(accounts, "permission_actor", AsyncMock(return_value=actor))
    monkeypatch.setattr(deps.runtime, "check_action", AsyncMock(return_value=False))
    with pytest.raises(PermissionDeniedError):
        await _change(deps, "tool", "902", _add())
    assert ("service_account:8", "visible", "tool:902") not in deps.fga.present


async def test_admin_can_only_manage_dependencies_inside_selected_tenant(deps, monkeypatch):
    monkeypatch.setattr(
        accounts,
        "permission_actor",
        AsyncMock(return_value=PermissionActor(subject_id=15, tenant_id=2, super_admin=True)),
    )
    with pytest.raises(ServiceAccountOperationForbiddenError):
        await _change(deps, "linsight_skill", "902", _add())
    monkeypatch.setattr(accounts.ServiceAccountScopeService, "admitted_tenant", lambda: 1)
    await _change(deps, "linsight_skill", "902", _add())
    assert ("service_account:8", "visible", "linsight_skill:902") in deps.fga.present
    async with deps.factory() as session:
        row = await session.get(gpts_tools.GptsToolsType, 902)
        row.tenant_id = 2
        session.add(
            ResourcePermissionMode(
                tenant_id=2,
                resource_type="tool",
                resource_id="902",
                mode="CUSTOM",
                version=1,
                projection_state="CURRENT",
            )
        )
        await session.commit()
    assert not await deps.api.list_grantable_resources(tenant_id=1, resource_type="tool", keyword=None)
    with pytest.raises(PermissionInvalidResourceError):
        await _change(deps, "tool", "902", _add())
    assert ("service_account:8", "visible", "tool:902") not in deps.fga.present


async def test_search_can_find_a_skill_after_first_500_resource_modes(deps):
    async with deps.factory() as session:
        session.add_all(
            [
                ResourcePermissionMode(
                    tenant_id=1,
                    resource_type="linsight_skill",
                    resource_id=str(i),
                    mode="CUSTOM",
                    version=1,
                    projection_state="CURRENT",
                )
                for i in range(1000, 1500)
            ]
        )
        await session.commit()
    result = await deps.api.list_grantable_resources(tenant_id=1, resource_type="linsight_skill", keyword="Skill 902")
    assert [item["resource_id"] for item in result] == ["902"]
