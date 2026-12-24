from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from bisheng.api.v1 import endpoints
from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.errcode.server import CommercialFeaturesConflictError, SystemConfigInvalidError
from bisheng.common.models.config import Config
from bisheng.common.services import commercial_features as features
from bisheng.common.services.config_service import ConfigService
from bisheng.database.models.audit_log import AuditLog
from bisheng.sensitive_word.api.endpoints import policies
from bisheng.sensitive_word.domain.models.sensitive_word_policy import SensitiveWordPolicyDao
from bisheng.sensitive_word.domain.services.sensitive_word_policy_service import SensitiveWordPolicyService
from bisheng.sensitive_word.domain.services.stream_scanner import StreamContentSafetyScanner
from bisheng.sso_sync.domain.services.wecom_login_service import WeComLoginService

USER = SimpleNamespace(user_id=21, user_name="e2e-commercial-admin", is_global_super=True)
URL = "/settings/commercial-features"


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for table in (Config, AuditLog):
        table.__table__.create(engine)
    monkeypatch.setattr(features, "get_sync_db_session", lambda: Session(engine))
    monkeypatch.setattr(features, "stamp_audit_logs", lambda rows: None)
    monkeypatch.delenv("BISHENG_WORKBENCH_CONTENT_SAFETY", raising=False)
    monkeypatch.setenv("BISHENG_PRO", "true")
    monkeypatch.setenv("BISHENG_DASHBOARD_PRO", "true")
    yield engine
    engine.dispose()


def test_persist_and_audit(db, monkeypatch):
    assert features.read()["enabled"] == {"controls": False, "dashboard": True}
    result = features.save(USER, {"revision": 0, "controls": True})
    assert result == features.read()
    assert result["enabled"] == {"controls": True, "dashboard": True}
    with pytest.raises(CommercialFeaturesConflictError):
        features.save(USER, {"revision": 0, "dashboard": False})
    monkeypatch.setenv("BISHENG_DASHBOARD_PRO", "false")
    assert not features.read()["enabled"]["dashboard"]
    with pytest.raises(SystemConfigInvalidError):
        features.save(USER, {"revision": 1, "controls": True, "dashboard": True})
    monkeypatch.setenv("BISHENG_DASHBOARD_PRO", "true")
    assert result == features.read()
    with Session(db) as session:
        notes = session.exec(select(AuditLog.note)).all()
        assert len(notes) == 3
        assert any("controls" in note and "true" in note and "false" in note for note in notes)


@pytest.mark.parametrize(
    "bad", [{"controls": "false"}, {"controls": None}, {"pro": True}, {}, {"revision": True, "controls": False}]
)
def test_strict_input(db, bad):
    with pytest.raises(SystemConfigInvalidError):
        features.save(USER, {"revision": 0, **bad})
    assert features.read()["revision"] == 0


def test_audit_failure_rolls_back(db):
    def fail(*args):
        raise RuntimeError("audit unavailable")

    event.listen(AuditLog, "before_insert", fail)
    try:
        with pytest.raises(RuntimeError):
            features.save(USER, {"revision": 0, "dashboard": False})
        assert features.read()["revision"] == 0
    finally:
        event.remove(AuditLog, "before_insert", fail)


def test_existing_preference_can_change_twice_within_one_second(db):
    features.save(USER, {"revision": 0, "controls": False})
    features.save(USER, {"revision": 1, "controls": True, "dashboard": False})
    assert features.read()["revision"] == 2
    assert features.runtime() == {"commercial_controls": True, "workbench_controls": True, "dashboard_pro": False}


def test_invalid_record_never_enables_features(db):
    with Session(db) as session:
        session.add(Config(key=features.KEY, value="{}"))
        session.commit()
    assert not any(features.runtime().values())


def test_platform_routes(db):
    app = FastAPI()
    app.include_router(endpoints.router)
    app.dependency_overrides[UserPayload.get_login_user] = lambda: USER
    with TestClient(app) as client:
        assert client.get(URL).json()["data"]["revision"] == 0
        result = client.put(URL, json={"revision": 0, "dashboard": False}).json()
        assert result["status_code"] == 200
        assert client.get(URL).json()["data"] == result["data"]
        state = client.get("/env/commercial-features")
        assert state.json()["data"] == {
            "commercial_controls": False,
            "workbench_controls": False,
            "dashboard_pro": False,
        }
        assert "no-store" in state.headers["cache-control"]
        app.dependency_overrides[UserPayload.get_login_user] = lambda: SimpleNamespace(
            user_id=22, user_name="child", is_global_super=False
        )
        assert client.get(URL).status_code == 403
        assert client.put(URL, json={"revision": 1, "dashboard": True}).status_code == 403
        assert features.read()["revision"] == 1


