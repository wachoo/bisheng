"""The one chat entry: who serves a ``/chat/completions`` request.

``stream_chat_completion`` is called by two endpoints, and both are served by
the unified runtime (``run_send.unified_send``, F004). The login-state endpoint
passes no ``session_subject`` and gets daily chat and deep research alike. The
Open API endpoint passes its ``session_subject``; its daily turn never mounts
skills and never runs as deep research (an Open API task goes through
``OpenTaskModeService``).

Downstream handlers are patched; the unit under test is the routing decision,
plus ``_to_linsight_submit`` (F035 Track J), the mapping the task submit core uses.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from bisheng.api.v1.schema.chat_schema import APIChatCompletion
from bisheng.workstation.domain.services import chat_service


def _data(task_mode: bool) -> APIChatCompletion:
    return APIChatCompletion(
        clientTimestamp="2026-06-15T00:00:00Z",
        conversationId="chat-1",
        model="m1",
        text="帮我写周报",
        task_mode=task_mode,
    )


@pytest.fixture
def patch_handlers(monkeypatch: pytest.MonkeyPatch):
    from bisheng.workstation.domain.services import run_send

    unified = AsyncMock(return_value="UNIFIED")
    monkeypatch.setattr(run_send, "unified_send", unified)
    return {"unified": unified}


@pytest.mark.parametrize("task_mode", [False, True])
async def test_login_state_request_goes_to_the_unified_send_entry(patch_handlers, task_mode):
    register = AsyncMock()
    data = _data(task_mode=task_mode)
    data.skills = ["morning-report"]

    result = await chat_service.stream_chat_completion(MagicMock(), data, MagicMock(), memory_register=register)

    assert result == "UNIFIED"
    call = patch_handlers["unified"].await_args
    # The request reaches the send entry as sent (skill selection included) with the memory hook.
    assert call.args[1] is data and call.args[1].skills == ["morning-report"]
    assert call.kwargs == {"memory_register": register}


@pytest.mark.parametrize("task_mode,explicit_spaces", [(False, [12]), (True, [12, 10])])
async def test_workstation_accepts_knowledge_spaces_selected_in_the_legacy_library_picker(
    monkeypatch, task_mode, explicit_spaces
):
    from bisheng.knowledge.domain.repositories.knowledge_compatibility_repository import (
        KnowledgeCompatibilityRepository,
    )
    from bisheng.workstation.api.endpoints import chat
    from bisheng.workstation.domain.schemas.chat import UseKnowledgeBaseParam

    async def resource_types(_self, ids):
        assert ids == [10, 11, 90]
        return {10: "knowledge_space", 11: "knowledge_library"}

    monkeypatch.setattr(KnowledgeCompatibilityRepository, "aresource_types", resource_types)
    stream = AsyncMock()
    monkeypatch.setattr(chat, "stream_chat_completion", stream)
    data = _data(task_mode)
    data.use_knowledge_base = UseKnowledgeBaseParam(
        organization_knowledge_ids=[10, 11, 90],
        knowledge_space_ids=explicit_spaces,
        knowledge_space_tag_filters={12: 9},
    )
    data.skills = ["PPT 制作"]

    await chat.chat_completions(MagicMock(), data, MagicMock())

    sent = stream.await_args.args[1]
    assert sent.use_knowledge_base.knowledge_space_ids == [12, 10]
    assert sent.use_knowledge_base.organization_knowledge_ids == [11, 90]
    assert sent.use_knowledge_base.knowledge_space_tag_filters == {12: 9}
    assert sent.skills == data.skills
    assert data.use_knowledge_base.organization_knowledge_ids == [10, 11, 90]


async def test_workstation_validates_the_space_limit_after_legacy_routing(monkeypatch):
    from fastapi.exceptions import RequestValidationError

    from bisheng.knowledge.domain.repositories.knowledge_compatibility_repository import (
        KnowledgeCompatibilityRepository,
    )
    from bisheng.workstation.api.endpoints import chat
    from bisheng.workstation.domain.schemas.chat import UseKnowledgeBaseParam

    monkeypatch.setattr(
        KnowledgeCompatibilityRepository, "aresource_types", AsyncMock(return_value={10: "knowledge_space"})
    )
    stream = AsyncMock()
    monkeypatch.setattr(chat, "stream_chat_completion", stream)
    data = _data(task_mode=True)
    data.use_knowledge_base = UseKnowledgeBaseParam(
        organization_knowledge_ids=[10],
        knowledge_space_ids=list(range(100, 150)),
    )

    with pytest.raises(RequestValidationError) as error:
        await chat.chat_completions(MagicMock(), data, MagicMock())

    assert error.value.errors()[0]["loc"] == ("body", "use_knowledge_base", "knowledge_space_ids")
    stream.assert_not_awaited()


async def test_open_api_request_goes_to_the_unified_send_entry_with_its_subject(patch_handlers):
    subject = MagicMock(name="session_subject")

    result = await chat_service.stream_chat_completion(
        MagicMock(), _data(task_mode=False), MagicMock(), session_subject=subject
    )

    assert result == "UNIFIED"
    call = patch_handlers["unified"].await_args
    # No memory hook: an Open API turn never uses long-term memory (F132 AC-10).
    assert call.kwargs == {"session_subject": subject}
    assert call.args[1].task_mode is False


def test_to_linsight_submit_maps_question_session_and_knowledge():
    """Sound field mapping: question + conversation + knowledge booleans.

    Tools/files are intentionally NOT mapped from daily-shaped fields — daily and
    task use different tool/file subsystems (flat ToolPayload vs grouped linsight
    tools; different upload buckets). Task-mode tools/files come from linsight-
    native selection (frontend TJ-6), not from these daily fields.
    """
    from bisheng.api.v1.schema.chat_schema import UseKnowledgeBaseParam

    data = APIChatCompletion(
        clientTimestamp="t",
        conversationId="chat-9",
        model="m",
        text="做个调研",
        task_mode=True,
        use_knowledge_base=UseKnowledgeBaseParam(
            personal_knowledge_enabled=True,
            organization_knowledge_ids=[1, 2],
        ),
    )

    submit = chat_service._to_linsight_submit(data)

    assert submit.question == "做个调研"
    assert submit.session_id == "chat-9"
    assert submit.personal_knowledge_enabled is True
    assert submit.org_knowledge_enabled is True  # derived from non-empty org ids


def test_to_linsight_submit_forwards_per_task_model():
    """The frontend-selected per-task model id must be forwarded, not dropped.

    Regression: _to_linsight_submit hard-coded model=None, so a task-mode turn
    always lost the selected model. _resolve_model then fell back to the tenant
    linsight_default_model_id and failed outright when that was unconfigured.
    """
    data = APIChatCompletion(clientTimestamp="t", conversationId="c", model="20", text="hi", task_mode=True)

    submit = chat_service._to_linsight_submit(data)

    assert submit.model == "20"


def test_to_linsight_submit_no_knowledge_defaults_false():
    data = APIChatCompletion(clientTimestamp="t", conversationId="c", model="m", text="hi", task_mode=True)

    submit = chat_service._to_linsight_submit(data)

    assert submit.org_knowledge_enabled is False
    assert submit.personal_knowledge_enabled is False


def test_to_linsight_submit_forwards_selected_skills():
    """The daily task-mode skill picker must reach the submit schema.

    Regression: _to_linsight_submit dropped skills entirely, so the stored SV had
    skills=None. That was masked while None meant "load all enabled skills"; once
    None means "no skills", an explicit pick that never arrived silently loaded
    nothing — the picker looked broken.
    """
    data = APIChatCompletion(
        clientTimestamp="t", conversationId="c", model="m", text="hi", task_mode=True, skills=["morning-report"]
    )

    submit = chat_service._to_linsight_submit(data)

    assert submit.skills == ["morning-report"]


def test_to_linsight_submit_no_skills_stays_none():
    data = APIChatCompletion(clientTimestamp="t", conversationId="c", model="m", text="hi", task_mode=True)

    submit = chat_service._to_linsight_submit(data)

    assert submit.skills is None


async def test_open_api_daily_turn_clears_stale_skill_selection(patch_handlers):
    data = _data(task_mode=False)
    data.skills = ["morning-report"]
    await chat_service.stream_chat_completion(MagicMock(), data, MagicMock(), session_subject=MagicMock())
    assert patch_handlers["unified"].await_args.args[1].skills == []
    assert data.skills == ["morning-report"]
