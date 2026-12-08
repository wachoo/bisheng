"""Verify a signed-in user's phone through BIAM without issuing a login session."""

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, SecretStr
from redis.exceptions import RedisError

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.exceptions.auth import JWTDecodeError
from bisheng.common.schemas.api import resp_200
from bisheng.database.models.tenant import ROOT_TENANT_ID
from bisheng.sso_sync.domain.services import biam_phone_settings as phone_settings
from bisheng.sso_sync.domain.services.biam_login_service import BiamConfigError, BiamLoginService, BiamUpstreamError
from bisheng.sso_sync.domain.services.biam_login_state import STATE_TTL_SECONDS
from bisheng.user.domain.models.user import UserDao
from bisheng.user.domain.phone import complete_mobile
from bisheng.user.domain.services.auth import AuthJwt
from bisheng.utils.http_middleware import _apply_token_version_and_visible

router = APIRouter(prefix="/user/phone", tags=["Account settings"])


class PhoneRequest(BaseModel):
    phone_number: SecretStr


def _cookie_name(secure: bool) -> str:
    return "__Host-biam_phone" if secure else "biam_phone"


async def _account(actor: UserPayload):
    row = await UserDao.aget_user(actor.user_id) if actor.user_id > 0 else None
    if row is None or row.delete or row.token_version != actor.token_version:
        raise HTTPException(401, detail="Active account required")
    return row


@router.get("")
async def read_phone(response: Response, actor: UserPayload = Depends(UserPayload.get_login_user)):
    user = await _account(actor)
    response.headers["Cache-Control"] = "no-store"
    return resp_200({"phone_number": user.phone_number, "biam_enabled": BiamLoginService.configured()})


@router.post("/verify")
async def start_phone_verification(
    body: PhoneRequest, request: Request, response: Response, actor: UserPayload = Depends(UserPayload.get_login_user)
):
    user = await _account(actor)
    token = request.cookies.get("access_token_cookie", "")
    if not token:
        raise HTTPException(401, detail="Browser session required")
    phone = complete_mobile(body.phone_number.get_secret_value())
    if not phone:
        raise HTTPException(400, detail="Invalid phone number")
    try:
        callback = urlsplit(BiamLoginService.callback_uri())
        origin = request.headers.get("origin")
        if request.headers.get("sec-fetch-site") == "cross-site" or (
            origin and origin != f"{callback.scheme}://{callback.netloc}"
        ):
            raise HTTPException(403, detail="Account changes require the app origin")
        state, nonce = await phone_settings.start_change(user, phone, token)
        url = BiamLoginService.build_authorize_url(state)
    except (BiamConfigError, RedisError):
        raise HTTPException(503, detail="BIAM verification unavailable") from None
    secure = callback.scheme == "https"
    response.set_cookie(
        _cookie_name(secure), nonce, max_age=STATE_TTL_SECONDS, path="/", httponly=True, secure=secure, samesite="lax"
    )
    response.headers["Cache-Control"] = "no-store"
    return resp_200({"authorize_url": url})


def _result(outcome: str) -> RedirectResponse:
    return RedirectResponse(
        "/workspace/settings/account?phone_result=" + outcome,
        302,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


async def _current_subject(request: Request, token: str, user_id: int) -> dict | None:
    subject = AuthJwt(req=request).get_subject()
    if subject.get("user_id") != user_id:
        return None
    if await _apply_token_version_and_visible(request, token, decoded_subject=subject) is not None:
        return None
    return subject


async def complete_phone_verification(request: Request, state: str, code: str, error: str) -> Response:
    try:
        secure = BiamLoginService.secure_callback_cookie()
    except BiamConfigError:
        return _result("unavailable")
    cookie = _cookie_name(secure)
    nonce = request.cookies.get(cookie, "")
    try:
        change = await phone_settings.consume_change(state, nonce)
        if change is None:
            response = _result("expired")
            if state == "STATE":
                # A provider echoing a fixed state cannot complete this change.
                # End this attempt so the ordinary group portal works immediately.
                response.delete_cookie(cookie, path="/", secure=secure, httponly=True, samesite="lax")
            return response
        token = request.cookies.get("access_token_cookie", "")
        if not change.matches_session(nonce, token):
            outcome = "session"
        elif error or not code:
            outcome = "cancelled"
        else:
            # /oauth2 is anonymous for normal BIAM logins. Reapply signed-in
            # session checks here, including kicked-off and enterprise sessions.
            if await _current_subject(request, token, change.user_id) is None:
                outcome = "session"
            else:
                verified = await BiamLoginService.verified_phone(code)
                # The network exchange can outlive this login or coincide with
                # another device replacing it. Recheck immediately before writing.
                subject = await _current_subject(request, token, change.user_id)
                if subject is None:
                    outcome = "session"
                else:
                    outcome = await phone_settings.save_change(
                        change, nonce, verified, subject.get("tenant_id", ROOT_TENANT_ID)
                    )
    except JWTDecodeError:
        outcome = "session"
    except (RedisError, BiamConfigError, BiamUpstreamError):
        outcome = "unavailable"
    response = _result(outcome)
    response.delete_cookie(cookie, path="/", secure=secure, httponly=True, samesite="lax")
    return response
