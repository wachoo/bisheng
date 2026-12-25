"""F125 (T003 / T009): knowledge_space_scopes propagation through task submit, resume, continue, and tool calls."""

from __future__ import annotations

import json
import types
from unittest.mock import AsyncMock, MagicMock

import pytest
from langchain_core.documents import Document

from bisheng.citation.domain.services.linsight_citation_scope import LinsightCitationScope
from bisheng.core.context.tenant import current_tenant_id
from bisheng.database.models.message import ChatMessageDao
from bisheng.database.models.session import MessageSession, MessageSessionDao
from bisheng.knowledge.domain.models.knowledge import KnowledgeDao, KnowledgeTypeEnum
from bisheng.knowledge.domain.schemas.knowledge_scope import (
    KnowledgeScope,
    normalize_knowledge_space_scopes,
    scopes_for_space,
    to_knowledge_scope_models,
)
from bisheng.linsight.domain import utils as linsight_execute_utils
from bisheng.linsight.domain.models.linsight_session_version import (
    KNOWLEDGE_SPACE_SCOPES_KEY,
    LinsightSessionVersion,
    LinsightSessionVersionDao,
    get_knowledge_space_scopes,
)
from bisheng.linsight.domain.schemas.linsight_schema import LinsightQuestionSubmitSchema
from bisheng.linsight.domain.services import workbench_impl
from bisheng.linsight.domain.services.unattended_run import OPEN_API_CHANNEL, is_unattended_run
from bisheng.linsight.domain.task_exec import LinsightWorkflowTask
from bisheng.permission.domain.services.permission_action_service import PermissionActor
from bisheng.tool.domain.langchain.linsight_knowledge import SearchKnowledgeBase
from bisheng.workstation.domain.schemas.chat import APIChatCompletion, UseKnowledgeBaseParam
from bisheng.workstation.domain.services import task_submit_service
from bisheng.workstation.domain.services.workstation_service import WorkStationService


@pytest.fixture
def submit_io(monkeypatch: pytest.MonkeyPatch):
    async def _config_off(self):
        return {}

    monkeypatch.setattr(type(task_submit_service.settings), "aget_all_config", _config_off)
    captured: dict = {"versions": []}

    async def _insert_session(_cls, data: MessageSession):
        captured["session"] = data
        return data

    async def _insert_version(_cls, data: LinsightSessionVersion):
        captured["versions"].append(data)
        return data

    monkeypatch.setattr(MessageSessionDao, "async_insert_one", classmethod(_insert_session))
    monkeypatch.setattr(LinsightSessionVersionDao, "insert_one", classmethod(_insert_version))
    monkeypatch.setattr(ChatMessageDao, "ainsert_one", classmethod(AsyncMock(side_effect=lambda _c, m: m)))
    monkeypatch.setattr(
        workbench_impl, "promote_chat_attachments", AsyncMock(side_effect=lambda files, *_a, **_kw: files)
    )
    monkeypatch.setattr(workbench_impl.telemetry_service, "log_event", AsyncMock())
    monkeypatch.setattr(linsight_execute_utils, "persist_task_turn_message", AsyncMock())
    monkeypatch.setattr(linsight_execute_utils, "enqueue_session_for_execution", AsyncMock())
    return captured


def _user(user_id: int = 7):
    user = MagicMock()
    user.user_id = user_id
    return user


