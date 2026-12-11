import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.company_board.domain.repositories import delivery_backfill as repository
from bisheng.company_board.domain.repositories import runtime
from bisheng.company_board.domain.services import delivery_backfill as backfill
from bisheng.core.context.tenant import bypass_tenant_filter, tenant_execution_scope
from bisheng.core.database.tenant_filter import register_tenant_filter_events
from bisheng.database.models.flow import FlowType
from bisheng.database.models.message import ChatMessage
from bisheng.database.models.session import MessageSession
from bisheng.linsight.domain.models.linsight_session_version import LinsightSessionVersion

BUCKET = "tmp-dir"
HOST = "storage.internal"
STAMP = datetime(2025, 12, 31, 17, 15, tzinfo=UTC)
WORKFLOW_PATH = f"/{BUCKET}/workflow/report/{'a' * 32}/summary.docx"
EXECUTOR_PATH = f"/{BUCKET}/{'b' * 32}.xlsx"
EXECUTOR_URL = f"https://{HOST}{EXECUTOR_PATH}"


def signed_url(path):
    return f"{path}?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Date=20251231T171500Z&X-Amz-Signature={'a' * 64}"


def message(id, category, body="", *, flow_id="app", chat_id="chat", client_key="wire", **fields):
    defaults = {
        "id": id,
        "chat_id": chat_id,
        "flow_id": flow_id,
        "category": category,
        "message": body,
        "type": "bot",
        "extra": json.dumps({"client_key": client_key}),
        "files": None,
        "remark": None,
        "user_id": 7,
        "tenant_id": 3,
        "is_bot": category != "question",
        "create_time": datetime(2000, 1, 1),
    }
    return SimpleNamespace(**(defaults | fields))


def async_rows(rows):
    async def iterate(*args, **kwargs):
        for row in rows:
            yield row

    return iterate


