import importlib
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from bisheng.assistant.domain.services.assistant_turn import AssistantTurn
from bisheng.common.board_observation import observe_workflow_deliveries
from bisheng.common.constants.enums.telemetry import StatusEnum
from bisheng.company_board.domain.services.deliveries import SessionDelivery, session_delivery_events
from bisheng.core.context.tenant import tenant_execution_scope
from bisheng.tool.domain.services.executor import _observe_result
from bisheng.workflow.callback.event import OutputMsgData

# The shared test bootstrap may stub bisheng.worker without a package path.
if not isinstance(getattr(sys.modules.get("bisheng.worker"), "__path__", None), list):
    sys.modules["bisheng.worker"].__path__ = [str(Path(__file__).parents[2] / "bisheng" / "worker")]
redis_callback = importlib.import_module("bisheng.worker.workflow.redis_callback")


def test_format_and_time_are_taken_from_the_verified_file():
    local_time = datetime(2026, 12, 31, 23, 58, tzinfo=timezone(timedelta(hours=8)))
    files = [
        SessionDelivery("/tmp/a.pptx?signature=1", produced_at=local_time),
        SessionDelivery("/tmp/a.pptx?signature=2"),
        SessionDelivery("/tmp/b", filename="b.DOCX", mime_type="application/pdf"),
        SessionDelivery("/tmp/c", filename="file.unknown"),
        SessionDelivery("/tmp/d", mime_type="application/octet-stream"),
    ]
    events = session_delivery_events(
        source="workflow",
        tenant_id=1,
        user_id=2,
        asset_id="flow",
        run_id="run",
        files=files,
        message_id=3,
    )
    assert [event.output_category for event in events] == ["presentation", "pdf", "other", None]
    assert [event.output_format for event in events] == ["pptx", "pdf", "unknown", None]
    assert events[0].occurred_at == datetime(2026, 12, 31, 15, 58)
    assert events[0].output_time_known is True and events[1].output_time_known is False


async def test_workflow_records_saved_generated_outputs_and_ignores_echoes(monkeypatch):
    callback = object.__new__(redis_callback.RedisCallback)
    callback.workflow_id = "flow"
    callback.unique_id = "workflow-run"
    callback.chat_id = "chat"
    callback.user_id = 42
    callback.new_session = SimpleNamespace(tenant_id=19, user_id=42, api_subject_type=None)
    callback.delivery_receipts = AssistantTurn(("files.example.org",))
    callback.send_chat_response = Mock()
    callback.save_chat_message = Mock(return_value=7)
    record = AsyncMock()
    queued = []
    monkeypatch.setattr(redis_callback, "run_async_safe", queued.append)
    monkeypatch.setattr(redis_callback, "record_session_deliveries", record)
    now = datetime(2026, 12, 31, 15, 58, tzinfo=UTC)
    report = "/tmp/workflow/report/" + "b" * 32 + "/report.docx"
    data = OutputMsgData(unique_id="node-run", node_id="n1", name="Report", files=[{"path": report}])

    with tenant_execution_scope(19):
        callback.on_output_msg(data)
        assert queued == []
        callback.on_output_msg(data.model_copy(update={"generated_files_at": now}))
        callback.new_session.api_subject_type = "service_account"
        callback.on_output_msg(data.model_copy(update={"generated_files_at": now}))
        callback.save_chat_message.return_value = None
        callback.on_output_msg(data.model_copy(update={"generated_files_at": now}))

    assert len(queued) == 1
    await queued[0]
    record.assert_awaited_once_with(
        source="workflow",
        tenant_id=19,
        user_id=42,
        asset_id="flow",
        run_id="workflow-run",
        files=[SessionDelivery(report, produced_at=now)],
        message_id=7,
    )


def test_workflow_interpreter_receipt_matches_only_a_published_generated_object():
    turn = AssistantTurn(("files.example.org",))
    path = "/tmp/" + "c" * 32 + ".pdf"
    url = (
        f"https://files.example.org{path}?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Date=20261231T155958Z"
        "&X-Amz-Signature=" + "e" * 64
    )
    interpreter = SimpleNamespace(tool_key="bisheng_code_interpreter")
    with observe_workflow_deliveries(turn):
        _observe_result(interpreter, {}, StatusEnum.SUCCESS, {"error": None, "results": [], "file_list": [url]})
    assert turn.published_file_times(f"[Ref](https://elsewhere.example.org{path})") == {}
    expected = {path: datetime(2026, 12, 31, 15, 59, 58, tzinfo=UTC)}
    assert turn.published_file_times(f"[Generated PDF]({path})") == expected
    assert turn.published_file_times(f"Download {url}") == expected
    assert turn.published_file_times(f"`{url}`") == {}
