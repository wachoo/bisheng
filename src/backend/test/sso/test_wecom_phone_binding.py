"""Phone consent writes only an unambiguous, empty phone on the verified account."""

from contextlib import asynccontextmanager
from dataclasses import replace

import pytest
from sqlalchemy import text

from bisheng.org_sync.domain.models.org_sync import OrgSyncConfig
from bisheng.sso_sync.domain.repositories import wecom_phone_binding as repository
from bisheng.sso_sync.domain.services import wecom_phone_binding as mod
from bisheng.sso_sync.domain.services.wecom_login_state import WeComPhoneState
from bisheng.user.domain.models.user import User
from bisheng.user.domain.repositories import login_identity


@pytest.fixture
async def account(async_db_session, monkeypatch):
    await async_db_session.execute(text("INSERT INTO tenant(id,tenant_code,tenant_name) VALUES(1,'root','root')"))
    for column in ["disable_source VARCHAR(32)", "dsh_profile_version INTEGER NOT NULL DEFAULT 0"]:
        await async_db_session.execute(text(f"ALTER TABLE user ADD COLUMN {column}"))
    config = OrgSyncConfig(
        tenant_id=1, provider="wecom", config_name="test", auth_type="api_key", auth_config="fixture"
    )
    user = User(user_name="staff", external_id="staff", source="wecom", password="fixture")
    async_db_session.add_all([user, config])
    await async_db_session.flush()

    @asynccontextmanager
    async def session():
        yield async_db_session

    monkeypatch.setattr(repository, "get_async_db_session", session)
    monkeypatch.setattr(login_identity, "get_async_db_session", session)
    monkeypatch.setattr(repository, "decrypt_auth_config", lambda value: {"corpid": "ww", "agent_id": "7"})
    binding = WeComPhoneState("qr", "https://ui/", "https://api", user.user_id, "staff", config.id, "ww", "7")
    return user, binding


async def test_binding_is_idempotent_and_will_not_change_number(account):
    user, binding = account
    user.phone_number = "123****"
    assert await mod.bind_verified_phone(binding, "123456") == "done"
    assert await mod.bind_verified_phone(binding, "123456") == "done"
    assert await mod.bind_verified_phone(binding, "567890") == "conflict"
    assert user.phone_number == "123456"


async def test_directory_fills_empty_once_and_skips_conflicts(account, async_db_session):
    user, binding = account
    args = (user.user_id, "wecom", binding.userid)
    async_db_session.add(User(user_name="former", source="local", password="x", delete=1, phone_number="123456"))
    await async_db_session.flush()
    assert await login_identity.fill_directory_phone(*args, "123456") == "conflict"
    assert user.phone_number is None
    user.phone_number = "138****0000"
    assert await login_identity.fill_directory_phone(*args, "345678") == "done"
    assert await login_identity.fill_directory_phone(*args, "456789") == "already_bound"
    await async_db_session.refresh(user)
    assert user.phone_number == "345678"


async def test_phone_cannot_be_taken_from_a_disabled_account(account, async_db_session):
    user, binding = account
    async_db_session.add(
        User(user_name="former", source="wecom", external_id="other", password="x", delete=1, phone_number=" 123456 ")
    )
    await async_db_session.flush()
    assert await mod.bind_verified_phone(binding, "123456") == "conflict"
    assert user.phone_number is None


async def test_changed_app_and_disabled_account_reject_enrollment(account, async_db_session):
    user, binding = account
    assert await mod.bind_verified_phone(replace(binding, corpid="other"), "1234") == "unavailable"
    assert await mod.bind_verified_phone(replace(binding, userid="other"), "1234") == "mismatch"
    user.delete = 1
    await async_db_session.flush()
    assert await mod.bind_verified_phone(binding, "1234") == "mismatch"
    assert user.phone_number is None
