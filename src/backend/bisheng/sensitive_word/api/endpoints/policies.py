from fastapi import APIRouter, Depends
from starlette.concurrency import run_in_threadpool

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.errcode.http_error import UnAuthorizedError
from bisheng.common.schemas.api import resp_200, resp_500
from bisheng.common.services import commercial_features
from bisheng.sensitive_word.domain.schemas import (
    SensitiveWordBusinessType,
    SensitiveWordPolicyPayload,
)
from bisheng.sensitive_word.domain.services.sensitive_word_policy_service import (
    SensitiveWordPolicyService,
)

router = APIRouter(prefix="/sensitive-word-policies", tags=["sensitive-word-policies"])


async def _policy_admin(
    business_type: SensitiveWordBusinessType,
    login_user: UserPayload = Depends(UserPayload.get_tenant_admin_user),
) -> UserPayload:
    if business_type == SensitiveWordBusinessType.WORKBENCH_CHAT:
        status = await run_in_threadpool(commercial_features.runtime)
        if not status["workbench_controls"]:
            raise UnAuthorizedError.http_exception()
    return login_user


@router.get("/{business_type}")
async def get_sensitive_word_policy(
    business_type: SensitiveWordBusinessType,
    login_user: UserPayload = Depends(_policy_admin),
):
    policy = await SensitiveWordPolicyService.aget_policy(login_user, business_type)
    return resp_200(policy.model_dump())


@router.put("/{business_type}")
async def update_sensitive_word_policy(
    business_type: SensitiveWordBusinessType,
    payload: SensitiveWordPolicyPayload,
    login_user: UserPayload = Depends(_policy_admin),
):
    try:
        policy = await SensitiveWordPolicyService.aupsert_policy(login_user, business_type, payload)
    except ValueError as exc:
        return resp_500(message=str(exc))
    return resp_200(policy.model_dump())
