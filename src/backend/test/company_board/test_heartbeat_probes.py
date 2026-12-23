"""No DNS, secrets, running services or production data required."""

import asyncio
import json
import socket
from contextlib import asynccontextmanager
from datetime import datetime
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.company_board.domain.repositories import heartbeat_targets as repo
from bisheng.company_board.domain.services import heartbeat_network as network
from bisheng.company_board.domain.services import heartbeat_probes as probes
from bisheng.core.config.remote_dify import RemoteDifyConf
from bisheng.core.context.tenant import current_tenant_id


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    from bisheng.common.services.config_service import settings

    monkeypatch.setitem(settings.__dict__, "remote_dify", RemoteDifyConf())
    for suffix in ("ALLOWED_ORIGINS", "SERVICE_ORIGIN", "WORKFLOW_ORIGIN", "SHARED_SKILL_CACHE"):
        monkeypatch.delenv("BS_HEARTBEAT_" + suffix, raising=False)


def remote(address, release="released"):
    return probes._target(1, {"id": "app:1"}, {"webapp_url": address, "release_id": release})


def fake_dns(monkeypatch, *ips):
    resolver = AsyncMock(
        return_value=[
            (socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ips
        ]
    )
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolver)
    return resolver


async def test_bindings_use_current_release_only_and_keep_tenant_boundary(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")

    @asynccontextmanager
    async def session():
        async with AsyncSession(engine) as db:
            yield db

    monkeypatch.setattr(repo, "get_async_db_session", session)
    token = current_tenant_id.set(1)
    try:
        async with engine.begin() as db:
            for model in (repo.App, repo.RemoteDifyConfig, repo.RemoteDifyRelease, repo.RuntimeRoute):
                await db.run_sync(model.__table__.create)
        async with session() as db:
            for number in (1, 2):
                key = str(number)
                db.add(
                    repo.App(
                        id=key,
                        tenant_id=number,
                        state="online",
                        name="Name",
                        slug=key,
                        owner_user_id=1,
                        app_kind="remote_dify",
                    )
                )
                db.add(
                    repo.RemoteDifyConfig(
                        app_id=key,
                        tenant_id=number,
                        draft_url="https://draft.test",
                        current_release_id=key,
                        staged_release_id="new" + key,
                    )
                )
                for release in (key, "new" + key):
                    db.add(
                        repo.RemoteDifyRelease(
                            id=release,
                            tenant_id=number,
                            app_id=key,
                            owner_user_id=1,
                            applicant_user_id=1,
                            kind="direct",
                            version_no=1 if release == key else 2,
                            webapp_url=f"https://publish.test/chat/{release}",
                            outcome="activated",
                        )
                    )
            await db.commit()
        records = await repo.read_bindings(1, {"app:1", "app:2"})
        assert list(records) == ["app:1"]
        assert records["app:1"]["webapp_url"] == "https://publish.test/chat/1"
    finally:
        current_tenant_id.reset(token)
        await engine.dispose()


async def test_catalogue_filters_and_reuse(monkeypatch):
    dt = datetime(2026, 1, 1, 12)
    assets = [
        {"id": "assistant:1"},
        {"id": "assistant:workbench-dept-2", "workbench_department": True},
        {"id": "flow:1"},
        {"id": "knowledge:1"},
        {"id": "knowledge:2"},
    ]
    bindings = {
        "assistant:1": {"update_time": dt, "runtime_driver": "workstation"},
        "flow:1": {"update_time": dt},
        "knowledge:1": {"update_time": dt, "index_name": None, "collection_name": None},
    }
    monkeypatch.setattr(probes, "read_bindings", AsyncMock(return_value=bindings))
    results = await probes.resolve_targets(1, assets)
    assert len({results[item["id"]].fingerprint for item in assets[:3]}) == 1
    assert results["assistant:1"].effective_since == datetime(2026, 1, 1, 4)
    assert (await probes.probe(results["knowledge:1"])).reachable is True
    assert (await probes.probe(results["knowledge:2"])).reachable is None
    monkeypatch.setenv("BS_HEARTBEAT_WORKFLOW_ORIGIN", "http://workflow:7860")
    separate = await probes.resolve_targets(1, assets)
    assert separate["flow:1"].fingerprint != results["flow:1"].fingerprint
    assert (await probes.resolve_targets(2, assets))["assistant:1"].fingerprint != results["assistant:1"].fingerprint


def test_identity_preserves_query_and_ignores_spa_fragment():
    target = remote("https://example.org/a?q=123#/a")
    assert target.payload == ("https://example.org/a?q=123",)
    assert "q=123" not in repr(target)
    assert remote("https://example.org/a?q=123#/b").fingerprint == target.fingerprint
    assert remote("https://example.org/a?q=124").fingerprint != target.fingerprint
    assert remote("https://example.org/a?q=123", "new").generation != target.generation
    assert remote("https://example.org/?token=123").method == "unknown"


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "169.254.169.254",
        "::1",
        "::ffff:127.0.0.1",
        "fd00:ec2::254",
        "224.0.0.1",
        "0.0.0.0",
        "100.100.100.200",
        "168.63.129.16",
        "64:ff9b::7f00:1",
    ],
)
async def test_mixed_dns_rejected_even_with_allowlist(monkeypatch, address):
    monkeypatch.setenv("BS_HEARTBEAT_ALLOWED_ORIGINS", "https://example.org")
    fake_dns(monkeypatch, "1.1.1.1", address)
    blocked = await probes.probe(remote("https://example.org/chat/x"))
    assert blocked.reachable is None and blocked.reason == "not_allowed"


