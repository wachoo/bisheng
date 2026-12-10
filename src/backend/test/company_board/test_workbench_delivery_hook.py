import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from langchain_core.messages import AIMessageChunk

from bisheng.chat_session.domain.session_subject import SessionSubject
from bisheng.company_board.domain.services import deliveries
from bisheng.core.config.settings import MinioConf
from bisheng.core.context.tenant import current_tenant_id, set_current_tenant_id
from bisheng.database.models.session import MessageSessionDao
from bisheng.linsight.domain import utils as linsight_utils
from bisheng.linsight.domain.models.linsight_session_version import LinsightSessionVersion
from bisheng.linsight.domain.task_exec import LinsightWorkflowTask
from bisheng.workstation.domain.schemas.chat import APIChatCompletion
from bisheng.workstation.domain.services import chat_service


@pytest.fixture
def recorder(monkeypatch):
    record = AsyncMock()
    monkeypatch.setattr(deliveries, "record_session_deliveries", record)
    return record


@pytest.mark.parametrize(
    ("completion", "api_subject_type"),
    [("success", None), ("direct_answer_completion", None), ("partial", None), ("success", "service_account")],
)
async def test_completed_task_records_formal_uploaded_results_for_users(
    monkeypatch, tmp_path, recorder, completion, api_subject_type
):
    task = LinsightWorkflowTask()
    task.file_dir = str(tmp_path)
    task._state_manager = AsyncMock()
    task._state_manager.get_execution_tasks.return_value = [SimpleNamespace(session_version_id="version-1")]
    task._complete_session_pseudo_task = AsyncMock()
    task._converge_task_rows_on_completion = AsyncMock()
    task._persist_report_citations = AsyncMock()
    task._final_result = SimpleNamespace(answer="月度报告")
    task._last_assistant_text = "月度报告"
    task._partial_salvage = "已完成的分析"
    task._partial_error = RuntimeError("step ceiling")

    output = tmp_path / "output"
    output.mkdir()
    if completion != "partial":
        (output / "月度报告.md").write_text("# 月度报告", encoding="utf-8")
        (output / "无法上传.md").write_text("# 无法上传", encoding="utf-8")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "draft.txt").write_text("internal", encoding="utf-8")
    uploaded = []

    async def put_object(*, bucket_name, object_name, file, **kwargs):
        if str(file).endswith("无法上传.md") and "final_result" in object_name:
            raise OSError("upload did not finish")
        uploaded.append(f"/{bucket_name}/{object_name}")

    monkeypatch.setattr(
        linsight_utils,
        "get_minio_storage",
        AsyncMock(return_value=SimpleNamespace(bucket="formal", put_object=put_object)),
    )

    async def persist_message(version):
        task._state_manager.set_session_version_info.assert_awaited_once_with(version)
        return SimpleNamespace(id=52, create_time=datetime(2025, 12, 31, tzinfo=UTC))

    monkeypatch.setattr(linsight_utils, "persist_task_turn_message", persist_message)
    monkeypatch.setattr(
        MessageSessionDao,
        "async_get_one",
        AsyncMock(
            return_value=SimpleNamespace(tenant_id=3, user_id=7, api_subject_type=api_subject_type, is_delete=False)
        ),
    )
    version = LinsightSessionVersion(id="version-1", session_id="chat-1", user_id=7, question="写报告", tenant_id=3)
    started = datetime.now(UTC)
    token = set_current_tenant_id(3)
    try:
        await getattr(
            task,
            f"_handle_task_{completion}"
            if completion != "direct_answer_completion"
            else "_handle_direct_answer_completion",
        )(version)
    finally:
        current_tenant_id.reset(token)

    if api_subject_type:
        recorder.assert_not_awaited()
        return
    recorder.assert_awaited_once()
    call = recorder.await_args.kwargs
    assert {key: call[key] for key in ("source", "tenant_id", "user_id", "asset_id", "run_id", "message_id")} == {
        "source": "workbench",
        "tenant_id": 3,
        "user_id": 7,
        "asset_id": "workbench",
        "run_id": "version-1",
        "message_id": 52,
    }
    (delivery,) = call["files"]
    assert delivery.filename == ("报告.md" if completion == "partial" else "月度报告.md")
    assert delivery.object_path in uploaded
    assert delivery.object_path.startswith("/formal/linsight/final_result/version-1/")
    assert started <= delivery.produced_at <= datetime.now(UTC)
    (saved_file,) = version.output_result["final_files"]
    assert saved_file["file_url"] == delivery.object_path.removeprefix("/formal/")


PUBLISHED = "/tmp-dir/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.xlsx"
UNUSED = "/tmp-dir/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.xlsx"
FOREIGN = "/tmp-dir/cccccccccccccccccccccccccccccccc.xlsx"
TOOL_FINISHED_MS = 1_798_000_000_123