async def test_historical_delivery_sources_keep_identity_and_original_time(monkeypatch):
    linsight_version = "c" * 32
    linsight_path = f"/public/linsight/final_result/{linsight_version}/f00d0000.md"
    no_time_path = f"/public/linsight/final_result/{linsight_version}/f00d0001.pdf"
    stat_time = datetime(2025, 5, 4, tzinfo=UTC)
    output_result = {
        "final_files": [
            {"file_url": linsight_path.removeprefix("/public/"), "file_name": "研究.md", "file_id": "f00d0000"},
            {"file_url": no_time_path.removeprefix("/public/"), "file_name": "成果.pdf", "file_id": "f00d0001"},
            {
                "file_url": f"linsight/final_result/{linsight_version}/f00d0002.png",
                "file_name": "引用的历史图表.png",
                "file_id": "f00d0002",
                "reused_for_preview": True,
            },
            {"file_url": "linsight/uploads/attachment.pdf", "file_name": "附件.pdf"},
            {"file_url": "https://public.example/report.xlsx"},
        ]
    }
    workflow = message(
        10,
        "output_msg",
        json.dumps({"unique_id": "report-node-execution", "node_id": "Report-12345"}),
        type="over",
        files=json.dumps(
            [
                {"path": signed_url(WORKFLOW_PATH), "name": "summary.docx"},
                {"path": f"/{BUCKET}/workflow/report/{'e' * 32}.docx", "name": "template.docx"},
            ]
        ),
    )
    tool = {
        "name": "bisheng_code_interpreter",
        "status": "success",
        "content": json.dumps({"exitcode": 0, "file_list": [signed_url(EXECUTOR_URL)]}),
    }
    assistant = [
        message(20, "question"),
        message(21, "tool_result", json.dumps(tool)),
        message(22, "answer", f"[下载]({EXECUTOR_PATH}) [外链](https://example.org/file.docx)"),
        message(23, "question"),
        message(24, "answer", f"[之前]({EXECUTOR_PATH})"),
        message(25, "question"),
        message(26, "tool_result", json.dumps(tool)),
        message(27, "answer", f"[取消]({EXECUTOR_PATH})", remark="break_answer"),
        message(28, "question"),
        message(29, "answer", f"[取消]({EXECUTOR_PATH})", remark="break_answer"),
    ]
    daily = message(
        30,
        "agent_answer",
        json.dumps(
            {
                "msg": f"[下载]({EXECUTOR_PATH})",
                "events": [
                    {
                        "type": "tool_call",
                        "tool_name": "bisheng_code_interpreter",
                        "ended_at": int(STAMP.timestamp() * 1000),
                        "results": {"exitcode": 0, "file_list": [EXECUTOR_URL]},
                    }
                ],
            }
        ),
        type="end",
        flow_id="",
        extra="{}",
    )
    partial = message(31, "agent_answer", daily.message, flow_id="", type="end", extra='{"error":true}')
    failed = message(
        32, "agent_answer", daily.message.replace('"exitcode": 0', '"exitcode": 1'), flow_id="", type="end"
    )
    forwarded = message(33, "output_msg", json.dumps({"node_id": "Output-12345"}), type="over", files=workflow.files)
    rows = [
        (workflow, FlowType.WORKFLOW.value),
        *((row, FlowType.ASSISTANT.value) for row in assistant),
        (daily, FlowType.WORKSTATION.value),
        (partial, FlowType.WORKSTATION.value),
        (failed, FlowType.WORKSTATION.value),
        (forwarded, FlowType.WORKFLOW.value),
    ]
    monkeypatch.setattr(backfill, "iter_history_messages", async_rows(rows))
    monkeypatch.setattr(backfill, "iter_task_results", async_rows([(linsight_version, 7, output_result, 999)]))
    monkeypatch.setattr(backfill, "record_session_deliveries", recorder := AsyncMock())
    object_time = AsyncMock(side_effect=lambda path: stat_time if path == linsight_path else None)

    summary = await backfill.backfill_historical_deliveries(
        3, public_bucket="public", tmp_bucket=BUCKET, storage_hosts=[HOST], object_time=object_time, apply=True
    )

    assert summary["unknown_time"] == 1
    by_message = {call.kwargs["message_id"]: call.kwargs for call in recorder.await_args_list}
    assert set(by_message) == {10, 22, 27, 30, 31, 999}
    assert by_message[10]["run_id"] == "report-node-execution"
    assert by_message[30]["asset_id"] == "workbench"
    assert by_message[999]["run_id"] == linsight_version
    assert all(call["tenant_id"] == 3 and not call["best_effort"] for call in by_message.values())
    assert [file.object_path for file in by_message[10]["files"]] == [WORKFLOW_PATH]
    assert [file.produced_at for file in by_message[10]["files"]] == [STAMP]
    assert [file.produced_at for file in by_message[22]["files"]] == [STAMP]
    assert [file.produced_at for file in by_message[30]["files"]] == [STAMP]
    assert [file.produced_at for file in by_message[999]["files"]] == [stat_time, None]


async def test_preview_does_not_write_and_prefers_recorded_production_time(monkeypatch):
    version = "d" * 32
    path = f"linsight/final_result/{version}/f00d0000.md"
    output = {"final_files": [{"file_url": path, "metadata": {"produced_at": STAMP.isoformat()}}]}
    monkeypatch.setattr(backfill, "iter_history_messages", async_rows([]))
    monkeypatch.setattr(backfill, "iter_task_results", async_rows([(version, 7, output, None)]))
    monkeypatch.setattr(backfill, "record_session_deliveries", recorder := AsyncMock())
    object_time = AsyncMock()

    summary = await backfill.backfill_historical_deliveries(
        3, public_bucket="public", tmp_bucket=BUCKET, storage_hosts=[HOST], object_time=object_time
    )

    recorder.assert_not_called()
    object_time.assert_not_called()
    assert summary["unknown_time"] == 0