@pytest.mark.parametrize("gateway,local", [(False, False), (False, True), (True, False), (True, True)])
def test_deployment_matrix_and_independent_defaults(db, monkeypatch, gateway, local):
    monkeypatch.setenv("BISHENG_PRO", str(gateway).lower())
    monkeypatch.setenv("BISHENG_WORKBENCH_CONTENT_SAFETY", str(local).lower())
    details = features.save(USER, {"revision": 0, "dashboard": False})
    assert details["gateway_supported"] is gateway
    assert details["supported"]["controls"] is (gateway or local)
    assert not any(features.runtime().values())
    if not gateway and not local:
        with pytest.raises(SystemConfigInvalidError):
            features.save(USER, {"revision": 1, "controls": True})
        return
    features.save(USER, {"revision": 1, "controls": True})
    assert features.runtime() == {"commercial_controls": gateway, "workbench_controls": True, "dashboard_pro": False}
    monkeypatch.setenv("BISHENG_PRO", "false")
    monkeypatch.setenv("BISHENG_WORKBENCH_CONTENT_SAFETY", "false")
    assert not any(features.runtime().values())
    monkeypatch.setenv("BISHENG_WORKBENCH_CONTENT_SAFETY", "true")
    assert features.runtime()["workbench_controls"] and not features.runtime()["commercial_controls"]


def test_local_policy_access_and_execution_are_independent(db, monkeypatch):
    monkeypatch.setenv("BISHENG_PRO", "false")
    monkeypatch.setenv("BISHENG_WORKBENCH_CONTENT_SAFETY", "true")
    app = FastAPI()
    app.include_router(policies.router)
    app.dependency_overrides[UserPayload.get_tenant_admin_user] = lambda: USER
    policy = Mock()
    policy.model_dump.return_value = {"enabled": True}
    read = AsyncMock(return_value=policy)
    write = AsyncMock(return_value=policy)
    monkeypatch.setattr(SensitiveWordPolicyService, "aget_policy", read)
    monkeypatch.setattr(SensitiveWordPolicyService, "aupsert_policy", write)
    active = SimpleNamespace(
        enabled=True, words_types=["custom"], custom_words="e2e-f032-check", auto_reply="blocked", extra_config={}
    )
    monkeypatch.setattr(SensitiveWordPolicyDao, "get_policy", lambda **kw: active if kw["tenant_id"] == 1 else None)
    path = "/sensitive-word-policies/workbench_chat"
    with TestClient(app) as client:
        assert client.get(path).status_code == 403
        read.assert_not_awaited()
        features.save(USER, {"revision": 0, "controls": True})
        write.assert_not_awaited()
        assert client.get(path).json()["data"]["enabled"]
        assert client.put(path, json={}).json()["status_code"] == 200
        features.save(USER, {"revision": 1, "controls": False})
        assert client.put(path, json={}).status_code == 403
        write.assert_awaited_once()
        assert SensitiveWordPolicyService.is_workbench_content_safety_active(1)
        assert SensitiveWordPolicyService.evaluate_workbench_user_text(1, "e2e-f032-check").auto_reply == "blocked"
        assert SensitiveWordPolicyService.evaluate_workbench_user_text(2, "e2e-f032-check") is None
        scanner = StreamContentSafetyScanner(1)
        scanner.feed("e2e-f032-")
        scanner.feed("check")
        assert scanner.finish().auto_reply == "blocked"
        assert client.get("/sensitive-word-policies/channel_article").status_code == 200
        assert client.put("/sensitive-word-policies/knowledge_space_file_parse", json={}).status_code == 200


async def test_local_switch_keeps_independent_wecom_login(db, monkeypatch):
    monkeypatch.setenv("BISHENG_PRO", "false")
    monkeypatch.setenv("BISHENG_WORKBENCH_CONTENT_SAFETY", "true")
    monkeypatch.setattr(ConfigService, "get_all_config", lambda self: {})
    monkeypatch.setattr(WeComLoginService, "_load_config", AsyncMock())
    for revision, enabled in enumerate((True, False)):
        features.save(USER, {"revision": revision, "controls": enabled})
        assert (await WeComLoginService.availability("Mozilla/5.0 wxwork/4.1"))["mode"] == "silent"
        assert (await WeComLoginService.availability("Mozilla/5.0 Chrome/120"))["mode"] == "qr"
