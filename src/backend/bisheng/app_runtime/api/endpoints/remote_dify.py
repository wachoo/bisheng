"""Build-side endpoints for the Dify app aggregate."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from bisheng.app_publish.application.remote_dify import get_remote_dify_publish_status
from bisheng.app_runtime.application.remote_dify import RemoteDifyAppService, classify_remote_link
from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.schemas.api import UnifiedResponseModel, resp_200

router = APIRouter(prefix="/remote-dify-apps", tags=["RemoteDifyApp"])

AppName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
AppDescription = Annotated[str, StringConstraints(max_length=1000)]
AppLogo = Annotated[str, StringConstraints(max_length=512)]


class RemoteLinkPreview(BaseModel):
    webapp_url: str


@router.post("/preview", response_model=UnifiedResponseModel[dict])
async def preview_remote_link(body: RemoteLinkPreview, user: UserPayload = Depends(UserPayload.get_login_user)):
    return resp_200(data={"open_mode": classify_remote_link(body.webapp_url, preview=True)})


class RemoteDifyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: AppName
    description: AppDescription | None = None
    logo: AppLogo | None = None
    webapp_url: str


class RemoteDifyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: AppName | None = None
    description: AppDescription | None = None
    logo: AppLogo | None = None
    webapp_url: str | None = None

    @model_validator(mode="after")
    def validate_required_fields(self):
        if any(field in self.model_fields_set and getattr(self, field) is None for field in ("name", "webapp_url")):
            raise ValueError("name and webapp_url cannot be null")
        return self


@router.post("", response_model=UnifiedResponseModel[dict])
async def create_remote_dify_app(body: RemoteDifyCreate, user: UserPayload = Depends(UserPayload.get_app_creator_user)):
    return resp_200(data=await RemoteDifyAppService.create(user, **body.model_dump()))


@router.get("/{app_id}", response_model=UnifiedResponseModel[dict])
async def get_remote_dify_app(app_id: str, user: UserPayload = Depends(UserPayload.get_login_user)):
    detail = await RemoteDifyAppService.detail(app_id, user)
    detail["publish_status"] = await get_remote_dify_publish_status(app_id, user)
    return resp_200(data=detail)


@router.patch("/{app_id}", response_model=UnifiedResponseModel[dict])
async def patch_remote_dify_app(
    app_id: str, body: RemoteDifyPatch, user: UserPayload = Depends(UserPayload.get_login_user)
):
    return resp_200(data=await RemoteDifyAppService.patch(app_id, user, body.model_dump(exclude_unset=True)))


@router.post("/{app_id}/stop", response_model=UnifiedResponseModel[dict])
async def stop_remote_dify_app(app_id: str, user: UserPayload = Depends(UserPayload.get_login_user)):
    return resp_200(data=await RemoteDifyAppService.set_online(app_id, user, online=False))


@router.post("/{app_id}/resume", response_model=UnifiedResponseModel[dict])
async def resume_remote_dify_app(app_id: str, user: UserPayload = Depends(UserPayload.get_login_user)):
    return resp_200(data=await RemoteDifyAppService.set_online(app_id, user, online=True))
