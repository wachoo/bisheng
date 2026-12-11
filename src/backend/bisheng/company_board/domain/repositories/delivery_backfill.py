"""Read saved session evidence in bounded pages for the delivery backfill."""

import json
from collections.abc import AsyncIterator

from sqlmodel import col, or_, select

from bisheng.core.database import get_async_db_session
from bisheng.database.models.flow import FlowType
from bisheng.database.models.message import ChatMessage
from bisheng.database.models.session import MessageSession
from bisheng.linsight.domain.models.linsight_session_version import LinsightSessionVersion


async def iter_history_messages(tenant_id: int, batch_size: int) -> AsyncIterator[tuple[ChatMessage, int]]:
    cursor = None
    while True:
        statement = (
            select(ChatMessage, MessageSession.flow_type, MessageSession.tenant_id)
            .join(MessageSession, col(ChatMessage.chat_id) == col(MessageSession.chat_id))
            .where(
                # A stamped public/service-account session stores a compatibility user ID.
                MessageSession.tenant_id == tenant_id,
                ChatMessage.tenant_id == tenant_id,
                col(MessageSession.api_subject_type).is_(None),
                col(ChatMessage.user_id).is_not(None),
                or_(
                    (MessageSession.flow_type == FlowType.ASSISTANT.value)
                    & (ChatMessage.flow_id == MessageSession.flow_id)
                    & col(ChatMessage.category).in_(("question", "tool_result", "answer")),
                    (MessageSession.flow_type == FlowType.WORKFLOW.value)
                    & (ChatMessage.flow_id == MessageSession.flow_id)
                    # WorkflowEventType.OutputMsg is stored as output_msg.
                    & (ChatMessage.category == "output_msg"),
                    (MessageSession.flow_type == FlowType.WORKSTATION.value) & (ChatMessage.category == "agent_answer"),
                ),
            )
            .order_by(col(ChatMessage.chat_id), col(ChatMessage.id))
            .limit(batch_size)
        )
        if cursor:
            chat_id, message_id = cursor
            statement = statement.where(
                (ChatMessage.chat_id > chat_id) | ((ChatMessage.chat_id == chat_id) & (ChatMessage.id > message_id))
            )
        async with get_async_db_session() as session:
            rows = (await session.exec(statement)).all()
        if not rows:
            return
        for message, flow_type, session_tenant_id in rows:
            if message.tenant_id != tenant_id or session_tenant_id != tenant_id:
                raise RuntimeError("Chat history returned a row outside the backfill tenant scope")
            yield message, flow_type
        cursor = (rows[-1][0].chat_id, rows[-1][0].id)


async def _get_task_message_ids(
    tenant_id: int, expected: dict[str, tuple[str, int]], batch_size: int
) -> dict[str, int]:
    """Match an optional unified workbench message by its stored version pointer."""
    chat_ids = {chat_id for chat_id, _ in expected.values()}
    ids: dict[str, int] = {}
    cursor = 0
    while len(ids) < len(expected):
        statement = (
            select(ChatMessage.id, ChatMessage.chat_id, ChatMessage.user_id, ChatMessage.extra, ChatMessage.tenant_id)
            .where(
                ChatMessage.tenant_id == tenant_id,
                col(ChatMessage.chat_id).in_(chat_ids),
                ChatMessage.is_bot == True,  # noqa: E712
                ChatMessage.category == "task",
                ChatMessage.id > cursor,
            )
            .order_by(col(ChatMessage.id))
            .limit(batch_size)
        )
        async with get_async_db_session() as session:
            rows = (await session.exec(statement)).all()
        if not rows:
            break
        for message_id, chat_id, user_id, extra, row_tenant in rows:
            if row_tenant != tenant_id:
                raise RuntimeError("Task history returned a row outside the backfill tenant scope")
            try:
                payload = json.loads(extra or "{}")
            except (ValueError, TypeError):
                # Some older messages have no structured version pointer.
                continue
            version = payload.get("linsight_session_version_id") if isinstance(payload, dict) else None
            if isinstance(version, str) and expected.get(version) == (chat_id, user_id):
                ids.setdefault(version, message_id)
        cursor = rows[-1][0]
    return ids


async def iter_task_results(tenant_id: int, batch_size: int) -> AsyncIterator[tuple[str, int, dict, int | None]]:
    cursor = None
    while True:
        version = LinsightSessionVersion
        statement = (
            select(
                version.id,
                version.user_id,
                version.session_id,
                version.output_result,
                version.tenant_id,
                col(MessageSession.tenant_id).label("session_tenant_id"),
            )
            .join(MessageSession, col(version.session_id) == col(MessageSession.chat_id))
            .where(
                version.tenant_id == tenant_id,
                MessageSession.tenant_id == tenant_id,
                col(version.output_result).is_not(None),
                col(MessageSession.api_subject_type).is_(None),
            )
            .order_by(col(version.id))
            .limit(batch_size)
        )
        if cursor is not None:
            statement = statement.where(version.id > cursor)
        async with get_async_db_session() as session:
            rows = (await session.exec(statement)).all()
        if not rows:
            return
        if any(row.tenant_id != tenant_id or row.session_tenant_id != tenant_id for row in rows):
            raise RuntimeError("Task history returned a row outside the backfill tenant scope")
        expected = {
            row.id: (row.session_id, row.user_id)
            for row in rows
            if isinstance(row.output_result, dict) and row.output_result.get("final_files")
        }
        if expected:
            message_ids = await _get_task_message_ids(tenant_id, expected, batch_size)
            for row in rows:
                if row.id in expected:
                    yield row.id, row.user_id, row.output_result, message_ids.get(row.id)
        cursor = rows[-1].id
