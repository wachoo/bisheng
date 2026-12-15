"""Authenticate a BIAM authorization code against an existing G-Work account."""

import os
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import aiohttp
from fastapi import Request, Response
from loguru import logger

from bisheng.common.errcode.user import UserForbiddenError
from bisheng.common.schemas.api import UnifiedResponseModel, resp_200
from bisheng.user.domain.phone import complete_mobile
from bisheng.user.domain.repositories.login_identity import login_candidates_by_phone
from bisheng.user.domain.schemas.password_identity import PasswordLoginIdentity
from bisheng.user.domain.services.user import UserService
from bisheng.user.platform_auth_runtime import get_platform_auth

_OAUTH_BASE = "https://biam.cggc.cn:1443/idp/oauth2"


class BiamConfigError(Exception):
    """The registered application is missing or the callback URI is invalid."""


class BiamUpstreamError(Exception):
    """BIAM rejected a request or supplied an unusable identity response."""


class BiamAccountError(Exception):
    """The verified phone does not identify exactly one local account."""


@dataclass(frozen=True)
class _BiamConfig:
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str

    @classmethod
    def load(cls) -> "_BiamConfig":
        client_id = os.getenv("BIAM_CLIENT_ID", "").strip()
        secret = os.getenv("BIAM_CLIENT_SECRET", "").strip()
        uri = os.getenv("BIAM_REDIRECT_URI", "").strip()
        try:
            callback = urlsplit(uri)
            local_http = callback.scheme == "http" and callback.hostname in {"127.0.0.1", "::1", "localhost"}
            valid = (
                (callback.scheme == "https" or local_http)
                and callback.hostname
                and callback.port != 0
                and callback.username is None
                and callback.password is None
                and callback.path == "/oauth2"
                and not any(c in uri for c in "?#\\")
                and not any(c.isspace() or ord(c) < 32 for c in uri)
            )
        except ValueError:
            valid = False
        if not (client_id and secret and valid):
            raise BiamConfigError()
        return cls(client_id, secret, uri)


async def _request_json(session: aiohttp.ClientSession, method: str, path: str, params: dict) -> dict:
    # BIAM requires query credentials. Never log the URL, response, or transport exception.
    try:
        async with session.request(method, f"{_OAUTH_BASE}/{path}", params=params, allow_redirects=False) as response:
            if response.status != 200:
                logger.warning("BIAM {} failed with HTTP {}", path, response.status)
                raise BiamUpstreamError()
            body = await response.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError):
        # Client exceptions can include the request URL and the entire provider response.
        logger.warning("BIAM {} transport or JSON decoding failed", path)
        raise BiamUpstreamError() from None
    if not isinstance(body, dict):
        logger.warning("BIAM {} returned an invalid response", path)
        raise BiamUpstreamError()
    errcode = body.get("errcode", 0)
    if errcode not in (0, "0"):
        value = str(errcode) if type(errcode) in (str, int) else ""
        safe_code = value if 1 <= len(value) <= 8 and value.isascii() and value.isdigit() else "unknown"
        logger.warning("BIAM {} failed with HTTP 200, errcode={}", path, safe_code)
        raise BiamUpstreamError()
    return body


class BiamLoginService:
    @staticmethod
    def configured() -> bool:
        try:
            _BiamConfig.load()
        except BiamConfigError:
            return False
        return True

    @staticmethod
    def secure_callback_cookie() -> bool:
        return urlsplit(_BiamConfig.load().redirect_uri).scheme == "https"

    @staticmethod
    def build_authorize_url(state: str) -> str:
        config = _BiamConfig.load()
        query = urlencode(
            {
                "redirect_uri": config.redirect_uri,
                "response_type": "code",
                "client_id": config.client_id,
                "state": state,
            }
        )
        return f"{_OAUTH_BASE}/authorize?{query}"

    @staticmethod
    async def verified_phone(code: str) -> str:
        config = _BiamConfig.load()
        if not code.strip():
            raise BiamUpstreamError()
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            grant = await _request_json(
                session,
                "POST",
                "getToken",
                {
                    "code": code,
                    "client_id": config.client_id,
                    "client_secret": config.client_secret,
                    "grant_type": "authorization_code",
                },
            )
            token = grant.get("access_token")
            if not isinstance(token, str) or not token.strip():
                raise BiamUpstreamError()
            member = await _request_json(
                session,
                "GET",
                "getUserInfo",
                {
                    "access_token": token,
                    "client_id": config.client_id,
                },
            )
        phone = complete_mobile(member.get("mobile"))
        login_name = member.get("loginName")
        if not isinstance(login_name, str) or not login_name.strip() or not phone:
            raise BiamUpstreamError()

        return phone

    @classmethod
    async def complete_login(cls, code: str, request: Request, response: Response) -> UnifiedResponseModel:
        phone = await cls.verified_phone(code)
        users = await login_candidates_by_phone(phone)
        # A database collation may equate additional characters; confirm the exact value.
        if len(users) != 1 or (users[0].phone_number or "").strip() != phone:
            raise BiamAccountError()
        user = users[0]
        if user.delete != 0:
            raise UserForbiddenError()
        identity = await UserService.complete_verified_login(request, user, method="biam", require_current_tenant=True)
        if not isinstance(identity, PasswordLoginIdentity):
            return identity

        # The browser exchanges this short-lived entry token at /auth/web-bootstrap.
        issued = await get_platform_auth(request).issue(
            identity.user.user_id, identity.tenant_id, "bisheng-web", pending=True
        )
        await UserService.record_login_success(request, identity, method="biam")
        response.set_cookie(
            "access_token_cookie",
            issued["access_token"],
            max_age=issued["expires_in"],
            path="/",
            secure=cls.secure_callback_cookie(),
            httponly=True,
            samesite="lax",
        )
        return resp_200()