def _code_event(urls, *, status=0, error=None, name=chat_service.CODE_INTERPRETER_TOOL_KEY):
    return {
        "type": "tool_call",
        "tool_name": name,
        "error": error,
        "ended_at": TOOL_FINISHED_MS,
        "results": {"exitcode": status, "log": "", "file_list": urls},
    }


@pytest.mark.parametrize(
    "answer",
    [
        f"[测算表]({PUBLISHED}?new=1)",
        f"下载：[测算表][report]\n\n[report]: https://objects.test{PUBLISHED}?new=1",  # noqa: RUF001
        f"下载：https://objects.test{PUBLISHED}?new=1",  # noqa: RUF001
    ],
)
def test_daily_files_require_a_saved_download_matching_a_successful_tool_receipt(answer):
    from bisheng.workstation.domain.services.workbench_deliveries import daily_chat_deliveries

    events = [_code_event([f"https://objects.test{PUBLISHED}?old=1", f"https://objects.test{UNUSED}?private=1"])]
    (delivery,) = daily_chat_deliveries(
        {"msg": answer, "events": events}, tmp_bucket="tmp-dir", storage_hosts=("objects.test",)
    )
    assert delivery.object_path == PUBLISHED
    assert delivery.produced_at == datetime.fromtimestamp(TOOL_FINISHED_MS / 1000, tz=UTC)


def test_daily_files_ignore_unrelated_and_unrendered_links():
    from bisheng.workstation.domain.services.workbench_deliveries import daily_chat_deliveries

    msg = "\n".join(
        (
            f"[external](https://unrelated.test{PUBLISHED})",
            f"[foreign-receipt]({FOREIGN})",
            f"`[code]({PUBLISHED})`",
            f"```md\n[fenced]({PUBLISHED})\n```",
            f"\n[failed-tool]({UNUSED})",
            f"[unrelated-tool]({UNUSED})",
        )
    )
    events = [
        _code_event([f"https://objects.test{PUBLISHED}", f"https://unrelated.test{FOREIGN}"]),
        _code_event([f"https://objects.test{UNUSED}"], status=1),
        _code_event([f"https://objects.test{UNUSED}"], name="web_search"),
    ]
    assert (
        daily_chat_deliveries({"msg": msg, "events": events}, tmp_bucket="tmp-dir", storage_hosts=("objects.test",))
        == []
    )


def test_daily_delivery_timestamp_uses_the_original_presign_after_upload():
    from bisheng.workstation.domain.services.workbench_deliveries import daily_chat_deliveries

    signature = "a" * 64
    event = _code_event(
        [
            f"https://objects.test{PUBLISHED}?X-Amz-Date=20251231T155959Z"
            f"&X-Amz-Signature={signature}&X-Amz-Algorithm=AWS4-HMAC-SHA256"
        ]
    )
    (delivery,) = daily_chat_deliveries(
        {"msg": f"[测算表]({PUBLISHED}?X-Amz-Date=20260101T000000Z)", "events": [event]},
        tmp_bucket="tmp-dir",
        storage_hosts=("objects.test",),
    )
    assert delivery.produced_at == datetime(2025, 12, 31, 15, 59, 59, tzinfo=UTC)


@pytest.mark.parametrize("error", [None, {"name": "RuntimeError", "value": "interpreter failed"}])
def test_daily_e2b_images_require_a_successful_upload_receipt(error):
    from bisheng.workstation.domain.services.workbench_deliveries import daily_chat_deliveries

    image = "/tmp-dir/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.png"
    event = _code_event([])
    event["results"] = {"results": [], "error": error, "file_list": [f"https://objects.test{image}?signed=1"]}
    files = daily_chat_deliveries(
        {"msg": f"![生成的图表]({image})", "events": [event]}, tmp_bucket="tmp-dir", storage_hosts=("objects.test",)
    )
    assert [file.object_path for file in files] == ([image] if error is None else [])


