"""Environment-owned browser policies for Dify embeds and trusted share redirects."""

import ipaddress
import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_REMOTE_DIFY_URL_LENGTH = 2048
DEFAULT_REMOTE_DIFY_PATH_PREFIXES = ("/chat", "/chatbot", "/workflow", "/completion", "/agent")
_DEFAULT_PORTS = {"http": 80, "https": 443}
_PATH_SEGMENT = re.compile(r"[A-Za-z0-9._~-]+")
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_AUTHORITY = re.compile(r"(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(?::[0-9]+)?")
_QUERY_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
_AUTH_QUERY_KEYS = {
    "accesskey",
    "accesskeyid",
    "apikey",
    "authorization",
    "auth",
    "authkey",
    "bearer",
    "clientsecret",
    "code",
    "credential",
    "jwt",
    "key",
    "nonce",
    "passwd",
    "password",
    "pwd",
    "secret",
    "session",
    "sessionid",
    "signature",
    "sig",
    "state",
    "ticket",
}


def credential_query_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    return normalized in _AUTH_QUERY_KEYS or any(
        part in normalized for part in ("token", "password", "secret", "signature", "saml", "oauth", "apikey")
    )


def remote_dify_url_is_clean(value: str) -> bool:
    return bool(value) and all(32 < ord(char) < 127 and char not in "\\" for char in value)


def remote_dify_origin(parts) -> str:
    """Normalize an exact HTTP(S) origin for comparison with the approved sources."""
    default_port = _DEFAULT_PORTS.get(parts.scheme)
    if default_port is None or not _AUTHORITY.fullmatch(parts.netloc):
        raise ValueError("Expected an HTTP or HTTPS origin without credentials")
    host = parts.hostname
    port = parts.port
    if not host or parts.netloc.endswith(":") or port == 0:
        raise ValueError("Invalid host or port")
    if ":" in host or parts.netloc.startswith("["):
        address = ipaddress.IPv6Address(host)
        if address.scope_id:
            raise ValueError("Scoped IPv6 origins are unsupported")
        host = f"[{address.compressed}]"
    elif not all(_DNS_LABEL.fullmatch(label) for label in host.split(".")):
        raise ValueError("Invalid host")
    elif host.rsplit(".", 1)[-1].isdigit() or re.fullmatch(r"0x[0-9a-f]*", host.rsplit(".", 1)[-1]):
        # Browsers reinterpret short, octal and hexadecimal IPv4 host spellings.
        host = str(ipaddress.IPv4Address(host))
    return f"{parts.scheme}://{host}" + (f":{port}" if port not in {None, default_port} else "")


def remote_dify_path_segments(path: str) -> tuple[str, ...]:
    segments = tuple(path.removeprefix("/").removesuffix("/").split("/"))
    if not path.startswith("/") or any(part in {".", ".."} or not _PATH_SEGMENT.fullmatch(part) for part in segments):
        raise ValueError("Expected an unambiguous absolute path")
    return segments


class _RemoteOrigin(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    origin: str

    @field_validator("origin")
    @classmethod
    def validate_origin(cls, origin: str) -> str:
        if not remote_dify_url_is_clean(origin) or "?" in origin or "#" in origin:
            raise ValueError("Expected an HTTP or HTTPS origin")
        parts = urlsplit(origin)
        if parts.path not in {"", "/"}:
            raise ValueError("Origins cannot contain a path")
        return remote_dify_origin(parts)


class TrustedShareSource(_RemoteOrigin):
    """Exact redirect destination, independent of Dify iframe and heartbeat permissions."""

    path: str
    allowed_auth_params: tuple[Literal["auth", "share_token", "signature", "sig", "ticket"], ...] = Field(min_length=1)
    open_mode: Literal["redirect"] = "redirect"

    @field_validator("path")
    @classmethod
    def exact_path(cls, value: str) -> str:
        remote_dify_path_segments(value)
        return value


class RemoteLinksConf(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    trusted_share_sources: tuple[TrustedShareSource, ...] = ()

    @model_validator(mode="after")
    def unique_routes(self):
        routes = {(item.origin, item.path) for item in self.trusted_share_sources}
        if len(routes) != len(self.trusted_share_sources):
            raise ValueError("Duplicate share route")
        return self


class RemoteDifySource(_RemoteOrigin):
    webapp_path_prefixes: tuple[str, ...] = Field(min_length=1)
    allowed_query_keys: tuple[str, ...] = ()

    @field_validator("webapp_path_prefixes")
    @classmethod
    def validate_path_prefixes(cls, prefixes: tuple[str, ...]) -> tuple[str, ...]:
        return tuple("/" + "/".join(remote_dify_path_segments(prefix)) for prefix in prefixes)

    @field_validator("allowed_query_keys", mode="before")
    @classmethod
    def accept_empty_query_allowlist(cls, keys):
        return () if keys is None else keys

    @field_validator("allowed_query_keys")
    @classmethod
    def validate_query_keys(cls, keys: tuple[str, ...]) -> tuple[str, ...]:
        for key in keys:
            if not _QUERY_KEY.fullmatch(key) or credential_query_key(key):
                raise ValueError("Dify URL query keys cannot carry credentials")
        return keys


class RemoteDifyConf(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sources: tuple[RemoteDifySource, ...] = ()
    disabled_hosts: tuple[str, ...] = ()

    @field_validator("disabled_hosts")
    @classmethod
    def validate_disabled_hosts(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        result = []
        for host in hosts:
            parts = urlsplit("https://" + host)
            if parts.netloc != host or parts.port is not None or not remote_dify_url_is_clean(host):
                raise ValueError("Disabled hosts must not include a scheme, path or port")
            result.append(urlsplit(remote_dify_origin(parts)).hostname)
        return tuple(result)

    @model_validator(mode="after")
    def validate_unique_origins(self):
        if len({source.origin for source in self.sources}) != len(self.sources):
            raise ValueError("Dify origins must be unique")
        return self
