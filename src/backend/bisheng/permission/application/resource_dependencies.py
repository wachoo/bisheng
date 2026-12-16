"""Shared resource authorization ports for the resource and service-account endpoints."""

from __future__ import annotations

from typing import Any, Protocol

from bisheng.permission.domain.schemas import (
    GrantMutationRequest,
    PermissionModeApplyRequest,
    PermissionModeDraftRequest,
)
from bisheng.permission.domain.services.permission_action_service import PermissionActor


class ResourcePermissionApiPort(Protocol):
    """Application contract for verified resource permission operations."""

    async def get_grantable_models(
        self,
        *,
        resource_type: str,
        resource_id: str,
        actor: PermissionActor,
    ) -> Any: ...

    async def list_service_account_grants(
        self,
        *,
        tenant_id: int,
        service_account_id: int,
    ) -> Any: ...

    async def revoke_service_account_grants(
        self,
        *,
        tenant_id: int,
        service_account_id: int,
        actor: PermissionActor,
    ) -> Any: ...

    async def list_grantable_resources(
        self,
        *,
        tenant_id: int,
        resource_type: str | None,
        keyword: str | None,
    ) -> Any: ...

    async def get_context(
        self,
        *,
        resource_type: str,
        resource_id: str,
        actor: PermissionActor,
    ) -> Any: ...

    async def list_grants(
        self,
        *,
        resource_type: str,
        resource_id: str,
        actor: PermissionActor,
        cursor: str | None,
        page_size: int,
        keyword: str = "",
        subject_type: str | None = None,
    ) -> Any: ...

    async def get_my_permissions(
        self,
        *,
        resource_type: str,
        resource_id: str,
        actor: PermissionActor,
    ) -> Any: ...

    async def mutate_grants(
        self,
        *,
        resource_type: str,
        resource_id: str,
        actor: PermissionActor,
        request: GrantMutationRequest,
        service_account_tenant_id: int | None = None,
    ) -> Any: ...

    async def create_mode_draft(
        self,
        *,
        resource_type: str,
        resource_id: str,
        actor: PermissionActor,
        request: PermissionModeDraftRequest,
    ) -> Any: ...

    async def apply_mode_draft(
        self,
        *,
        resource_type: str,
        resource_id: str,
        draft_id: str,
        actor: PermissionActor,
        request: PermissionModeApplyRequest,
    ) -> Any: ...


_resource_permission_api: ResourcePermissionApiPort | None = None


def configure_resource_permission_api(api: ResourcePermissionApiPort) -> None:
    """Install the process-wide resource permission application adapter."""

    global _resource_permission_api
    _resource_permission_api = api


async def get_resource_permission_api() -> ResourcePermissionApiPort:
    """Return the configured resource permission adapter."""

    from bisheng.permission.application.process_runtime import get_f048_process_runtime

    await get_f048_process_runtime()
    if _resource_permission_api is None:
        raise RuntimeError("F048 resource permission API is not configured")
    return _resource_permission_api