@pytest.mark.parametrize(
    ("interrupt", "caller_owns_session", "caller_kind"),
    [
        (False, True, None),
        (True, True, None),
        (False, False, None),
        (False, True, "user"),
        (False, True, "service_account"),
    ],
)
async def test_daily_turn_records_files_for_the_verified_owner(
    monkeypatch, recorder, interrupt, caller_owns_session, caller_kind
):
    terminal = AsyncMock(wraps=chat_service.daily_receipt)
    monkeypatch.setattr(
        "bisheng.company_board.domain.services.workbench_observation.workbench_department",
        AsyncMock(side_effect=ValueError("database URL is unavailable")),
    )
    monkeypatch.setattr(chat_service, "daily_receipt", terminal)
    subject = None
    if caller_kind == "user":
        subject = SessionSubject.natural_person(tenant_id=3, user_id=7)
    elif caller_kind == "service_account":
        subject = SessionSubject.service_account(
            tenant_id=3, service_account_id=42, resource_owner_user_id=7, external_user_id="ext"
        )
    conversation = SimpleNamespace(
        chat_id="chat-1",
        user_id=7 if caller_owns_session else 9,
        tenant_id=3,
        api_subject_type=caller_kind if caller_kind == "service_account" else None,
        api_subject_id=42,
        external_user_id="ext",
        is_delete=False,
        name="报告",
    )
    row = SimpleNamespace(id=51)
    monkeypatch.setattr(
        chat_service,
        "_agent_initialize_chat",
        AsyncMock(
            return_value=(
                SimpleNamespace(systemPrompt=""),
                conversation,
                row,
                MagicMock(),
                SimpleNamespace(displayName="model"),
                False,
            )
        ),
    )
    monkeypatch.setattr("bisheng.common.image_view.loop.image_view_configured", AsyncMock(return_value=False))
    monkeypatch.setattr(chat_service, "_resolve_user_kb_selection", AsyncMock(return_value=[]))
    monkeypatch.setattr(chat_service.DailyCitationScope, "load", AsyncMock())
    monkeypatch.setattr(chat_service, "_process_agent_files", AsyncMock(return_value=("", [], [])))
    tool = SimpleNamespace(name=chat_service.CODE_INTERPRETER_TOOL_KEY)
    monkeypatch.setattr(chat_service, "_prepare_tools", AsyncMock(return_value=([tool], [])))
    monkeypatch.setattr(chat_service, "_get_history_max_tokens", AsyncMock(return_value=4096))
    monkeypatch.setattr(chat_service.WorkStationService, "get_chat_history", AsyncMock(return_value=[]))
    monkeypatch.setattr(chat_service.DepartmentFlowService, "resolve_limit_and_dept", AsyncMock(return_value=(0, None)))
    monkeypatch.setattr(chat_service, "save_message_citations", AsyncMock())
    monkeypatch.setattr(chat_service, "save_message_citations_sync", MagicMock())
    monkeypatch.setattr(chat_service, "log_telemetry_events", AsyncMock())
    monkeypatch.setattr(chat_service.SensitiveWordPolicyService, "evaluate_workbench_user_text", lambda *_: None)
    monkeypatch.setattr(chat_service.SensitiveWordPolicyService, "is_workbench_content_safety_active", lambda *_: False)
    from bisheng.common.services.config_service import settings

    monkeypatch.setattr(type(settings), "get_minio_conf", lambda _: MinioConf(sharepoint="objects.test"))

    class Agent:
        async def astream_events(self, *_args, **_kwargs):
            name = chat_service.CODE_INTERPRETER_TOOL_KEY
            yield {"event": "on_tool_start", "name": name, "run_id": "r1", "data": {"input": {}}}
            receipt = {"exitcode": 0, "log": "", "file_list": [f"https://objects.test{PUBLISHED}?signed=1"]}
            yield {"event": "on_tool_end", "name": name, "run_id": "r1", "data": {"output": receipt}}
            yield {"event": "on_chat_model_stream", "data": {"chunk": AIMessageChunk(content=f"[测算表]({PUBLISHED})")}}
            if interrupt:
                raise asyncio.CancelledError

    monkeypatch.setattr(chat_service, "VisionToolBindWrapper", MagicMock())
    monkeypatch.setattr(chat_service, "build_workstation_loop", AsyncMock(return_value=(Agent(), {})))
    saved = []

    def insert(row):
        row.id = 52
        saved.append(row)
        return row

    monkeypatch.setattr(chat_service.ChatMessageDao, "ainsert_one", AsyncMock(side_effect=insert))
    monkeypatch.setattr(chat_service.ChatMessageDao, "insert_one", MagicMock(side_effect=insert))

    async def record(**kwargs):
        assert saved[0].id == kwargs["message_id"]
        assert json.loads(saved[0].message)["msg"] == f"[测算表]({PUBLISHED})"

    recorder.side_effect = record
    data = APIChatCompletion(
        clientTimestamp="2026-12-08T00:00:00Z", conversationId="chat-1", model="m1", text="生成表格"
    )
    response = await chat_service.stream_chat_completion(
        MagicMock(), data, SimpleNamespace(user_id=7, tenant_id=3), session_subject=subject
    )

    async def drain():
        return [chunk async for chunk in response.body_iterator]

    if interrupt:
        with pytest.raises(asyncio.CancelledError):
            await drain()
        await asyncio.sleep(0)
    else:
        assert any('"final": true' in chunk for chunk in await drain())

    if not caller_owns_session or caller_kind == "service_account":
        recorder.assert_not_awaited()
        terminal.assert_not_awaited()
        return
    terminal.assert_awaited_once()
    assert terminal.await_args.args[2:5] == (52, 51, "cancelled" if interrupt else "success")
    recorder.assert_awaited_once()
    call = recorder.await_args.kwargs
    assert {key: call[key] for key in ("source", "tenant_id", "user_id", "asset_id", "run_id", "message_id")} == {
        "source": "workbench",
        "tenant_id": 3,
        "user_id": 7,
        "asset_id": "workbench",
        "run_id": "52",
        "message_id": 52,
    }
    (delivery,) = call["files"]
    assert delivery.object_path == PUBLISHED
