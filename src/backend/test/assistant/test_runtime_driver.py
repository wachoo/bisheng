"""Persist the creation-time driver and exercise its real native tool loop."""

import asyncio
from unittest.mock import AsyncMock, Mock, patch

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect

from bisheng.api.services.assistant_agent import AssistantAgent
from bisheng.api.v1.schemas import AssistantCreateReq
from bisheng.common.errcode.assistant import AssistantLoopLimitError, AssistantNativeToolsUnsupportedError
from bisheng.core.database.alembic.versions import assistant_runtime_driver as migration
from bisheng.database.models.assistant import Assistant
from bisheng.llm.domain.schemas import AssistantLLMConfig, AssistantLLMItem


def test_creation_defaults_to_legacy_and_rejects_an_unknown_driver():
    args = {"name": "same template", "logo": ""}
    assert AssistantCreateReq(**args).runtime_driver == "legacy"
    assert Assistant(**args).runtime_driver == "legacy"
    assert AssistantCreateReq(**args, runtime_driver="workstation").runtime_driver == "workstation"
    with pytest.raises(ValidationError):
        AssistantCreateReq(**args, runtime_driver="other")


def test_migration_preserves_existing_rows_and_old_writers():
    with create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql("CREATE TABLE assistant (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("INSERT INTO assistant (id) VALUES (1)")
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            migration.upgrade()
            conn.exec_driver_sql("INSERT INTO assistant (id) VALUES (2)")
            conn.exec_driver_sql("INSERT INTO assistant (id, runtime_driver) VALUES (3, 'workstation')")
            assert conn.exec_driver_sql("SELECT runtime_driver FROM assistant ORDER BY id").scalars().all() == [
                "legacy",
                "legacy",
                "workstation",
            ]
            migration.downgrade()
            assert [c["name"] for c in inspect(conn).get_columns("assistant")] == ["id"]


async def test_native_message_format_is_used_without_mutating_shared_model_configuration():
    configured = AssistantLLMItem(model_id=11, agent_executor_type="ReAct", default=True)
    settings = AssistantLLMConfig(llm_list=[configured])
    user, session = Mock(), Mock()
    with (
        patch(
            "bisheng.api.services.assistant_agent.LLMService.aget_assistant_llm_with_meta",
            AsyncMock(return_value=(settings, False, False)),
        ),
        patch(
            "bisheng.api.services.assistant_agent.LLMService.get_assistant_llm", AsyncMock(return_value=settings)
        ) as admit,
        patch("bisheng.api.services.assistant_agent.LLMService.get_bisheng_llm", AsyncMock()),
    ):
        legacy = await AssistantAgent.configured_model("11")
        workstation = await AssistantAgent.configured_model("11", "workstation")
        for driver, upload_model in (("legacy", legacy), ("workstation", workstation)):
            agent = AssistantAgent(
                Assistant(model_name="11", runtime_driver=driver), "", 4, login_user=user, reference_session=session
            )
            await agent.init_llm()
            admit.assert_awaited_with(login_user=user, session=session, slots=("llm_list.11.model_id",))
            assert agent.model_id == upload_model.model_id
            assert agent.llm_agent_executor == upload_model.agent_executor_type
    assert legacy.agent_executor_type == "ReAct"
    assert workstation.agent_executor_type == "function call"
    assert workstation.model_id == legacy.model_id == 11


@pytest.mark.parametrize("driver", ["legacy", "workstation"])
@pytest.mark.parametrize("has_board", [False, True])
async def test_cached_turn_rechecks_target_and_knowledge_before_reusing_tools(driver, has_board):
    from bisheng.common.chat.client import ChatClient
    from bisheng.database.models.assistant import AssistantStatus

    assistant = Assistant(runtime_driver=driver, status=AssistantStatus.ONLINE.value)
    with patch("bisheng.common.chat.client.settings", Mock(get_from_db=Mock(return_value={}))):
        client = ChatClient(
            None,
            "connection",
            "assistant",
            "session",
            71,
            None,
            None,
            None,
            board_sink=Mock() if has_board else None,
        )
    client.db_assistant = assistant
    cached_agent = client.gpts_agent = AssistantAgent(assistant, "session", 71, board_deliveries=has_board)
    cached_agent.init_tools = AsyncMock()
    cached_agent.init_agent = AsyncMock()
    with patch.object(AssistantAgent, "authorize_chat_target", AsyncMock()) as authorize:
        await client.init_gpts_agent()
        authorize.assert_awaited_once_with(
            client.login_user, "assistant", "session", client.session_subject, original_assistant_id="assistant"
        )
        assert client.gpts_agent is cached_agent
        cached_agent.init_tools.assert_awaited_once_with(client.gpts_async_callback)
        cached_agent.init_agent.assert_awaited_once_with()

        cached_agent.init_tools.side_effect = PermissionError("knowledge revoked")
        with pytest.raises(PermissionError, match="knowledge revoked"):
            await client.init_gpts_agent()
        assert authorize.await_count == 2
        cached_agent.init_agent.assert_awaited_once_with()


@tool
def lookup(query: str) -> str:
    """Return a fixture fact."""
    return "lookup-" + query


@tool
def compose(fact: str) -> str:
    """Produce a fixture result from the lookup."""
    return "result-" + fact


class SequentialModel(BaseChatModel):
    @property
    def _llm_type(self):
        return "ordered-tool-fixture"

    def bind_tools(self, tools, **kwargs):
        assert [t.name for t in tools] == ["lookup", "compose"]
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        observations = [m for m in messages if isinstance(m, ToolMessage)]
        if not observations:
            reply = AIMessage(content="", tool_calls=[{"id": "1", "name": "lookup", "args": {"query": "qa"}}])
        elif len(observations) == 1:
            reply = AIMessage(
                content="", tool_calls=[{"id": "2", "name": "compose", "args": {"fact": observations[0].content}}]
            )
        else:
            reply = AIMessage(content=observations[-1].content)
        return ChatResult(generations=[ChatGeneration(message=reply)])


async def test_assistant_runs_its_own_tools_in_sequence_with_the_daily_chat_budget(monkeypatch):
    agent = AssistantAgent(Assistant(runtime_driver="workstation", prompt="Use the supplied tools."), "qa-chat", 7)
    agent.llm = SequentialModel()
    agent.llm_agent_executor = "function call"
    agent.tools = [lookup, compose]
    monkeypatch.setattr("bisheng.core.ai.agent_loop.get_agent_max_iterations", AsyncMock(return_value=12))
    await agent.init_agent()
    assert agent.agent.config["recursion_limit"] == 12
    messages = await agent.run("Use lookup then compose.")
    assert [m.name for m in messages if isinstance(m, ToolMessage)] == ["lookup", "compose"]
    assert messages[-1].content == "result-lookup-qa"


async def test_plain_text_model_can_answer_without_tools_and_reports_unsupported_binding(monkeypatch):
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    agent = AssistantAgent(Assistant(runtime_driver="workstation"), "", 7)
    agent.llm = FakeListChatModel(responses=["plain answer"])
    agent.llm_agent_executor = "function call"
    monkeypatch.setattr("bisheng.core.ai.agent_loop.get_agent_max_iterations", AsyncMock(return_value=8))
    await agent.init_agent()
    assert (await agent.run("hello"))[-1].content == "plain answer"
    agent.tools = [lookup]
    with pytest.raises(AssistantNativeToolsUnsupportedError) as error:
        await agent.init_agent()
    assert error.value.code == 10426


async def test_stopping_the_loop_cancels_the_active_tool(monkeypatch):
    started = asyncio.Event()
    stopped = asyncio.Event()

    @tool("lookup")
    async def await_lookup(query: str) -> str:
        """Keep the test tool active until the caller stops the turn."""
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    agent = AssistantAgent(Assistant(runtime_driver="workstation"), "session", 7)
    agent.llm = SequentialModel()
    agent.llm_agent_executor = "function call"
    agent.tools = [await_lookup, compose]
    monkeypatch.setattr("bisheng.core.ai.agent_loop.get_agent_max_iterations", AsyncMock(return_value=12))
    await agent.init_agent()
    task = asyncio.create_task(agent.run("use lookup"))
    try:
        await asyncio.wait_for(started.wait(), timeout=10)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert stopped.is_set()


async def test_shared_step_budget_stops_the_assistant_before_finishing_a_second_call(monkeypatch):
    agent = AssistantAgent(Assistant(runtime_driver="workstation"), "", 7)
    agent.llm = SequentialModel()
    agent.tools = [lookup, compose]
    monkeypatch.setattr("bisheng.core.ai.agent_loop.get_agent_max_iterations", AsyncMock(return_value=3))
    await agent.init_agent()
    with pytest.raises(AssistantLoopLimitError) as error:
        await agent.run("use both tools")
    assert error.value.code == 10427


@pytest.mark.parametrize("stream", [False, True])
async def test_provider_rejecting_tools_at_invocation_reports_capability_error(monkeypatch, stream):
    import httpx
    from openai import BadRequestError

    class RejectToolsModel(SequentialModel):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            raise BadRequestError(
                "Tools unavailable for this model",
                response=httpx.Response(400, request=httpx.Request("POST", "http://fixture/model")),
                body={"param": "tools", "code": "unsupported_parameter"},
            )

    agent = AssistantAgent(Assistant(runtime_driver="workstation"), "", 7)
    agent.llm = RejectToolsModel()
    agent.tools = [lookup, compose]
    monkeypatch.setattr("bisheng.core.ai.agent_loop.get_agent_max_iterations", AsyncMock(return_value=8))
    await agent.init_agent()
    with pytest.raises(AssistantNativeToolsUnsupportedError):
        if stream:
            async for _ in agent.astream("use lookup"):
                pass
        else:
            await agent.run("use lookup")
