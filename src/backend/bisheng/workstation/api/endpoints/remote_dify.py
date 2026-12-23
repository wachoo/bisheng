"""Session launch in the Workbench's active tenant."""

from fastapi import APIRouter, Depends

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.schemas.api import UnifiedResponseModel, resp_200
from bisheng.workstation.domain.services.remote_dify import launch_remote_dify

router = APIRouter(prefix="/workbench/remote-dify", tags=["WorkbenchRemoteDify"])


@router.post("/{app_id}/launch", response_model=UnifiedResponseModel[dict])
async def launch_remote_dify_app(
    app_id: str, supports_redirect: bool = False, user: UserPayload = Depends(UserPayload.get_login_user)
):
    return resp_200(data=await launch_remote_dify(app_id, user, supports_redirect=supports_redirect))