async def test_private_is_explicit_and_tcp_only(monkeypatch):
    fake_dns(monkeypatch, "10.2.0.5")
    target = probes._target(
        1,
        {"id": "tool:1"},
        {"is_preset": 0, "tool_key": "post-item", "server_host": "https://intranet:9443/create", "type": 4},
    )
    assert (await probes.probe(target)).reason == "not_allowed"
    monkeypatch.setenv("BS_HEARTBEAT_ALLOWED_ORIGINS", "https://intranet:9443")
    writer = Mock()
    connection = AsyncMock(return_value=(None, writer))
    monkeypatch.setattr(asyncio, "open_connection", connection)
    assert (await probes.probe(target)).reachable is True
    assert connection.await_args.args == ("10.2.0.5", 9443)
    assert connection.await_args.kwargs["server_hostname"] == "intranet"
    writer.write.assert_not_called()
    writer.close.assert_called_once()


@pytest.mark.parametrize(
    "method,url",
    [
        ("POST", "https://example.org/submit"),
        ("GET", "https://example.org/health"),
        ("HEAD", "https://example.org//admin/users"),
        ("HEAD", "https://example.org:2375/version"),
    ],
)
async def test_untrusted_method_or_admin_endpoint_never_resolves(monkeypatch, method, url):
    monkeypatch.setenv("BS_HEARTBEAT_ALLOWED_ORIGINS", "https://example.org https://example.org:2375")
    resolver = fake_dns(monkeypatch, "1.1.1.1")
    with pytest.raises(network.DestinationDenied):
        await network.check_network(method, url)
    resolver.assert_not_awaited()


@pytest.mark.parametrize("status", [200, 302, 401, 403, 404, 405, 503])
async def test_web_head_with_no_redirect_and_pinned_destination(monkeypatch, status):
    resolver = fake_dns(monkeypatch, "1.1.1.1")
    calls = []

    @asynccontextmanager
    async def request(self, method, url, **kwargs):
        assert method == "HEAD" and kwargs["allow_redirects"] is False and kwargs["proxy"] is None
        assert kwargs["headers"] == {"Accept-Encoding": "identity"} and not self.trust_env
        assert isinstance(self.cookie_jar, network.aiohttp.DummyCookieJar)
        assert self.connector._resolver.ips == ("1.1.1.1",)
        calls.append(url)
        yield Mock(status=status)

    monkeypatch.setattr(network.aiohttp.ClientSession, "request", request)
    result = await probes.probe(remote("https://example.org/chat/demo#/id"))
    assert result.reachable and result.http_status == status
    assert calls == ["https://example.org/chat/demo"]
    resolver.assert_awaited_once()


