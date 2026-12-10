"""Remote Dify publish and withdraw actions on the application's management surface."""

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from bisheng.app_publish.domain.services.remote_dify_publish_service import RemoteDifyPublishService
from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.schemas.api import resp_200
from bisheng.utils import get_request_ip

router = APIRouter()


class RemoteDifyWithdrawRequest(BaseModel):
    expected_instance_id: int = Field(gt=0)
    reason: str | None = Field(default=None, max_length=2000)


@router.post("/{app_id}/publish")
async def publish(app_id: str, login_user: UserPayload = Depends(UserPayload.get_login_user)):
    return resp_200(await RemoteDifyPublishService.publish(app_id, login_user))


@router.post("/{app_id}/withdraw")
async def withdraw(
    app_id: str,
    body: RemoteDifyWithdrawRequest,
    request: Request,
    login_user: UserPayload = Depends(UserPayload.get_login_user),
):
    return resp_200(
        await RemoteDifyPublishService.withdraw(
            app_id,
            login_user,
            expected_instance_id=body.expected_instance_id,
            reason=body.reason,
            ip_address=get_request_ip(request),
        )
    )


@router.get("/{app_id}/publish-status")
async def read_publish_status(
    app_id: str, response: Response, login_user: UserPayload = Depends(UserPayload.get_login_user)
):
    response.headers["Cache-Control"] = "no-store"
    return resp_200(await RemoteDifyPublishService.get_status(app_id, login_user))
