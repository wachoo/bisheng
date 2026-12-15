"""Identify saved daily-chat downloads backed by the code interpreter."""

import re
from collections.abc import Collection
from datetime import UTC, datetime
from hashlib import sha256
from urllib.parse import quote, urlsplit

from bisheng.common.utils.delivery_links import visible_delivery_urls
from bisheng.company_board.domain.services.deliveries import SessionDelivery, delivery_object_path, signed_upload_time
from bisheng.core.storage.chat_attachment import WORKSPACE_FILE_ID_KEY

_INTERPRETER = "bisheng_code_interpreter"
_GENERATED_KEY = re.compile(r"[0-9a-f]{32}(?:\.[^/]+)?")


def _storage_path(url: str, hosts: set[str]) -> str | None:
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if (
        parts.scheme not in {"", "http", "https"}
        or parts.username is not None
        or (parts.netloc and parts.netloc.lower() not in hosts)
    ):
        return None
    return delivery_object_path(url)


def _uploaded_links(result: object) -> list[str]:
    if not isinstance(result, dict) or result.get("error"):
        return []
    if "exitcode" in result:
        # Local and container runners write an explicit exit code.
        if type(result["exitcode"]) is not int or result["exitcode"] != 0:
            return []
    elif "error" not in result or not isinstance(result.get("results"), list):
        # E2B reports its execution error and display results without an exit code.
        return []
    urls = result.get("file_list")
    return [url for url in urls if isinstance(url, str)] if isinstance(urls, list) else []


def _tool_finished_at(event: dict) -> datetime | None:
    milliseconds = event.get("ended_at")
    if type(milliseconds) is not int or milliseconds <= 0:
        return None
    try:
        return datetime.fromtimestamp(milliseconds / 1000, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def receipt_time(milliseconds) -> datetime | None:
    if type(milliseconds) is not int or milliseconds <= 0:
        return None
    try:
        return datetime.fromtimestamp(milliseconds / 1000, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def daily_chat_deliveries(
    answer: dict, *, tmp_bucket: str | None, storage_hosts: Collection[str | None]
) -> list[SessionDelivery]:
    """Match user-visible links to successful interpreter upload receipts in this answer."""
    msg, events = answer.get("msg"), answer.get("events")
    if not isinstance(msg, str) or not msg or not isinstance(events, list) or not tmp_bucket:
        return []

    hosts = {urlsplit(host if "://" in host else f"//{host}").netloc.lower() for host in storage_hosts if host}
    prefix = f"/{tmp_bucket}/"
    receipts: dict[str, datetime | None] = {}
    for event in events:
        if (
            not isinstance(event, dict)
            or event.get("type") != "tool_call"
            or event.get("tool_name") != _INTERPRETER
            or event.get("error")
        ):
            continue
        finished_at = _tool_finished_at(event)
        for url in _uploaded_links(event.get("results")):
            path = _storage_path(url, hosts)
            if path and path.startswith(prefix) and _GENERATED_KEY.fullmatch(path[len(prefix) :]):
                receipts.setdefault(path, signed_upload_time(url) or finished_at)
    if not receipts:
        return []

    published = {_storage_path(url, hosts) for url in visible_delivery_urls(msg)}
    return [
        SessionDelivery(path, produced_at=produced_at) for path, produced_at in receipts.items() if path in published
    ]


def copied_workbench_deliveries(
    files: list[dict], file_events: dict[str, dict], bucket: str, published: list[SessionDelivery]
) -> list[SessionDelivery]:
    """Read only per-answer copies that can be tied to generated workspace files."""
    published_keys = {sha256(item.object_path.encode()).hexdigest() for item in published}
    outputs = []
    for file in files:
        event = file_events.get(file.get(WORKSPACE_FILE_ID_KEY))
        object_name = file.get("object_name")
        if event is not None and object_name and event.get("publication_key") not in published_keys:
            outputs.append(
                SessionDelivery(
                    f"/{bucket}/{quote(object_name)}",
                    filename=file.get("file_name"),
                    mime_type=file.get("type"),
                    produced_at=receipt_time(event.get("produced_at_ms")),
                )
            )
    return outputs