# ---------------------------------------------------------------------------
# 1. Schema validation & KnowledgeScope Pydantic model interop
# ---------------------------------------------------------------------------
def test_schema_syncs_space_ids_and_rejects_malformed_scopes():
    scopes = [
        KnowledgeScope(space_id=10, type="folder", node_id=42),
        KnowledgeScope(space_id=10, type="folder", node_id=42),  # duplicate
        KnowledgeScope(space_id=20, type="space"),
    ]
    submit = LinsightQuestionSubmitSchema(
        question="q",
        knowledge_space_ids=[10, 20, 999],  # 999 must be dropped when explicit scopes exist
        knowledge_space_scopes=scopes,
    )
    assert submit.knowledge_space_scopes == [
        {"space_id": 10, "type": "folder", "node_id": 42},
        {"space_id": 20, "type": "space"},
    ]
    assert submit.knowledge_space_ids == [10, 20]

    empty = LinsightQuestionSubmitSchema(question="q", knowledge_space_ids=[999], knowledge_space_scopes=[])
    assert empty.knowledge_space_scopes == []
    assert empty.knowledge_space_ids == []

    legacy = LinsightQuestionSubmitSchema(question="q", knowledge_space_ids=[999], knowledge_space_scopes=None)
    assert legacy.knowledge_space_scopes is None
    assert legacy.knowledge_space_ids == [999]

    with pytest.raises(ValueError):
        LinsightQuestionSubmitSchema(question="q", knowledge_space_scopes=[{"space_id": 10, "type": "folder"}])
    with pytest.raises(ValueError):
        LinsightQuestionSubmitSchema(
            question="q", knowledge_space_scopes=[{"space_id": 10, "type": "space", "node_id": 1}]
        )
    with pytest.raises(ValueError):
        normalize_knowledge_space_scopes([{"space_id": 0, "type": "space"}])
    with pytest.raises(ValueError):
        normalize_knowledge_space_scopes([{"space_id": True, "type": "space"}])

    models = to_knowledge_scope_models(submit.knowledge_space_scopes)
    assert models == [
        KnowledgeScope(space_id=10, type="folder", node_id=42),
        KnowledgeScope(space_id=20, type="space"),
    ]
    assert scopes_for_space(submit.knowledge_space_scopes, 10) == [
        KnowledgeScope(space_id=10, type="folder", node_id=42)
    ]
    assert scopes_for_space(submit.knowledge_space_scopes, 999) == []
    assert scopes_for_space(None, 10) is None


# ---------------------------------------------------------------------------
# 2. Task submit persistence (explicit scopes, empty [], legacy None, Open API)
# ---------------------------------------------------------------------------
async def test_submit_task_turn_persists_explicit_scopes_and_excludes_extra_spaces(
    submit_io, monkeypatch: pytest.MonkeyPatch
):
    selected = AsyncMock(return_value=[])
    monkeypatch.setattr("bisheng.knowledge.domain.services.selected_knowledge.selected_knowledge", selected)
    monkeypatch.setattr(
        "bisheng.permission.application.identity.resolve_permission_actor", AsyncMock(return_value="actor")
    )

    ukb = UseKnowledgeBaseParam(
        knowledge_space_ids=[10, 99],  # 99 is a stale/default space that must NOT leak
        knowledge_space_scopes=[KnowledgeScope(space_id=10, type="folder", node_id=42)],
    )
    req = APIChatCompletion(clientTimestamp="0", model="7", text="q", task_mode=True, use_knowledge_base=ukb)

    _, version = await task_submit_service.submit_task_turn(req, _user())

    assert version.knowledge_space_ids == [10]
    assert get_knowledge_space_scopes(version) == [{"space_id": 10, "type": "folder", "node_id": 42}]
    assert is_unattended_run(version) is False
    selected.assert_awaited_once()
    assert selected.await_args.args[1:] == (None, [10])
    assert selected.await_args.kwargs == {"actor": "actor"}


async def test_submit_task_turn_explicit_empty_scopes_means_zero_spaces(
    submit_io, monkeypatch: pytest.MonkeyPatch
):
    selected = AsyncMock(return_value=[])
    monkeypatch.setattr("bisheng.knowledge.domain.services.selected_knowledge.selected_knowledge", selected)
    monkeypatch.setattr(
        "bisheng.permission.application.identity.resolve_permission_actor", AsyncMock(return_value="actor")
    )

    ukb = UseKnowledgeBaseParam(knowledge_space_ids=[99], knowledge_space_scopes=[])
    req = APIChatCompletion(clientTimestamp="0", model="7", text="q", task_mode=True, use_knowledge_base=ukb)

    _, version = await task_submit_service.submit_task_turn(req, _user())

    assert version.knowledge_space_ids == []
    assert get_knowledge_space_scopes(version) == []
    assert version.api_meta == {KNOWLEDGE_SPACE_SCOPES_KEY: []}
    selected.assert_not_awaited()


