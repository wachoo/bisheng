"""Authenticated account phone settings."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, SecretStr

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.schemas.api import resp_200
from bisheng.user.domain.models.user import UserDao
from bisheng.user.domain.phone import complete_mobile
from bisheng.user.domain.repositories.login_identity import save_account_phone

router = APIRouter(prefix="/user/phone", tags=["Account settings"])


class PhoneRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone_number: SecretStr


@router.get("")
async def read_phone(response: Response, actor: UserPayload = Depends(UserPayload.get_login_user)):
    user = await UserDao.aget_user(actor.user_id) if actor.user_id > 0 else None
    if user is None or user.delete or user.token_version != actor.token_version:
        raise HTTPException(401, detail="Active account required")
    response.headers["Cache-Control"] = "no-store"
    return resp_200({"phone_number": user.phone_number})


@router.put("")
async def update_phone(
    body: PhoneRequest, request: Request, response: Response, actor: UserPayload = Depends(UserPayload.get_login_user)
):
    if actor.user_id <= 0 or not request.cookies.get("access_token_cookie"):
        raise HTTPException(401, detail="Browser session required")
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.url.netloc
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site", "same-origin") != "same-origin" or (
        origin and origin != f"{proto}://{host}"
    ):
        raise HTTPException(403, detail="Account changes require the app origin")
    phone = complete_mobile(body.phone_number.get_secret_value())
    if not phone:
        raise HTTPException(400, detail="Invalid phone number")
    outcome = await save_account_phone(actor.user_id, actor.token_version, actor.tenant_id, phone)
    if outcome == "session":
        raise HTTPException(401, detail="Active account required")
    if outcome == "conflict":
        raise HTTPException(409, detail="Phone number already in use")
    if outcome != "done":
        raise HTTPException(503, detail="Phone update unavailable")
    response.headers["Cache-Control"] = "no-store"
    return resp_200({"phone_number": phone})
