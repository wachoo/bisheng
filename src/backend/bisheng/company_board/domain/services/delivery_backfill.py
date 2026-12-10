"""Recover delivery evidence from saved workflow, assistant, and workbench sessions."""

import json
import re
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import PurePosixPath
from urllib.parse import quote, urlsplit

from bisheng.company_board.domain.repositories.delivery_backfill import iter_history_messages, iter_task_results
from bisheng.company_board.domain.services.deliveries import (
    DeliverySource,
    SessionDelivery,
    delivery_object_path,
    record_session_deliveries,
    signed_upload_time,
    workflow_output_deliveries,
)
from bisheng.core.context.tenant import tenant_execution_scope
from bisheng.database.models.flow import FlowType
from bisheng.database.models.message import ChatMessage
from bisheng.workstation.domain.services.workbench_deliveries import daily_chat_deliveries

ObjectTime = Callable[[str], Awaitable[datetime | None]]
_INTERPRETER = "bisheng_code_interpreter"


def _json(value):
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except ValueError:
        # Legacy histories can contain plain text alongside structured records.
        return None


def _dict(value) -> dict:
    data = _json(value)
    return data if isinstance(data, dict) else {}


def _timestamp(value) -> datetime | None:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    return value if isinstance(value, datetime) and value.utcoffset() is not None else None


def _storage_path(url, hosts: Collection[str]) -> str | None:
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme or parsed.netloc:
        if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() not in hosts:
            return None
    return delivery_object_path(url)


@dataclass
class _AssistantTurn:
    pending: int = 0
    ambiguous: bool = False
    events: list[dict] = field(default_factory=list)

    def consume(self, message: ChatMessage) -> list[dict]:
        if message.category == "question" and not message.is_bot:
            self.pending += 1
            if self.pending > 1:
                # The old connection ID does not identify concurrent turns.
                self.ambiguous = True
                self.events.clear()
        elif self.pending and message.is_bot:
            if message.category == "tool_result" and not self.ambiguous:
                tool = _dict(message.message)
                if tool.get("name") == _INTERPRETER and tool.get("status") != "error":
                    self.events.append(
                        {"type": "tool_call", "tool_name": _INTERPRETER, "results": _dict(tool.get("content"))}
                    )
            elif message.category == "answer":
                self.pending -= 1
                events, self.events = self.events, []
                eligible = not self.ambiguous
                if not self.pending:
                    self.ambiguous = False
                if eligible:
                    return events
        return []


async def _timed_reply_outputs(
    answer: dict, *, tmp_bucket: str, storage_hosts: Collection[str], object_time: ObjectTime
) -> list[SessionDelivery]:
    files = daily_chat_deliveries(answer, tmp_bucket=tmp_bucket, storage_hosts=storage_hosts)
    return [
        file if file.produced_at is not None else replace(file, produced_at=await object_time(file.object_path))
        for file in files
    ]


async def _workflow_outputs(
    message: ChatMessage, *, tmp_bucket: str, storage_hosts: Collection[str], object_time: ObjectTime
) -> list[SessionDelivery]:
    if not message.is_bot or message.type != "over":
        return []
    payload = _dict(message.message)
    node_id = payload.get("node_id")
    # An ordinary Output node can surface an existing file without generating it.
    if not isinstance(node_id, str) or not re.fullmatch(r"report(?:[-_][A-Za-z0-9_-]+)?", node_id, re.IGNORECASE):
        return []
    files = _json(message.files)
    if not isinstance(files, list):
        return []
    outputs = []
    for item in files:
        if not isinstance(item, dict):
            continue
        url = item.get("path")
        path = _storage_path(url, storage_hosts)
        if not path or not path.startswith(f"/{tmp_bucket}/"):
            continue
        for output in workflow_output_deliveries([item], produced_at=None):
            signed_time = signed_upload_time(url)
            outputs.append(replace(output, produced_at=signed_time or await object_time(path)))
    return outputs


