"""Read-only network checks. Never send user credentials or reuse browser trust."""

import asyncio
import ipaddress
import json
import os
import socket
import ssl
from urllib.parse import unquote, urlsplit

import aiohttp

from bisheng_langchain.utils.egress_policy import DestinationDenied, ParsedDestination, parse_destination
from bisheng_langchain.utils.safe_http import FrozenResolver

_PRIVATE = tuple(ipaddress.ip_network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))
_BLOCKED_V6 = tuple(ipaddress.ip_network(cidr) for cidr in ("64:ff9b::/96", "64:ff9b:1::/48", "2001::/32", "2002::/16"))
_ADMIN_PORTS = {22, 23, 2375, 2376, 2379, 2380, 3306, 5432, 6379, 6443, 9200, 10250, 27017}
_ADMIN_PATHS = ("/admin", "/actuator", "/metrics", "/debug", "/latest/meta-data", "/server-status")


def _permitted_ip(raw: str, private_allowed: bool) -> bool:
    ip = ipaddress.ip_address(raw)
    if ip.is_multicast or ip.is_unspecified or ip.is_loopback or ip.is_link_local or ip.is_reserved:
        return False
    if ip.version == 6 and (ip.ipv4_mapped or ip.is_site_local or any(ip in net for net in _BLOCKED_V6)):
        return False
    if str(ip) in {"168.63.129.16", "fd00:ec2::254"}:
        return False
    return ip.is_global or (private_allowed and any(ip in net for net in _PRIVATE))


def service_origin(workflow: bool = False) -> str:
    origin = os.getenv("BS_HEARTBEAT_SERVICE_ORIGIN", "http://backend:7860")
    if workflow:
        origin = os.getenv("BS_HEARTBEAT_WORKFLOW_ORIGIN") or origin
    return _origin(origin)


def _origin(value: str) -> str:
    parsed = parse_destination(value)
    parts = urlsplit(value)
    if parts.path not in ("", "/") or parts.query:
        raise DestinationDenied()
    return parsed.origin


async def _addresses(target: ParsedDestination, service: bool) -> tuple[str, ...]:
    # The dedicated health origin never grants a network exception to an asset URL.
    if service:
        if target.origin not in (service_origin(), service_origin(True)) or urlsplit(target.url).path != "/health":
            raise DestinationDenied()
        private_allowed = True
    else:
        private_allowed = target.origin in {
            _origin(value) for value in os.getenv("BS_HEARTBEAT_ALLOWED_ORIGINS", "").split()
        }
        path = "/" + unquote(urlsplit(target.url).path).lower().strip("/")
        if any(path == item or path.startswith(item + "/") for item in _ADMIN_PATHS):
            raise DestinationDenied()
        if not private_allowed and target.port != (443 if target.scheme == "https" else 80):
            raise DestinationDenied()
    if (
        target.port in _ADMIN_PORTS
        or target.hostname.endswith((".localhost", ".localdomain"))
        or target.hostname
        in {
            "localhost",
            "metadata.google.internal",
            "metadata.azure.internal",
            "kubernetes.default.svc",
        }
    ):
        raise DestinationDenied()
    records = await asyncio.get_running_loop().getaddrinfo(
        target.hostname, target.port, family=socket.AF_UNSPEC, type=socket.SOCK_STREAM
    )
    ips = tuple(dict.fromkeys(row[4][0] for row in records))
    if not ips or not all(_permitted_ip(ip, private_allowed) for ip in ips):
        raise DestinationDenied()
    return ips


async def _connect(target: ParsedDestination, ips: tuple[str, ...]) -> None:
    tls = ssl.create_default_context() if target.scheme == "https" else None
    for index, ip in enumerate(ips):
        try:
            _, writer = await asyncio.open_connection(
                ip, target.port, ssl=tls, server_hostname=target.hostname if tls else None
            )
        except ssl.SSLError:
            raise
        except OSError:
            if index + 1 == len(ips):
                raise
        else:
            writer.close()
            return


async def check_network(method: str, url: str) -> tuple[bool | None, str, int | None]:
    if method not in ("GET", "HEAD", "CONNECT"):
        raise DestinationDenied()
    target = parse_destination(url)
    ips = await _addresses(target, method == "GET")
    if method == "CONNECT":
        await _connect(target, ips)
        return True, "online", None
    connector = aiohttp.TCPConnector(
        resolver=FrozenResolver(target.hostname, target.port, ips), use_dns_cache=False, force_close=True
    )
    async with aiohttp.ClientSession(
        connector=connector,
        cookie_jar=aiohttp.DummyCookieJar(),
        trust_env=False,
        auto_decompress=False,
    ) as client:
        async with client.request(
            method, target.url, allow_redirects=False, proxy=None, headers={"Accept-Encoding": "identity"}
        ) as response:
            code = response.status
            if method == "HEAD":
                return (True, "http_response", code) if code >= 200 else (None, "probe_error", code)
            if code >= 500:
                return False, "service_unhealthy", code
            if code != 200 or response.content_type != "application/json":
                return None, "probe_error", code
            body = bytearray()
            async for chunk in response.content.iter_chunked(1024):
                body.extend(chunk)
                if len(body) > 4096:
                    return None, "probe_error", code
            data = json.loads(body)
            if not isinstance(data, dict) or not isinstance(data.get("status"), str):
                return None, "probe_error", code
            if data["status"] == "OK":
                return True, "online", code
            return False, "service_unhealthy", code