async def test_submit_task_turn_preserves_open_api_meta_alongside_scopes(
    submit_io, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        "bisheng.knowledge.domain.services.selected_knowledge.selected_knowledge", AsyncMock(return_value=[])
    )
    monkeypatch.setattr(
        "bisheng.permission.application.identity.resolve_permission_actor", AsyncMock(return_value="actor")
    )

    ukb = UseKnowledgeBaseParam(
        knowledge_space_ids=[10],
        knowledge_space_scopes=[KnowledgeScope(space_id=10, type="file", node_id=63)],
    )
    req = APIChatCompletion(clientTimestamp="0", model="7", text="q", task_mode=True, use_knowledge_base=ukb)

    _, version = await task_submit_service.submit_task_turn(
        req, _user(), api_meta={"channel": OPEN_API_CHANNEL, "credential_id": 5}
    )

    assert is_unattended_run(version) is True
    assert version.api_meta["credential_id"] == 5
    assert get_knowledge_space_scopes(version) == [{"space_id": 10, "type": "file", "node_id": 63}]


# ---------------------------------------------------------------------------
# 3. Worker resolution, tenant context, resume & continue propagation
# ---------------------------------------------------------------------------
async def test_worker_resolves_only_scoped_spaces_and_respects_empty_scopes(monkeypatch: pytest.MonkeyPatch):
    actor = types.SimpleNamespace(fga_subject="user:7", current_tenant_id=1)
    monkeypatch.setattr(
        "bisheng.knowledge.domain.services.selected_knowledge.task_user_actor", AsyncMock(return_value=actor)
    )
    selected = AsyncMock(
        return_value=[types.SimpleNamespace(id=10, type=KnowledgeTypeEnum.SPACE.value, name="S10", description="")]
    )
    monkeypatch.setattr("bisheng.knowledge.domain.services.selected_knowledge.selected_knowledge", selected)

    sv_scoped = types.SimpleNamespace(
        tenant_id=1,
        user_id=7,
        organization_knowledge_ids=[200],  # ignored when explicit knowledge_space_scopes is set
        knowledge_space_ids=[10, 99],  # 99 must be ignored because scopes only allow 10
        api_meta={KNOWLEDGE_SPACE_SCOPES_KEY: [{"space_id": 10, "type": "folder", "node_id": 42}]},
    )
    task = LinsightWorkflowTask.__new__(LinsightWorkflowTask)
    assert await task._resolve_allowed_knowledge_ids(sv_scoped) == {"10"}
    selected.assert_awaited_once_with(actor, [], [10], actor=actor, route_by_actual_type=True)

    # Explicit empty scopes exclude ALL spaces and org KBs -> empty whitelist, no selected_knowledge call.
    selected.reset_mock()
    sv_empty = types.SimpleNamespace(
        tenant_id=1,
        user_id=7,
        organization_knowledge_ids=[200],
        knowledge_space_ids=[10],
        api_meta={KNOWLEDGE_SPACE_SCOPES_KEY: []},
    )
    assert await task._resolve_allowed_knowledge_ids(sv_empty) == set()
    selected.assert_not_awaited()

    # Legacy knowledge_space_scopes=None keeps both org KBs and knowledge_space_ids.
    selected.reset_mock()
    selected.return_value = [
        types.SimpleNamespace(id=200, type=KnowledgeTypeEnum.NORMAL.value, name="Org", description=""),
        types.SimpleNamespace(id=10, type=KnowledgeTypeEnum.SPACE.value, name="S10", description=""),
    ]
    sv_legacy = types.SimpleNamespace(
        tenant_id=1,
        user_id=7,
        organization_knowledge_ids=[200],
        knowledge_space_ids=[10],
        api_meta=None,
    )
    assert await task._resolve_allowed_knowledge_ids(sv_legacy) == {"10", "200"}
    selected.assert_awaited_once_with(actor, [200], [10], actor=actor, route_by_actual_type=True)