async def _task_outputs(
    version_id: str, output_result: dict, *, public_bucket: str, object_time: ObjectTime
) -> list[SessionDelivery]:
    entries = output_result.get("final_files")
    if not isinstance(entries, list):
        return []
    prefix = f"linsight/final_result/{version_id}/"
    outputs = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("reused_for_preview"):
            continue
        key = entry.get("file_url")
        if not isinstance(key, str) or not key.startswith(prefix) or "/" in key[len(prefix) :]:
            continue
        path = delivery_object_path(f"/{public_bucket}/{quote(key, safe='/')}")
        if not path:
            continue
        filename, mime_type = entry.get("file_name"), entry.get("mime_type")
        produced_at = _timestamp(entry.get("produced_at")) or _timestamp(
            _dict(entry.get("metadata")).get("produced_at")
        )
        file_id = entry.get("file_id")
        # Older releases wrote by filename, which can be overwritten within a version.
        # Only the randomly generated per-upload object ID makes last_modified a first-write timestamp.
        if produced_at is None and isinstance(file_id, str) and re.fullmatch(r"[0-9a-f]{8}", file_id):
            if PurePosixPath(key).stem == file_id:
                produced_at = await object_time(path)
        outputs.append(
            SessionDelivery(
                path,
                filename if isinstance(filename, str) else None,
                mime_type if isinstance(mime_type, str) else None,
                produced_at=produced_at,
            )
        )
    return outputs


async def backfill_historical_deliveries(
    tenant_id: int,
    *,
    public_bucket: str,
    tmp_bucket: str,
    storage_hosts: Collection[str],
    object_time: ObjectTime,
    batch_size: int = 200,
    apply: bool = False,
) -> dict[str, int]:
    """Report or project proven history for one tenant using bounded DB reads."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    result = {"assistant": 0, "workflow": 0, "workbench": 0, "unknown_time": 0}
    hosts = frozenset(urlsplit(host if "://" in host else f"//{host}").netloc.lower() for host in storage_hosts if host)

    async def record(
        source: DeliverySource,
        user_id: int | None,
        asset_id: str,
        run_id: str,
        message_id: int | None,
        files: list[SessionDelivery],
    ) -> None:
        if not files or user_id is None or user_id <= 0:
            return
        result[source] += len(files)
        result["unknown_time"] += sum(file.produced_at is None for file in files)
        if apply:
            await record_session_deliveries(
                source=source,
                tenant_id=tenant_id,
                user_id=user_id,
                asset_id=asset_id,
                run_id=run_id,
                message_id=message_id,
                files=files,
                best_effort=False,
            )

    with tenant_execution_scope(tenant_id):
        for_task = {"public_bucket": public_bucket, "object_time": object_time}
        async for version_id, user_id, output, message_id in iter_task_results(tenant_id, batch_size):
            files = await _task_outputs(version_id, output, **for_task)
            await record("workbench", user_id, "workbench", version_id, message_id, files)

        for_reply = {"tmp_bucket": tmp_bucket, "storage_hosts": hosts, "object_time": object_time}
        chat_id, turns = None, {}
        async for message, flow_type in iter_history_messages(tenant_id, batch_size):
            if flow_type == FlowType.WORKFLOW.value:
                files = await _workflow_outputs(message, **for_reply)
                run_id = _dict(message.message).get("unique_id")
                if not isinstance(run_id, str) or not run_id:
                    run_id = message.chat_id or str(message.id)
                await record("workflow", message.user_id, message.flow_id, run_id, message.id, files)
            elif flow_type == FlowType.WORKSTATION.value:
                if message.is_bot and message.type == "end":
                    files = await _timed_reply_outputs(_dict(message.message), **for_reply)
                    await record("workbench", message.user_id, "workbench", str(message.id), message.id, files)
            elif flow_type == FlowType.ASSISTANT.value:
                if message.chat_id != chat_id:
                    chat_id = message.chat_id
                    turns.clear()
                client_key = _dict(message.extra).get("client_key")
                key = (message.user_id, client_key if isinstance(client_key, str) else None)
                turn = turns.setdefault(key, _AssistantTurn())
                events = turn.consume(message)
                if not turn.pending:
                    turns.pop(key)
                if events:
                    files = await _timed_reply_outputs({"msg": message.message, "events": events}, **for_reply)
                    await record("assistant", message.user_id, message.flow_id, str(message.id), message.id, files)
    return result