@pytest.mark.parametrize(
    "status,body,expected",
    [
        (200, b'{"status":"OK"}', True),
        (200, b'{"status":"error"}', False),
        (503, b"", False),
        (401, b"", None),
        (302, b"", None),
        (200, b"login", None),
    ],
)
async def test_service_probes_require_explicit_status(monkeypatch, status, body, expected):
    fake_dns(monkeypatch, "172.18.0.3")

    async def chunks(_):
        yield body

    @asynccontextmanager
    async def request(self, method, url, **kwargs):
        assert method == "GET" and url == "http://backend:7860/health"
        yield Mock(status=status, content_type="application/json", content=Mock(iter_chunked=chunks))

    monkeypatch.setattr(network.aiohttp.ClientSession, "request", request)
    result = await probes.probe(probes._target(1, {"id": "assistant:1"}, {"runtime_driver": "legacy"}))
    assert result.reachable is expected
    assert (await probes.probe(remote("http://backend:7860/health"))).reason == "not_allowed"


@pytest.mark.parametrize("error,reason", [(TimeoutError(), "timeout"), (ConnectionRefusedError(), "connection_failed")])
async def test_definite_failures(monkeypatch, error, reason):
    monkeypatch.setattr(probes, "check_network", AsyncMock(side_effect=error))
    result = await probes.probe(remote("https://example.org/chat/demo"))
    assert result.reachable is False and result.reason == reason


async def test_registered_and_mcp(monkeypatch):
    def target(tool_id, key, **values):
        return probes._target(1, {"id": f"tool:{tool_id}"}, {"tool_key": key, "type": 1, **values})

    monkeypatch.setattr(probes, "_registered", lambda key: key == "calculator")
    preset = {"is_preset": 1, "tool_extra": None, "group_extra": None}
    assert (await probes.probe(target(1, "calculator", **preset))).reachable
    assert (await probes.probe(target(2, "other", **preset))).reachable is None
    for transport in ("sse", "streamable", "stdio"):
        args = {
            "is_preset": 2,
            "mcp": json.dumps(
                {
                    "mcpServers": {
                        "server": {
                            "type": transport,
                            "url": "https://mcp.test/events",
                            "headers": {"Authorization": "secret"},
                        }
                    }
                }
            ),
        }
        first = target(3, "a", **args)
        if transport == "stdio":
            assert (await probes.probe(first)).reason == "unsupported_transport"
        else:
            assert first.method == "CONNECT" and first.payload == ("https://mcp.test/events",)
            assert first.fingerprint == target(4, "b", **args).fingerprint


async def test_skill_owner_cache_and_storage(monkeypatch, tmp_path):
    from bisheng.linsight.domain.services.skill_store import SkillStore, bisheng_settings

    digest = "a" * 64
    path = f"linsight/personal-skills/1/9/report/{digest}.zip"
    row = {"owner_user_id": 9, "name": "report", "content_hash": digest, "object_path": path}
    store = Mock(bucket="skills")
    store.object_exists_sync.return_value = False
    monkeypatch.setattr(SkillStore, "minio", store)
    monkeypatch.setattr(type(bisheng_settings), "get_linsight_conf", lambda _: Mock(skills_cache_dir=tmp_path))
    cached = tmp_path / "personal" / "1" / "9" / "report" / digest / "SKILL.md"
    cached.parent.mkdir(parents=True)
    cached.write_text("test skill", encoding="utf8")
    target = probes._target(1, {"id": "skill:1"}, row)
    assert (await probes.probe(target)).reason == "missing_resource"
    store.object_exists_sync.assert_called_once_with(bucket_name="skills", object_name=path)
    monkeypatch.setenv("BS_HEARTBEAT_SHARED_SKILL_CACHE", "true")
    assert (await probes.probe(target)).reachable
    different = probes._target(1, {"id": "skill:1"}, {**row, "owner_user_id": 8})
    assert (await probes.probe(different)).reason == "missing_resource"


