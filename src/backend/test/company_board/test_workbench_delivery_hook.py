from datetime import UTC, datetime
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bisheng.chat_session.domain.session_subject import SessionSubject
from bisheng.company_board.domain.services import deliveries
from bisheng.core.config.settings import MinioConf
from bisheng.core.context.tenant import current_tenant_id, set_current_tenant_id
from bisheng.database.models.session import MessageSessionDao
from bisheng.linsight.domain import utils as linsight_utils
from bisheng.linsight.domain.models.linsight_session_version import LinsightSessionVersion
from bisheng.linsight.domain.task_exec import LinsightWorkflowTask
from bisheng.workstation.domain.services import chat_service
from bisheng.workstation.domain.services.workbench_deliveries import copied_workbench_deliveries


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
    file_dir = tmp_path / "session"
    file_dir.mkdir()
    task.file_dir = str(file_dir)
    task._state_manager = AsyncMock()
    task._state_manager.get_execution_tasks.return_value = [SimpleNamespace(session_version_id="version-1")]
    task._complete_session_pseudo_task = AsyncMock()
    task._converge_task_rows_on_completion = AsyncMock()
    task._persist_report_citations = AsyncMock()
    task._final_result = SimpleNamespace(answer="月度报告")
    task._last_assistant_text = "月度报告"
    task._partial_salvage = "已完成的分析"
    task._partial_error = RuntimeError("step ceiling")
    from bisheng.linsight.domain import task_exec as task_exec_module

    monkeypatch.setattr(task_exec_module, "task_round", AsyncMock(return_value=("version-1", None)))

    output = file_dir / "output"
    output.mkdir()
    if completion != "partial":
        (output / "月度报告.md").write_text("# 月度报告", encoding="utf-8")
        (output / "无法上传.md").write_text("# 无法上传", encoding="utf-8")
    scratch = file_dir / "scratch"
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


def test_workspace_copy_deduplicates_only_the_matching_publication_and_keeps_its_own_time():
    files = [
        {"workspace_file_id": "a", "file_name": "report.xlsx", "object_name": "chat/answers/report.xlsx"},
        {"workspace_file_id": "b", "file_name": "chart.svg", "object_name": "chat/answers/chart.svg"},
        {"file_name": "uncopied.md", "object_name": "workspace/output/uncopied.md"},
    ]
    events = {
        "a": {"publication_key": sha256(PUBLISHED.encode()).hexdigest(), "produced_at_ms": TOOL_FINISHED_MS},
        "b": {"produced_at_ms": TOOL_FINISHED_MS},
    }
    copies = copied_workbench_deliveries(files, events, "bisheng", [deliveries.SessionDelivery(PUBLISHED)])
    assert [(file.object_path, file.produced_at) for file in copies] == [
        ("/bisheng/chat/answers/chart.svg", datetime.fromtimestamp(TOOL_FINISHED_MS / 1000, tz=UTC))
    ]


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
    ("error", "stopped", "expected"),
    [
        (None, False, "success"),
        ({"name": "RuntimeError", "value": "failed"}, False, "failed"),
        (None, True, "cancelled"),
    ],
)
async def test_direct_projector_records_board_turn_for_verified_owner(monkeypatch, error, stopped, expected):
    from bisheng.common.services.config_service import settings
    from bisheng.company_board.domain.services import deliveries, workbench_observation
    from bisheng.workstation.domain.services import direct_run_turn, workbench_deliveries
    from bisheng.workstation.domain.services.run_projector_direct import DirectRunProjector

    daily = AsyncMock()
    record = AsyncMock()
    clock = object()
    monkeypatch.setattr(workbench_observation, "daily_receipt", daily)
    monkeypatch.setattr(deliveries, "record_session_deliveries", record)
    monkeypatch.setattr(type(settings), "get_minio_conf", lambda _: MinioConf(sharepoint="objects.test"))
    (tmp_path_file,) = [PUBLISHED]
    delivery = deliveries.SessionDelivery(tmp_path_file)
    monkeypatch.setattr(workbench_deliveries, "daily_chat_deliveries", lambda *a, **k: [delivery])

    subject = SessionSubject.natural_person(tenant_id=3, user_id=7)
    conversation = SimpleNamespace(
        chat_id="chat-1", user_id=7, tenant_id=3, api_subject_type=None, is_delete=False, name="报告"
    )
    projector = DirectRunProjector(
        run_id="run-1",
        conversation_id="chat-1",
        user_id=7,
        sender="model",
        subject=subject,
        conversation=conversation,
        question_message_id=51,
    )
    turn = direct_run_turn.open_turn("chat-1", "run-1")
    turn.observation = clock
    try:
        projector.final_msg = f"[测算表]({tmp_path_file})"
        projector.events = [_code_event([])]
        await projector._record_board_turn(SimpleNamespace(id=52, user_id=7), error=error, stopped=stopped)
    finally:
        direct_run_turn.close_turn("run-1", turn)

    daily.assert_awaited_once()
    assert daily.await_args.args[2:6] == (52, 51, expected, clock)
    call = record.await_args.kwargs
    assert call["source"] == "workbench" and call["asset_id"] == "workbench"
    assert (call["tenant_id"], call["user_id"], call["run_id"], call["message_id"]) == (3, 7, "52", 52)
    assert call["files"] == [delivery]


async def test_direct_projector_skips_board_turn_for_foreign_session(monkeypatch):
    from bisheng.company_board.domain.services import workbench_observation
    from bisheng.workstation.domain.services.run_projector_direct import DirectRunProjector

    daily = AsyncMock()
    monkeypatch.setattr(workbench_observation, "daily_receipt", daily)
    subject = SessionSubject.natural_person(tenant_id=3, user_id=7)
    conversation = SimpleNamespace(
        chat_id="chat-1", user_id=9, tenant_id=3, api_subject_type=None, is_delete=False, name="报告"
    )
    projector = DirectRunProjector(
        run_id="run-1",
        conversation_id="chat-1",
        user_id=7,
        sender="model",
        subject=subject,
        conversation=conversation,
        question_message_id=51,
    )
    await projector._record_board_turn(SimpleNamespace(id=52, user_id=7), error=None, stopped=False)
    daily.assert_not_awaited()
