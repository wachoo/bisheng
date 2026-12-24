"""Read-only heartbeat adapters. No launch, inference, search or tool invocation."""

import asyncio
import ipaddress
import json
import os
import re
import socket
import ssl
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from time import monotonic

import aiohttp
from loguru import logger
from minio.error import S3Error
from urllib3.exceptions import HTTPError

from bisheng.app_runtime.application.remote_dify import validate_remote_dify_url
from bisheng.common.errcode.app_factory import RemoteDifyInvalidUrlError
from bisheng.company_board.domain.repositories.heartbeat_targets import read_bindings
from bisheng.company_board.domain.services.heartbeat_network import check_network, service_origin
from bisheng.mcp_manage.constant import McpClientType
from bisheng.mcp_manage.manager import ClientManager
from bisheng.tool.domain.const import ToolPresetType
from bisheng_langchain.utils.egress_policy import DestinationDenied, parse_destination


@dataclass(frozen=True)
class Target:
    generation: str
    fingerprint: str
    scope: str
    effective_since: datetime | None = None
    host: str = field(default="", repr=False)
    method: str = "unknown"
    payload: tuple = field(default=(), repr=False)


@dataclass(frozen=True)
class ProbeResult:
    reachable: bool | None
    reason: str
    latency_ms: int | None = None
    http_status: int | None = None


def _fingerprint(*values) -> str:
    return sha256(json.dumps(values, default=str).encode()).hexdigest()


def _tool_check(row: dict) -> tuple[str, str]:
    kind = row["is_preset"]
    key = row["tool_key"]
    if kind == ToolPresetType.API.value:
        return "CONNECT", row["server_host"]
    if kind == ToolPresetType.MCP.value:
        # Parsing a copy only. Do not create a client or forward auth headers.
        transport, options = ClientManager.parse_mcp_client_type(row["mcp"])
        if transport not in (McpClientType.SSE.value, McpClientType.STREAMABLE.value):
            return "unknown", "unsupported_transport"
        return "CONNECT", options["url"]
    if kind != ToolPresetType.PRESET.value:
        return "unknown", "invalid_target"

    raw = row["tool_extra"] or row["group_extra"] or "{}"
    extra = json.loads(raw) if isinstance(raw, str) else raw
    if row.get("server_host"):
        return "CONNECT", row["server_host"]
    if key in ("web_search", "web_fetch"):
        options = extra["config"][extra["type"]]
        return "CONNECT", options.get("operation", {}).get("server") or options.get("server_url") or options["base_url"]
    if key in ("image_generation", "dalle_image_generator", "bing_search"):
        return "CONNECT", extra.get("azure_endpoint") or extra.get("openai_api_base") or extra.get("bing_search_url")
    if key == "bisheng_code_interpreter" and extra.get("type", "local") != "local":
        endpoints = extra.get("config", {}).get("endpoints", [])
        return ("CONNECT", endpoints[0]) if len(endpoints) == 1 else ("unknown", "invalid_target")
    if key == "sql_agent":
        return "unknown", "unsupported_transport"
    return "registered", key


