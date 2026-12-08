"""Browser endpoints for group BIAM login."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from loguru import logger
from redis.exceptions import RedisError

from bisheng.common.errcode.base import BaseErrorCode
from bisheng.common.schemas.api import resp_200
from bisheng.sso_sync.api.endpoints.biam_phone import complete_phone_verification
from bisheng.sso_sync.domain.services.biam_login_service import (
    BiamAccountError,
    BiamConfigError,
    BiamLoginService,
    BiamUpstreamError,
)
from bisheng.sso_sync.domain.services.biam_login_state import STATE_TTL_SECONDS, consume_state, issue_state
from bisheng.sso_sync.domain.services.biam_phone_settings import STATE_PREFIX

router = APIRouter(prefix="/user/biam", tags=["BIAM SSO"])


def _redirect(location: str) -> RedirectResponse:
    return RedirectResponse(
        location, status_code=302, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    )


def _cookie_name(secure: bool) -> str:
    return "__Host-biam_login" if secure else "biam_login"


@router.get("/availability")
async def availability():
    return resp_200({"enabled": BiamLoginService.configured()})


@router.get("/authorize")
async def authorize(from_portal: bool = False):
    if not BiamLoginService.configured():
        return _redirect("/?biam_error=config")
    try:
        state, nonce = await issue_state()
        response = _redirect(BiamLoginService.build_authorize_url(state))
        secure = BiamLoginService.secure_callback_cookie()
    except RedisError:
        logger.warning("BIAM login state store unavailable")
        return _redirect("/?biam_error=state")
    except BiamConfigError:
        return _redirect("/?biam_error=config")
    response.set_cookie(
        _cookie_name(secure),
        f"portal.{nonce}" if from_portal else nonce,
        max_age=STATE_TTL_SECONDS,
        path="/",
        httponly=True,
        secure=secure,
        samesite="lax",
    )
    return response


@router.get("/callback")
async def callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if state.startswith(STATE_PREFIX) or (
        state == "STATE" and ("__Host-biam_phone" in request.cookies or "biam_phone" in request.cookies)
    ):
        return await complete_phone_verification(request, state, code, error)
    if not BiamLoginService.configured():
        return _redirect("/?biam_error=config")
    secure = BiamLoginService.secure_callback_cookie()
    cookie_name = _cookie_name(secure)
    nonce = request.cookies.get(cookie_name, "")
    # The group portal's sample link uses a literal STATE. Discard its code
    # and start our own browser-bound flow once, using the existing BIAM session.
    if state == "STATE" and code and not error:
        if not nonce.startswith("portal."):
            return _redirect("/api/v1/user/biam/authorize?from_portal=true")
        # The provider returned its placeholder even on our retry. End this attempt.
        response = _redirect("/?biam_error=state")
        response.delete_cookie(cookie_name, path="/", secure=secure, httponly=True, samesite="lax")
        return response
    try:
        matched = await consume_state(state, nonce.removeprefix("portal."))
    except RedisError:
        logger.warning("BIAM callback state store unavailable")
        return _redirect("/?biam_error=state")
    if not matched:
        return _redirect("/?biam_error=state")
    response = _redirect("/?biam_login=1")
    try:
        if error or not code:
            response = _redirect("/?biam_error=upstream")
        else:
            result = await BiamLoginService.complete_login(code, request, response)
            if result.status_code != 200:
                response = _redirect("/?biam_error=access")
    except BiamConfigError:
        response = _redirect("/?biam_error=config")
    except BiamUpstreamError:
        response = _redirect("/?biam_error=upstream")
    except BiamAccountError:
        response = _redirect("/?biam_error=account")
    except (BaseErrorCode, HTTPException):
        response = _redirect("/?biam_error=access")
    response.delete_cookie(cookie_name, path="/", secure=secure, httponly=True, samesite="lax")
    return response