async def test_active_runtime_and_preview_are_never_interchanged(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")

    @asynccontextmanager
    async def session():
        async with AsyncSession(engine) as db:
            yield db

    monkeypatch.setattr(repo, "get_async_db_session", session)
    token = current_tenant_id.set(1)
    try:
        async with engine.begin() as db:
            for model in (repo.App, repo.RemoteDifyConfig, repo.RemoteDifyRelease, repo.RuntimeRoute):
                await db.run_sync(model.__table__.create)
        async with session() as db:
            db.add(
                repo.App(
                    id="live",
                    tenant_id=1,
                    state="online",
                    name="Example",
                    slug="slug",
                    owner_user_id=1,
                    app_kind="hosted",
                    current_version_id="v1",
                )
            )
            for key, port in (("app:live", 8080), ("preview:live", 8081)):
                db.add(
                    repo.RuntimeRoute(
                        tenant_id=1,
                        app_id="live",
                        route_key=key,
                        version_id="v1",
                        node_id="n",
                        exec_ref="app",
                        generation=1,
                        owner_epoch=2,
                        status="serving",
                        target={"host": "10.0.0.5", "port": port},
                    )
                )
            await db.commit()
        targets = await probes.resolve_targets(1, [{"id": "app:live"}])
        target = targets["app:live"]
        assert target.payload == ("http://10.0.0.5:8080",)
        assert target.method == "CONNECT" and target.scope == "instance"
    finally:
        current_tenant_id.reset(token)
        await engine.dispose()


async def test_actual_registry_never_constructs_a_tool():
    assert probes._registered("calculator")
    assert probes._registered("bisheng_knowledge_search")
    assert not probes._registered("not_registered_1")


async def test_actual_head_preserves_host_path_and_refuses_redirect(monkeypatch):
    received = []

    async def serve(reader, writer):
        received.append(await reader.readuntil(b"\r\n\r\n"))
        writer.write(b"HTTP/1.1 302 Found\r\nLocation: /other\r\nConnection: close\r\n\r\n")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        # Isolate the real transport from external DNS and route only to this ephemeral fixture.
        monkeypatch.setattr(network, "_addresses", AsyncMock(return_value=("127.0.0.1",)))
        result = await probes.probe(remote(f"http://service.invalid:{port}/chat/demo?a=b#method"))
        assert result.reachable is True and result.http_status == 302
        assert len(received) == 1 and received[0].startswith(b"HEAD /chat/demo?a=b HTTP/1.1\r\n")
        assert f"Host: service.invalid:{port}\r\n".encode() in received[0]
        assert b"cookie:" not in received[0].lower() and b"authorization:" not in received[0].lower()


async def test_inventory_source_queries_omit_deleted_and_disabled_resources(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")

    @asynccontextmanager
    async def session():
        async with AsyncSession(engine) as db:
            yield db

    monkeypatch.setattr(repo, "get_async_db_session", session)
    token = current_tenant_id.set(1)
    try:
        async with engine.begin() as db:
            for model in (
                repo.Assistant,
                repo.Flow,
                repo.Knowledge,
                repo.LinsightSkill,
                repo.GptsTools,
                repo.GptsToolsType,
            ):
                await db.run_sync(model.__table__.create)
        async with session() as db:
            db.add_all(
                [
                    repo.Assistant(id="a", tenant_id=1, name="Assistant", status=repo.AssistantStatus.ONLINE.value),
                    repo.Flow(
                        id="f",
                        tenant_id=1,
                        name="Flow",
                        flow_type=repo.FlowType.WORKFLOW.value,
                        status=repo.FlowStatus.ONLINE.value,
                        creation_state="READY",
                    ),
                    repo.Knowledge(id=1, tenant_id=1, name="QA", type=1),
                    repo.Knowledge(id=2, tenant_id=1, name="Space", type=3, state=repo.KnowledgeState.COPYING.value),
                    repo.LinsightSkill(
                        id=1,
                        tenant_id=1,
                        name="example",
                        description="private",
                        object_path="path",
                        owner_user_id=3,
                        enabled=False,
                    ),
                    repo.GptsToolsType(
                        id=1, tenant_id=1, name="API", server_host="https://example.org", api_key="ignored"
                    ),
                    repo.GptsTools(id=1, tenant_id=1, type=1, name="API", tool_key="tool"),
                    repo.GptsToolsType(id=2, tenant_id=1, name="Deleted", is_delete=1),
                    repo.GptsTools(id=2, tenant_id=1, type=2, name="Old", tool_key="old"),
                ]
            )
            await db.commit()
        keys = {"assistant:a", "flow:f", "knowledge:1", "knowledge:2", "skill:1", "tool:1", "tool:2"}
        records = await repo.read_bindings(1, keys)
        assert set(records) == {"assistant:a", "flow:f", "knowledge:1", "tool:1"}
        assert records["tool:1"]["server_host"] == "https://example.org"
        assert "api_key" not in records["tool:1"]
    finally:
        current_tenant_id.reset(token)
        await engine.dispose()
