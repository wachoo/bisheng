"""Project verified session outputs into the G-Work delivery ledger."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import parse_qs, unquote, urlsplit

from loguru import logger
from sqlalchemy.exc import SQLAlchemyError

from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.company_board.domain.repositories.runtime import insert_events
from bisheng.core.context.tenant import tenant_execution_scope

DeliverySource = Literal["assistant", "workflow", "workbench"]

_FORMATS = {
    "word": (".doc", ".docx", ".odt", ".rtf"),
    "spreadsheet": (".xls", ".xlsx", ".xlsm", ".ods", ".csv", ".tsv"),
    "presentation": (".ppt", ".pptx", ".odp"),
    "pdf": (".pdf",),
    "document": (".txt", ".md"),
    "image": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".tiff", ".avif"),
    "page": (".htm", ".html"),
    "archive": (".zip", ".rar", ".tar", ".gz", ".7z"),
}
_BY_EXTENSION = {extension: category for category, extensions in _FORMATS.items() for extension in extensions}
_MIME_EXTENSIONS = {
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "text/csv": ".csv",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/pdf": ".pdf",
    "text/html": ".html",
    "application/zip": ".zip",
    "image/svg+xml": ".svg",
}
_WORKFLOW_REPORT = re.compile(r"/[A-Za-z0-9.-]+/workflow/report/[0-9a-f]{32}/[^/]+\.docx", re.IGNORECASE)


@dataclass(frozen=True)
class SessionDelivery:
    object_path: str
    filename: str | None = None
    mime_type: str | None = None
    produced_at: datetime | None = None


def delivery_object_path(url: str) -> str | None:
    """Strip URL credentials from a path already verified by its producer."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    path = parsed.path
    segments = unquote(path).split("/")
    if not path.startswith("/") or len(segments) < 3 or any(part in {"", ".", ".."} for part in segments[1:]):
        return None
    return path


def signed_upload_time(url: str) -> datetime | None:
    """Read the timestamp from a producer's original URL signed immediately after upload."""
    try:
        query = parse_qs(urlsplit(url).query, max_num_fields=32)
        if query.get("X-Amz-Algorithm") != ["AWS4-HMAC-SHA256"]:
            return None
        signatures = query.get("X-Amz-Signature", [])
        dates = query.get("X-Amz-Date", [])
        if len(signatures) == len(dates) == 1 and re.fullmatch(r"[0-9a-fA-F]{64}", signatures[0]):
            return datetime.strptime(dates[0], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None
    return None


def workflow_output_deliveries(files: Iterable[dict], *, produced_at: datetime | None) -> list[SessionDelivery]:
    """The workflow Report node is the producer of these per-render storage keys."""
    outputs = []
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            continue
        path = delivery_object_path(item["path"])
        if path and _WORKFLOW_REPORT.fullmatch(path):
            name = item.get("name")
            outputs.append(SessionDelivery(path, name if isinstance(name, str) else None, produced_at=produced_at))
    return outputs


def delivery_type(delivery: SessionDelivery, path: str) -> tuple[str | None, str | None]:
    mime = (delivery.mime_type or "").split(";", 1)[0].strip().lower()
    if extension := _MIME_EXTENSIONS.get(mime):
        return _BY_EXTENSION[extension], extension[1:]
    if mime.startswith("image/"):
        subtype = mime.removeprefix("image/")
        return "image", subtype if _BY_EXTENSION.get(f".{subtype}") == "image" else None
    # Producers may only retain the generated object's key, including its suffix.
    suffixes = [PurePosixPath(name).suffix.lower() for name in (delivery.filename, unquote(path)) if name]
    for extension in suffixes:
        if extension in _BY_EXTENSION:
            return _BY_EXTENSION[extension], extension[1:]
    extension = next((suffix[1:] for suffix in suffixes if re.fullmatch(r"\.[a-z0-9]{1,12}", suffix)), None)
    category = "other" if extension or mime not in {"", "application/octet-stream"} else None
    return category, extension


def file_event_id(tenant_id: int, file_key: str) -> str:
    """Use the same storage identity as legacy explicit registration."""
    return sha256(f"{tenant_id}:file:{file_key}".encode()).hexdigest()


def session_delivery_events(
    *,
    source: DeliverySource,
    tenant_id: int,
    user_id: int,
    asset_id: str,
    run_id: str,
    files: Iterable[SessionDelivery],
    message_id: int | None = None,
    department_id: int | None = None,
) -> list[BoardRuntimeEvent]:
    events = {}
    captured_at = datetime.now(UTC).replace(tzinfo=None)
    run_id = run_id if len(run_id) <= 32 else sha256(run_id.encode()).hexdigest()[:32]
    for file in files:
        path = delivery_object_path(file.object_path)
        if not path:
            continue
        event_id = file_event_id(tenant_id, sha256(path.encode()).hexdigest())
        if event_id in events:
            continue
        produced_at = file.produced_at
        if produced_at is not None and produced_at.tzinfo is not None:
            produced_at = produced_at.astimezone(UTC).replace(tzinfo=None)
        category, file_format = delivery_type(file, path)
        events[event_id] = BoardRuntimeEvent(
            id=event_id,
            tenant_id=tenant_id,
            user_id=user_id,
            department_id=department_id,
            run_id=run_id,
            asset_id=asset_id,
            kind="file",
            status="success",
            terminal_message_id=message_id,
            occurred_at=produced_at or captured_at,
            output_time_known=produced_at is not None,
            output_source=source,
            output_category=category,
            output_format=file_format,
        )
    return list(events.values())


async def record_session_deliveries(
    *,
    source: DeliverySource,
    tenant_id: int,
    user_id: int,
    asset_id: str,
    run_id: str,
    files: Iterable[SessionDelivery],
    message_id: int | None = None,
    best_effort: bool = True,
    exact_workbench_run: bool = False,
) -> None:
    events = session_delivery_events(
        source=source,
        tenant_id=tenant_id,
        user_id=user_id,
        asset_id=asset_id,
        run_id=run_id,
        files=files,
        message_id=message_id,
    )
    if not events:
        return
    try:
        with tenant_execution_scope(tenant_id):
            if exact_workbench_run:
                await insert_events(events, exact_workbench_run=True)
            else:
                await insert_events(events)
    except SQLAlchemyError:
        if not best_effort:
            raise
        # Board storage is a projection of already saved session files.
        logger.exception("Company board could not store {} deliveries for run {}", source, run_id)