async def test_three_users_persisted_session_outputs_reconcile_with_paginated_ledger(monkeypatch):
    from bisheng.company_board.domain.repositories import work_records
    from bisheng.database.models.assistant import Assistant
    from bisheng.database.models.department import Department
    from bisheng.database.models.flow import Flow, FlowStatus

    engine = create_async_engine("sqlite+aiosqlite://")
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    for repo in (repository, runtime, work_records):
        monkeypatch.setattr(repo, "get_async_db_session", sessions)
    register_tenant_filter_events()
    try:
        async with engine.begin() as db:
            for model in (
                MessageSession,
                ChatMessage,
                LinsightSessionVersion,
                Department,
                Assistant,
                Flow,
                BoardRuntimeEvent,
            ):
                await db.run_sync(model.__table__.create)
        receipt = {
            "name": "bisheng_code_interpreter",
            "status": "success",
            "content": json.dumps({"exitcode": 0, "file_list": [signed_url(EXECUTOR_URL)]}),
        }
        pdf_url = f"https://{HOST}/{BUCKET}/{'e' * 32}.pdf"
        reply = {
            "msg": f"[下载 PDF]({pdf_url})",
            "events": [
                {
                    "type": "tool_call",
                    "tool_name": "bisheng_code_interpreter",
                    "ended_at": int(STAMP.timestamp() * 1000),
                    "results": {"exitcode": 0, "file_list": [pdf_url]},
                }
            ],
        }
        conversations = [
            ("assistant", FlowType.ASSISTANT, 101),
            ("workflow", FlowType.WORKFLOW, 102),
            ("workbench", FlowType.WORKSTATION, 103),
        ]
        history = [
            message(1, "question", chat_id="assistant", user_id=101),
            message(2, "tool_result", json.dumps(receipt), chat_id="assistant", user_id=101),
            message(3, "answer", f"[下载表格]({EXECUTOR_PATH})", chat_id="assistant", user_id=101),
            message(
                4,
                "output_msg",
                json.dumps({"node_id": "Report-abc"}),
                chat_id="workflow",
                user_id=102,
                type="over",
                files=json.dumps([{"path": signed_url(WORKFLOW_PATH)}]),
            ),
            message(5, "agent_answer", json.dumps(reply), chat_id="workbench", user_id=103, type="end"),
        ]
        with tenant_execution_scope(3):
            async with sessions.begin() as db:
                db.add(Flow(id="app", tenant_id=3, name="验收工作流", status=FlowStatus.ONLINE.value))
                db.add_all(
                    [
                        MessageSession(chat_id=chat, tenant_id=3, flow_type=flow.value, user_id=person, flow_id="app")
                        for chat, flow, person in conversations
                    ]
                )
                db.add_all([ChatMessage(**vars(row)) for row in history])
            for apply in (False, True, True):
                stats = await backfill.backfill_historical_deliveries(
                    3,
                    public_bucket="public",
                    tmp_bucket=BUCKET,
                    storage_hosts=[HOST],
                    object_time=AsyncMock(return_value=None),
                    batch_size=2,
                    apply=apply,
                )
                assert stats == {"assistant": 1, "workflow": 1, "workbench": 1, "unknown_time": 0}
                # Original production time falls on 1 January in Beijing, despite the older message timestamps.
                page = await work_records.deliverable_page(
                    3, datetime(2025, 12, 31, 16), datetime(2026, 1, 1, 16), 0, 2
                )
                assert page["total"] == (3 if apply else 0)
            second_page = await work_records.deliverable_page(3, None, datetime(2026, 2, 1), 2, 2)
            details = page["data"] + second_page["data"]
            assert {(r["source"], r["format"]) for r in details} == {
                ("assistant", "xlsx"),
                ("workflow", "docx"),
                ("workbench", "pdf"),
            }
            assert next(r for r in details if r["source"] == "workflow")["employee_name"] == "验收工作流"
            assert {r["occurred_at"] for r in details} == {STAMP.isoformat()}
            assert sum(c["count"] for c in page["categories"]) == 3
    finally:
        await engine.dispose()