def _target(tenant: int, asset: dict, row: dict | None) -> Target:
    key = asset["id"]
    prefix = key.partition(":")[0]
    timestamps = [row.get("update_time"), row.get("group_updated")] if row else []
    if asset.get("workbench_department"):
        timestamps = [asset.get("created_at")]
    updated = max((dt for dt in timestamps if dt is not None), default=None)
    # The catalogue stores Beijing wall time; BoardRuntimeEvent timestamps are UTC.
    since = None
    if updated is not None:
        since = updated.astimezone(UTC).replace(tzinfo=None) if updated.tzinfo else updated - timedelta(hours=8)

    def build(scope, method, *data, host="", version=None):
        identity = data if method != "unknown" else (key, *data)
        fingerprint = _fingerprint(tenant, method, identity)
        generation = _fingerprint(tenant, key, updated, version, fingerprint)
        return Target(generation, fingerprint, scope, since, host, method, data)

    def network(scope, method, url, version=None):
        destination = parse_destination(url)
        return build(scope, method, url, host=destination.hostname, version=version)

    if not row and not asset.get("workbench_department"):
        return build("resource", "unknown", "missing_resource")
    try:
        if prefix in ("assistant", "flow"):
            return network(
                "service", "GET", service_origin(prefix == "flow") + "/health", (row or {}).get("runtime_driver")
            )
        if prefix == "app":
            if "release_id" in row:
                url = validate_remote_dify_url(row["webapp_url"])
                return network("site", "HEAD", url.partition("#")[0], (row["release_id"], row.get("resume_token")))
            address = ipaddress.ip_address(row["target"]["host"])
            host = f"[{address}]" if address.version == 6 else str(address)
            scheme = row["target"].get("scheme", "http")
            port = int(row["target"]["port"])
            return network(
                "instance",
                "CONNECT",
                f"{scheme}://{host}:{port}",
                (row["version_id"], row["generation"], row["route_epoch"]),
            )
        if prefix == "knowledge":
            # Scoped metadata was successfully read in the batch above.
            return build("resource", "read", key, version=(row["collection_name"], row["index_name"]))
        if prefix == "skill":
            return build(
                "resource",
                "exists",
                tenant,
                row["owner_user_id"],
                row["name"],
                row["content_hash"],
                row["object_path"],
                host="skill-storage",
            )
        if prefix == "tool":
            method, value = _tool_check(row)
            if method == "CONNECT":
                return network("site", method, value, (row["type"], row["tool_key"]))
            return build("resource", method, value, version=row["type"])
    except (RemoteDifyInvalidUrlError, AttributeError, IndexError, KeyError, ValueError, TypeError):
        return build("resource", "unknown", "invalid_target")
    return build("resource", "unknown", "invalid_target")


async def resolve_targets(tenant: int, assets: list[dict]) -> dict[str, Target]:
    keys = {asset["id"] for asset in assets if not asset.get("workbench_department")}
    bindings = await read_bindings(tenant, keys)
    return {asset["id"]: _target(tenant, asset, bindings.get(asset["id"])) for asset in assets}


def _skill_exists(tenant, owner, name, digest, path) -> bool:
    from bisheng.linsight.domain.services.skill_store import SkillStore, validate_skill_name

    if not name or validate_skill_name(name) or not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
        return False
    shared_cache = os.getenv("BS_HEARTBEAT_SHARED_SKILL_CACHE", "").lower() == "true"
    # Avoid loading cache settings from the database for every storage-only HEAD.
    store = SkillStore() if shared_cache else SkillStore(root=".")
    if path != store.object_key(tenant, name, digest, owner_user_id=owner):
        return False
    # A standalone Celery worker's local cache is not the loader's cache.
    if shared_cache:
        return store.exists(tenant, name, digest, owner_user_id=owner)
    return store.minio.object_exists_sync(bucket_name=store.minio.bucket, object_name=path)


def _registered(key: str) -> bool:
    if key == "bisheng_knowledge_search":
        from bisheng.tool.domain.langchain.work_knowledge import WorkKnowledgeSearch

        return callable(WorkKnowledgeSearch)
    from bisheng_langchain.gpts.load_tools import get_all_tool_names

    return key in get_all_tool_names()


async def _check(target: Target):
    if target.method == "unknown":
        return None, target.payload[0], None
    if target.method == "read":
        return True, "resource_readable", None
    if target.method in ("registered", "exists"):
        fn = _registered if target.method == "registered" else _skill_exists
        if not await asyncio.to_thread(fn, *target.payload):
            return None, "missing_resource", None
        return True, "registered" if target.method == "registered" else "package_available", None
    return await check_network(target.method, *target.payload)


async def probe(target: Target) -> ProbeResult:
    start = monotonic()
    code = None
    try:
        async with asyncio.timeout(5):
            reachable, reason, code = await _check(target)
    except DestinationDenied:
        reachable, reason = None, "not_allowed"
    except TimeoutError:
        reachable, reason = False, "timeout"
    except socket.gaierror as exc:
        reachable, reason = (False if exc.errno == socket.EAI_NONAME else None), "dns_failed"
    except (aiohttp.ClientSSLError, ssl.SSLError):
        reachable, reason = False, "tls_failed"
    except S3Error as exc:
        reachable, reason = None, "no_access" if exc.code == "AccessDenied" else "probe_error"
    except (aiohttp.ClientConnectionError, HTTPError, ConnectionError, OSError):
        reachable, reason = False, "connection_failed"
    except Exception as exc:
        # Only record the exception type. Client errors can include signed URLs.
        logger.warning("Asset probe unavailable: {}", type(exc).__name__)
        reachable, reason = None, "probe_error"
    return ProbeResult(reachable, reason, int((monotonic() - start) * 1000), code)
