import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from bisheng.api.v1 import endpoints
from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.errcode.http_error import UnAuthorizedError
from bisheng.common.errcode.server import SystemConfigInvalidError
from bisheng.common.models.config import Config
from bisheng.common.services import platform_release_note as notes
from bisheng.database.models.audit_log import AuditLog

ADMIN = SimpleNamespace(user_id=1, user_name="admin", is_global_super=True, is_admin=lambda: True)
URL = "/settings/platform-release-note"


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for table in (Config, AuditLog):
        table.__table__.create(engine)
    monkeypatch.setattr(notes, "get_sync_db_session", lambda: Session(engine))
    monkeypatch.setattr(notes, "stamp_audit_logs", lambda rows: None)
    yield engine
    engine.dispose()


def test_defaults_to_current_version_and_hides_unpublished_note(db):
    details = notes.read()
    assert details["current_version"]
    assert details["active_version"] is None
    assert details["notes"] == []
    assert details["revision"] == 0
    assert notes.runtime() is None


def test_keeps_version_history_and_only_publishes_the_selected_version(db):
    draft = notes.save(ADMIN, {"version": "3.1.3", "title": "更新", "content": "第一行", "published": False})
    assert draft["active_version"] is None and draft["revision"] == 0
    assert notes.runtime() is None

    published = notes.save(ADMIN, {"version": "3.1.3", "title": "更新", "content": "第一行", "published": True})
    assert published["active_version"] == "3.1.3" and published["revision"] == 1
    assert published["published_at"]
    assert notes.runtime() == {
        "revision": 1,
        "version": "3.1.3",
        "title": "更新",
        "content": "第一行",
        "published_at": published["published_at"],
    }

    older = notes.save(ADMIN, {"version": "3.1.2", "title": "旧版", "content": "旧内容", "published": False})
    assert [note["version"] for note in older["notes"]] == ["3.1.2", "3.1.3"]
    assert older["revision"] == 1 and notes.runtime()["version"] == "3.1.3"

    switched = notes.save(ADMIN, {"version": "3.1.2", "title": "旧版", "content": "旧内容", "published": True})
    assert switched["active_version"] == "3.1.2" and switched["revision"] == 2
    assert notes.runtime()["content"] == "旧内容"

    pending = notes.save(ADMIN, {"version": "3.1.2", "title": "旧版", "content": "修改内容", "published": False})
    assert pending["revision"] == 2
    assert notes.runtime()["content"] == "旧内容"
    assert pending["notes"][0]["pending"] is True

    republished = notes.save(ADMIN, {"version": "3.1.2", "title": "旧版", "content": "修改内容", "published": True})
    assert republished["revision"] == 3
    assert notes.runtime()["content"] == "修改内容"
    assert republished["notes"][0]["pending"] is False

    switched_back = notes.save(ADMIN, {"version": "3.1.3", "title": "更新", "content": "第一行", "published": True})
    assert switched_back["active_version"] == "3.1.3" and switched_back["revision"] == 4
    assert notes.runtime()["version"] == "3.1.3"

    with Session(db) as session:
        assert len(session.exec(select(AuditLog)).all()) == 7


def test_migrates_legacy_single_note_record(db):
    legacy = {
        "revision": 2,
        "version": "3.1.1",
        "title": "旧格式",
        "content": "旧内容",
        "published": True,
        "published_at": "2026-12-24T08:00:00+00:00",
    }
    with Session(db) as session:
        session.add(Config(key=notes.KEY, value=json.dumps(legacy)))
        session.commit()

    details = notes.read()
    assert details["revision"] == 2
    assert details["active_version"] == "3.1.1"
    assert details["published_at"] == legacy["published_at"]
    assert [note["version"] for note in details["notes"]] == ["3.1.1"]
    assert details["notes"][0]["active"] is True
    assert notes.runtime() == {
        "revision": 2,
        "version": "3.1.1",
        "title": "旧格式",
        "content": "旧内容",
        "published_at": legacy["published_at"],
    }


@pytest.mark.parametrize(
    "payload",
    [
        {"version": "", "content": "x", "published": False},
        {"version": "3.1.0", "content": "", "published": True},
        {"version": "3.1.0", "content": "x", "published": "true"},
        {"version": "3.1.0", "content": "x", "published": False, "extra": 1},
        {"version": "3.1.0", "title": "x" * 121, "content": "x", "published": False},
        {"version": "3.1.0", "content": "x" * 20001, "published": False},
        {"version": "3.1.0", "content": "x"},
    ],
)
def test_invalid_payload_is_rejected(db, payload):
    with pytest.raises(SystemConfigInvalidError):
        notes.save(ADMIN, payload)
    assert notes.read()["revision"] == 0


def test_non_admin_cannot_save(db):
    user = SimpleNamespace(user_id=2, user_name="user", is_global_super=False, is_admin=lambda: False)
    with pytest.raises(UnAuthorizedError):
        notes.save(user, {"version": "3.1.0", "content": "x", "published": True})


def test_admin_routes_round_trip(db):
    from bisheng.api.router import router as api_router
    from bisheng.common.request_scope import RequestScope

    scopes = {
        route.endpoint: getattr(route.endpoint, "__bisheng_request_scope__", None)
        for route in api_router.routes
        if route.path == "/api/v1/settings/platform-release-note"
    }
    assert scopes == {
        endpoints.get_platform_release_note: RequestScope.PLATFORM,
        endpoints.save_platform_release_note: RequestScope.PLATFORM,
    }
    app = FastAPI()
    app.include_router(endpoints.router)
    app.dependency_overrides[UserPayload.get_admin_user] = lambda: ADMIN
    with TestClient(app) as client:
        initial = client.get(URL)
        assert initial.status_code == 200
        assert initial.json()["data"]["active_version"] is None
        saved = client.put(URL, json={"version": "3.1.0", "title": "平台更新", "content": "内容", "published": True})
        assert saved.status_code == 200
        data = saved.json()["data"]
        assert data["revision"] == 1
        assert data["active_version"] == "3.1.0"
        assert data["notes"][0]["version"] == "3.1.0"
        assert client.get(URL).json()["data"] == data
        assert client.get("/env/commercial-features").status_code == 200
