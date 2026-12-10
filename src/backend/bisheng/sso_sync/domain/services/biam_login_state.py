"""One-time BIAM authorization bound to the browser that started it."""

import hashlib
import re
import secrets

from bisheng.core.cache.redis_manager import get_redis_client

STATE_TTL_SECONDS = 300
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")


def _key(state: str, browser_nonce: str) -> str:
    digest = hashlib.sha256(f"{state}:{browser_nonce}".encode("ascii")).hexdigest()
    return f"biam_sso:state:{digest}"


async def issue_state() -> tuple[str, str]:
    state = secrets.token_urlsafe(32)
    browser_nonce = secrets.token_urlsafe(32)
    redis = await get_redis_client()
    await redis.async_connection.set(_key(state, browser_nonce), "1", ex=STATE_TTL_SECONDS)
    return state, browser_nonce


async def consume_state(state: str, browser_nonce: str) -> bool:
    if not _TOKEN_PATTERN.fullmatch(state) or not _TOKEN_PATTERN.fullmatch(browser_nonce):
        return False
    redis = await get_redis_client()
    # DEL returns 1 to exactly one caller, including across API replicas.
    return bool(await redis.async_connection.delete(_key(state, browser_nonce)))