async def test_resume_and_continue_attach_persisted_scopes_to_tool_and_restore_tenant(
    monkeypatch: pytest.MonkeyPatch,
):
    """AC-08 / T009: resume and continue rebuild SearchKnowledgeBase with persisted scopes under restored tenant."""
    persisted_scopes = [{"space_id": 10, "type": "folder", "node_id": 42}]
    session_model = types.SimpleNamespace(
        id="sv-1",
        session_id="chat-1",
        tenant_id=5,
        user_id=7,
        organization_knowledge_ids=[],
        knowledge_space_ids=[10],
        api_meta={KNOWLEDGE_SPACE_SCOPES_KEY: persisted_scopes},
        tools=[],
        model=None,
        skills=None,
        skill_snapshot=None,
    )

    monkeypatch.setattr(LinsightSessionVersionDao, "get_by_id", classmethod(AsyncMock(return_value=session_model)))
    task = LinsightWorkflowTask.__new__(LinsightWorkflowTask)
    token = await task._restore_tenant_context("sv-1", task_tenant_id=5)
    try:
        assert current_tenant_id.get() == 5

        # Exercise real _create_agent wiring directly against mocked agent_factory + citation_scope.
        monkeypatch.setattr("bisheng.linsight.domain.task_exec.get_minio_storage", AsyncMock(return_value=object()))
        monkeypatch.setattr(
            type(task_submit_service.settings),
            "aget_linsight_conf",
            AsyncMock(return_value=types.SimpleNamespace(citation_handles_enabled=False)),
        )
        monkeypatch.setattr(LinsightCitationScope, "load", AsyncMock())
        monkeypatch.setattr(LinsightCitationScope, "pin_contract", AsyncMock())
        monkeypatch.setattr(
            "bisheng.workstation.domain.services.custom_system_prompt.custom_system_prompt",
            AsyncMock(return_value=None),
        )
        create_agent_mock = AsyncMock(return_value=object())
        monkeypatch.setattr(
            "bisheng.linsight.domain.task_exec.create_linsight_agent",
            create_agent_mock,
        )
        task.file_dir = "/tmp/fake"
        task.llm = object()
        task._turn_budget = {}
        task._context_window = {}
        task._model_facts = {}
        task._knowledge_actor = PermissionActor(user_id=7, current_tenant_id=5)
        task._provision_session_skills = AsyncMock(
            return_value=types.SimpleNamespace(copied=[], failed=[], materialized_names=[], snapshot=[])
        )
        task._memory_round = MagicMock(return_value=types.SimpleNamespace(prompt=MagicMock(return_value=None)))

        # Drive BOTH _resume_workflow and _continue_workflow through real _create_agent.
        task._update_session_status = AsyncMock()
        task._begin_memory_round = AsyncMock()
        task._get_llm = AsyncMock(return_value=object())
        task._get_round_llm = AsyncMock(return_value=object())
        task._merge_run_uploads = AsyncMock()
        task._sync_workspace_originals = AsyncMock()
        task._generate_tools = AsyncMock(side_effect=lambda *_: [])
        task._resolve_allowed_knowledge_ids = AsyncMock(return_value={"10"})
        task._knowledge_search_user = AsyncMock(return_value=_user())
        task._check_termination = MagicMock()
        task._drive_resume = AsyncMock()
        task._drive_continue = AsyncMock()
        task._handle_task_completion = AsyncMock()
        task._state_manager = types.SimpleNamespace(restamp_clarify_answers=AsyncMock())

        await task._resume_workflow(session_model, {"answer": "go"})
        await task._continue_workflow(session_model, "follow up")

        assert create_agent_mock.await_count == 2
        for call in create_agent_mock.await_args_list:
            passed_tools = call.kwargs.get("tools") or call.args[2]
            kb_tools = [t for t in passed_tools if isinstance(t, SearchKnowledgeBase)]
            assert len(kb_tools) == 1
            assert kb_tools[0].allowed_knowledge_ids == {"10"}
            assert kb_tools[0].knowledge_space_scopes == persisted_scopes
            assert kb_tools[0].knowledge_actor is task._knowledge_actor
    finally:
        current_tenant_id.reset(token)


# ---------------------------------------------------------------------------
# 4. SearchKnowledgeBase tool enforcement & UseKnowledgeBaseParam forwarding
# ---------------------------------------------------------------------------
async def test_tool_forwards_only_target_space_scopes_as_pydantic_models(monkeypatch: pytest.MonkeyPatch):
    query_mock = AsyncMock(return_value=([], [Document(page_content="hit", metadata={"document_id": 1})], []))
    monkeypatch.setattr(WorkStationService, "queryChunksFromDB", query_mock)
    monkeypatch.setattr(
        KnowledgeDao,
        "aquery_by_id",
        AsyncMock(return_value=types.SimpleNamespace(id=10, type=KnowledgeTypeEnum.SPACE.value, name="Finance")),
    )
    monkeypatch.setattr(SearchKnowledgeBase, "format_documents", AsyncMock(return_value='{"状态": "成功"}'))

    tool = SearchKnowledgeBase(
        allowed_knowledge_ids={"10", "20"},
        login_user=_user(),
        knowledge_space_scopes=[
            {"space_id": 10, "type": "folder", "node_id": 42},
            {"space_id": 20, "type": "file", "node_id": 99},
        ],
    )

    result = await tool.ainvoke({"query": "报销制度", "knowledge_id": "10", "limit": 2})

    assert json.loads(result)["状态"] == "成功"
    selection = query_mock.await_args.args[1]
    assert selection.knowledge_space_ids == [10]
    assert selection.organization_knowledge_ids == []
    assert selection.knowledge_space_scopes == [KnowledgeScope(space_id=10, type="folder", node_id=42)]


