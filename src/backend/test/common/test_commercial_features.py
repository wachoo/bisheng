from types import SimpleNamespace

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
from bisheng.database.models.audit_log import AuditLog

USER = SimpleNamespace(user_id=21, user_name="e2e-commercial-admin", is_global_super=True)
URL = "/settings/commercial-features"


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for table in (Config, AuditLog):
        table.__table__.create(engine)
    monkeypatch.setattr(features, "get_sync_db_session", lambda: Session(engine))
    monkeypatch.setattr(features, "stamp_audit_logs", lambda rows: None)
    monkeypatch.setenv("BISHENG_PRO", "true")
    monkeypatch.setenv("BISHENG_DASHBOARD_PRO", "true")
    yield engine
    engine.dispose()


def test_persist_and_audit(db, monkeypatch):
    assert features.read()["enabled"] == {"controls": True, "dashboard": True}
    result = features.save(USER, {"revision": 0, "controls": False})
    assert result == features.read()
    assert result["enabled"] == {"controls": False, "dashboard": True}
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
    assert features.runtime() == {"commercial_controls": True, "dashboard_pro": False}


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
        assert state.json()["data"] == {"commercial_controls": True, "dashboard_pro": False}
        assert "no-store" in state.headers["cache-control"]
        app.dependency_overrides[UserPayload.get_login_user] = lambda: SimpleNamespace(
            user_id=22, user_name="child", is_global_super=False
        )
        assert client.get(URL).status_code == 403
        assert client.put(URL, json={"revision": 1, "dashboard": True}).status_code == 403
        assert features.read()["revision"] == 1
