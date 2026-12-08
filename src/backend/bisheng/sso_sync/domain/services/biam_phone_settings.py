"""One-time BIAM proof for a phone change by the currently signed-in account."""

import hashlib
import hmac
import json
import re
import secrets
from dataclasses import asdict, dataclass

from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select

from bisheng.core.cache.redis_manager import get_redis_client
from bisheng.core.context.tenant import bypass_tenant_filter
from bisheng.core.database import get_async_db_session
from bisheng.database.models.tenant import Tenant
from bisheng.sso_sync.domain.services.biam_login_service import BiamUpstreamError
from bisheng.sso_sync.domain.services.biam_login_state import STATE_TTL_SECONDS
from bisheng.user.domain.models.user import User
from bisheng.user.domain.repositories.login_identity import lock_phone_claims, save_unique_phone

STATE_PREFIX = "phone_"
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_CONSUME = "local v = redis.call('GET',KEYS[1]); if v then redis.call('DEL',KEYS[1]) end; return v"


def _digest(nonce: str, value: str) -> str:
    return hmac.new(nonce.encode(), value.encode(), hashlib.sha256).hexdigest()


def _key(state: str, nonce: str) -> str:
    return "biam_sso:phone:" + _digest(nonce, state)


@dataclass(frozen=True)
class PhoneChange:
    user_id: int
    token_version: int
    session_digest: str
    expected_digest: str
    previous_digest: str

    def matches_session(self, nonce: str, token: str) -> bool:
        return bool(token) and hmac.compare_digest(self.session_digest, _digest(nonce, token))

    def matches_phone(self, nonce: str, phone: str) -> bool:
        return hmac.compare_digest(self.expected_digest, _digest(nonce, phone))


async def start_change(user: User, requested_phone: str, session_token: str) -> tuple[str, str]:
    state = STATE_PREFIX + secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    change = PhoneChange(
        user.user_id,
        user.token_version,
        _digest(nonce, session_token),
        _digest(nonce, requested_phone),
        _digest(nonce, (user.phone_number or "").strip()),
    )
    conn = (await get_redis_client()).async_connection
    await conn.set(_key(state, nonce), json.dumps(asdict(change)), ex=STATE_TTL_SECONDS)
    return state, nonce


async def consume_change(state: str, nonce: str) -> PhoneChange | None:
    if (
        not state.startswith(STATE_PREFIX)
        or not _TOKEN.fullmatch(state[len(STATE_PREFIX) :])
        or not _TOKEN.fullmatch(nonce)
    ):
        return None
    conn = (await get_redis_client()).async_connection
    raw = await conn.eval(_CONSUME, 1, _key(state, nonce))
    if not raw:
        return None
    try:
        return PhoneChange(**json.loads(raw))
    except (TypeError, ValueError):
        return None


async def save_change(change: PhoneChange, nonce: str, phone: str, tenant_id: int) -> str:
    if not change.matches_phone(nonce, phone):
        return "mismatch"
    with bypass_tenant_filter():
        async with get_async_db_session() as session:
            try:
                if not await lock_phone_claims(session):
                    return "unavailable"
                status = await session.exec(select(Tenant.status).where(Tenant.id == tenant_id).with_for_update())
                if status.first() != "active":
                    return "session"
                rows = await session.exec(select(User).where(User.user_id == change.user_id).with_for_update())
                user = rows.first()
                if not user or user.delete or user.token_version != change.token_version:
                    return "session"
                if not hmac.compare_digest(change.previous_digest, _digest(nonce, (user.phone_number or "").strip())):
                    return "changed"
                result = await save_unique_phone(session, user, phone)
                return "updated" if result == "done" else result
            except SQLAlchemyError:
                raise BiamUpstreamError() from None