async def test_keyset_pages_scope_both_history_sources_and_replay_once(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    register_tenant_filter_events()
    monkeypatch.setattr(repository, "get_async_db_session", sessions)
    monkeypatch.setattr(runtime, "get_async_db_session", sessions)
    try:
        async with engine.begin() as connection:
            for model in (MessageSession, ChatMessage, LinsightSessionVersion, BoardRuntimeEvent):
                await connection.run_sync(model.__table__.create)

        own_task = "a" * 32
        other_task = "e" * 32
        service_account_task = "f" * 32
        outputs = [
            LinsightSessionVersion(
                id=key,
                session_id=chat_id,
                tenant_id=tenant,
                question="任务",
                user_id=7,
                output_result={
                    "final_files": [
                        # Older name-based keys can be overwritten and must stay undated.
                        {"file_url": f"linsight/final_result/{key}/结果.md", "file_id": "01234567"}
                    ]
                },
            )
            for key, chat_id, tenant in ((own_task, "p", 3), (other_task, "q", 4), (service_account_task, "r", 3))
        ]
        history = [
            ChatMessage(
                **vars(
                    message(
                        id,
                        "output_msg",
                        json.dumps({"node_id": "Report-12345"}),
                        chat_id=chat_id,
                        type="over",
                        files=json.dumps([{"path": signed_url(path), "name": "summary.docx"}]),
                        tenant_id=tenant_id,
                    )
                )
            )
            for id, chat_id, path, tenant_id in (
                (11, "a", WORKFLOW_PATH, 3),
                (12, "a", WORKFLOW_PATH.replace("aaa", "fff"), 3),
                (13, "a", WORKFLOW_PATH.replace("aaa", "ccc"), 4),
                (14, "b", WORKFLOW_PATH.replace("aaa", "ddd"), 4),
                (16, "s", WORKFLOW_PATH.replace("aaa", "eee"), 3),
            )
        ]
        history.append(
            ChatMessage(
                **vars(
                    message(
                        15,
                        "task",
                        "任务完成",
                        chat_id="p",
                        flow_id="",
                        type="over",
                        extra=json.dumps({"linsight_session_version_id": own_task}),
                    )
                )
            )
        )
        with bypass_tenant_filter():
            async with sessions.begin() as session:
                session.add_all(
                    [
                        MessageSession(
                            chat_id=chat_id, tenant_id=tenant, flow_type=flow.value, user_id=7, flow_id=asset
                        )
                        for chat_id, tenant, flow, asset in (
                            ("a", 3, FlowType.WORKFLOW, "app"),
                            ("b", 4, FlowType.WORKFLOW, "app"),
                            ("p", 3, FlowType.WORKSTATION, ""),
                            ("q", 4, FlowType.WORKSTATION, ""),
                        )
                    ]
                    + [
                        MessageSession(
                            chat_id=chat_id,
                            tenant_id=3,
                            flow_type=flow.value,
                            user_id=7,
                            flow_id=asset,
                            api_subject_type=subject_type,
                        )
                        for chat_id, flow, asset, subject_type in (
                            ("r", FlowType.WORKSTATION, "", "service_account"),
                            ("s", FlowType.WORKFLOW, "app", "public_v3"),
                        )
                    ]
                    + outputs
                    + history
                )

        object_time = AsyncMock()
        for apply in (False, True, True):
            summary = await backfill.backfill_historical_deliveries(
                3,
                public_bucket="public",
                tmp_bucket=BUCKET,
                storage_hosts=[HOST],
                object_time=object_time,
                batch_size=1,
                apply=apply,
            )
            assert summary == {"assistant": 0, "workflow": 2, "workbench": 1, "unknown_time": 1}
            with tenant_execution_scope(3):
                async with sessions() as session:
                    recorded = (await session.exec(select(BoardRuntimeEvent))).all()
            assert {(row.terminal_message_id, row.output_time_known) for row in recorded} == (
                {(11, True), (12, True), (15, False)} if apply else set()
            )
        object_time.assert_not_called()
    finally:
        await engine.dispose()