async def test_tool_rejects_out_of_scope_space_even_if_in_whitelist(monkeypatch: pytest.MonkeyPatch):
    query_mock = AsyncMock(return_value=([], [], []))
    selected_mock = AsyncMock(return_value=[])
    monkeypatch.setattr(WorkStationService, "queryChunksFromDB", query_mock)
    monkeypatch.setattr("bisheng.knowledge.domain.services.selected_knowledge.selected_knowledge", selected_mock)
    monkeypatch.setattr(
        KnowledgeDao,
        "aquery_by_id",
        AsyncMock(return_value=types.SimpleNamespace(id=99, type=KnowledgeTypeEnum.SPACE.value, name="Secret")),
    )

    # Space 99 is NOT in knowledge_space_scopes -> must be rejected before retrieval.
    tool = SearchKnowledgeBase(
        allowed_knowledge_ids={"10", "99"},
        login_user=_user(),
        knowledge_actor=PermissionActor(user_id=7, current_tenant_id=1),
        knowledge_space_scopes=[{"space_id": 10, "type": "folder", "node_id": 42}],
    )
    raw = await tool.ainvoke({"query": "secret", "knowledge_id": "99"})
    assert json.loads(raw)["状态"] == "无权限"
    query_mock.assert_not_awaited()
    selected_mock.assert_not_awaited()

    # Empty scopes [] reject ANY knowledge space.
    tool_empty = SearchKnowledgeBase(
        allowed_knowledge_ids={"99"},
        login_user=_user(),
        knowledge_space_scopes=[],
    )
    raw_empty = await tool_empty.ainvoke({"query": "secret", "knowledge_id": "99"})
    assert json.loads(raw_empty)["状态"] == "无权限"
    query_mock.assert_not_awaited()


async def test_tool_rejects_all_searches_when_space_scopes_is_empty_and_keeps_legacy_none(
    monkeypatch: pytest.MonkeyPatch,
):
    query_mock = AsyncMock(return_value=([], [Document(page_content="org hit", metadata={"document_id": 1})], []))
    monkeypatch.setattr(WorkStationService, "queryChunksFromDB", query_mock)
    monkeypatch.setattr(
        KnowledgeDao,
        "aquery_by_id",
        AsyncMock(return_value=types.SimpleNamespace(id=200, type=KnowledgeTypeEnum.NORMAL.value, name="OrgKB")),
    )
    monkeypatch.setattr(SearchKnowledgeBase, "format_documents", AsyncMock(return_value='{"状态": "成功"}'))

    # Explicit empty knowledge_space_scopes=[] forbids searching any knowledge source.
    tool_empty = SearchKnowledgeBase(
        allowed_knowledge_ids={"200"},
        login_user=_user(),
        knowledge_space_scopes=[],
    )
    raw_empty = await tool_empty.ainvoke({"query": "policy", "knowledge_id": "200"})
    assert json.loads(raw_empty)["状态"] == "无权限"
    query_mock.assert_not_awaited()

    # Legacy knowledge_space_scopes=None keeps normal org-KB retrieval.
    tool_legacy = SearchKnowledgeBase(
        allowed_knowledge_ids={"200"},
        login_user=_user(),
        knowledge_space_scopes=None,
    )
    result = await tool_legacy.ainvoke({"query": "policy", "knowledge_id": "200"})
    assert json.loads(result)["状态"] == "成功"
    selection = query_mock.await_args.args[1]
    assert selection.organization_knowledge_ids == [200]
    assert selection.knowledge_space_ids == []
    assert selection.knowledge_space_scopes is None
