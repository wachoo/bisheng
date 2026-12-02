import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.documents import Document
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from langchain_core.vectorstores import VectorStore
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import Session, create_engine, select
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.api.services.assistant_agent import AssistantAgent
from bisheng.assistant.domain.services import qa_knowledge
from bisheng.database.models.assistant import Assistant, AssistantLink, AssistantLinkDao
from bisheng.knowledge.domain.knowledge_rag import KnowledgeRag
from bisheng.knowledge.domain.models.knowledge import KnowledgeDao
from bisheng.knowledge.domain.models.knowledge_file import QAKnowledge


def test_mixed_knowledge_bindings_survive_save_replace_and_clear():
    engine = create_engine("sqlite://")
    try:
        AssistantLink.__table__.create(engine)
        with patch("bisheng.database.models.assistant.get_sync_db_session", lambda: Session(engine)):
            for ids in ([11, 42, 13], [11, 13], []):
                AssistantLinkDao.update_assistant_knowledge("asset", ids, "")
                with Session(engine) as session:
                    saved = session.exec(select(AssistantLink.knowledge_id).where(AssistantLink.assistant_id == "asset"))
                    assert sorted(saved) == sorted(ids)
    finally:
        engine.dispose()


@pytest.mark.parametrize(("driver", "check_user", "allowed", "tenant", "expected"), [
    ("workstation", True, True, 1, "qa"), ("workstation", True, False, 1, None),
    ("workstation", False, True, 1, "qa"), ("workstation", False, False, 1, None),
    ("workstation", True, True, 2, None), ("legacy", True, True, 1, "document"),
])
async def test_saved_qa_link_uses_the_right_driver_and_permission_identity(driver, check_user, allowed, tenant, expected):
    assistant = Assistant(id="asset", name="employee", user_id=25, tenant_id=1, runtime_driver=driver,
                          knowledge_auth=check_user)
    agent = AssistantAgent(assistant, "session", 17)
    knowledge = SimpleNamespace(id=42, type=1, tenant_id=tenant, name="服务问答")
    with (
        patch("bisheng.api.services.assistant_agent.AssistantLinkDao.get_assistant_link",
              AsyncMock(return_value=[SimpleNamespace(tool_id=None, knowledge_id=42)])),
        patch.object(KnowledgeDao, "get_list_by_ids", return_value=[knowledge]),
        patch("bisheng.knowledge.domain.services.space_flow_retrieval.abuild_scoped_login_user", AsyncMock()) as scope,
        patch.object(KnowledgeRag, "afilter_usable_knowledge_ids", AsyncMock(return_value={42} if allowed else set())),
        patch("bisheng.api.services.assistant_agent.ToolExecutor.init_knowledge_tool",
              AsyncMock(return_value=SimpleNamespace(name="legacy_document"))) as document_tool,
    ):
        await agent.init_tools()
    scope.assert_awaited_once_with(17 if check_user else 25, 1)
    if expected == "qa":
        assert [tool.name for tool in agent.tools] == ["knowledge_42"]
        assert isinstance(agent.tools[0], qa_knowledge.AssistantQAKnowledgeTool)
        assert not agent.has_citation_tools()
    elif expected == "document":
        document_tool.assert_awaited_once()
    else:
        assert agent.tools == []


@pytest.mark.parametrize("check_user", [True, False])
async def test_deleted_binding_leaves_other_qa_document_and_space_tools_available(check_user):
    agent = AssistantAgent(Assistant(id="asset", user_id=25, tenant_id=1, runtime_driver="workstation",
                                     knowledge_auth=check_user), "session", 17)
    rows = [SimpleNamespace(id=i, type=t, tenant_id=1, name=f"kb{i}") for i, t in [(11, 0), (12, 1), (13, 3)]]
    links = [SimpleNamespace(tool_id=None, knowledge_id=i) for i in [11, 12, 13, 14]]
    with (
        patch("bisheng.api.services.assistant_agent.AssistantLinkDao.get_assistant_link", AsyncMock(return_value=links)),
        patch.object(KnowledgeDao, "get_list_by_ids", return_value=rows),
        patch.object(qa_knowledge.space_flow_retrieval, "abuild_scoped_login_user", AsyncMock()),
        patch.object(KnowledgeRag, "afilter_usable_knowledge_ids", AsyncMock(return_value={11, 12, 14})),
        patch("bisheng.api.services.assistant_agent.ToolExecutor.init_knowledge_tool",
              AsyncMock(return_value=SimpleNamespace(name="doc_11"))) as normal,
        patch.object(qa_knowledge.space_flow_retrieval, "build_space_knowledge_tool", return_value=SimpleNamespace(name="space_13")),
    ):
        await agent.init_tools()
    assert {t.name for t in agent.tools} == {"doc_11", "knowledge_12", "space_13"}
    assert [call.args[1] for call in normal.await_args_list] == [11]


@pytest.mark.parametrize("check_user", [True, False])
@pytest.mark.parametrize("change", ["revoke", "delete", "change_tenant", "change_type"])
async def test_bound_tool_checks_the_current_library_and_identity_before_search(check_user, change):
    assistant = Assistant(user_id=25, tenant_id=1, runtime_driver="workstation", knowledge_auth=check_user)
    original = SimpleNamespace(id=42, type=1, tenant_id=1, name="QA")
    with (
        patch.object(qa_knowledge.space_flow_retrieval, "abuild_scoped_login_user", AsyncMock()),
        patch.object(KnowledgeRag, "afilter_usable_knowledge_ids", AsyncMock(return_value={42})),
    ):
        _, tools = await qa_knowledge.build_qa_tools(assistant, 17, [original], {42} if check_user else None)
    current = {"revoke": original, "delete": None, "change_tenant": SimpleNamespace(type=1, tenant_id=2),
               "change_type": SimpleNamespace(type=0, tenant_id=1)}[change]
    with (
        patch.object(KnowledgeDao, "aquery_by_id", AsyncMock(return_value=current)),
        patch.object(qa_knowledge.space_flow_retrieval, "abuild_scoped_login_user", AsyncMock()) as scope,
        patch.object(KnowledgeRag, "afilter_usable_knowledge_ids", AsyncMock(return_value=set())),
        patch.object(KnowledgeRag, "init_knowledge_milvus_vectorstore", AsyncMock()) as vector,
    ):
        assert json.loads(await tools[0].ainvoke({"query": "q"})) == {"matches": []}
    vector.assert_not_awaited()
    if change == "revoke":
        scope.assert_awaited_once_with(17 if check_user else 25, 1)


@pytest.fixture
async def qa_library():
    engine = create_async_engine("sqlite+aiosqlite://")

    @asynccontextmanager
    async def session():
        async with AsyncSession(engine) as conn:
            yield conn

    def hit(item_id):
        return Document(page_content="相似问", metadata={"file_id": item_id, "knowledge_id": "42",
                        "extra": '{"answer":"过期的索引快照"}'}), 0.91

    try:
        async with engine.begin() as conn:
            await conn.run_sync(QAKnowledge.__table__.create)
        async with session() as conn:
            for item_id, tenant, library, status in [(1, 1, 42, 0), (2, 2, 42, 1), (3, 1, 88, 1),
                                                     (4, 1, 42, 1), (5, 1, 42, 1)]:
                conn.add(QAKnowledge(id=item_id, tenant_id=tenant, knowledge_id=library, status=status,
                                     questions=[f"标准问题{item_id}", "相似问"], answers=json.dumps([f"答案{item_id}"])))
            await conn.commit()
        tool = qa_knowledge.AssistantQAKnowledgeTool(name="knowledge_42", description="QA", knowledge_id=42,
                                                     source_name="服务问答", tenant_id=1, invoke_user_id=17, access_user_id=17)
        vector = AsyncMock(spec=VectorStore)
        vector.asimilarity_search_with_relevance_scores.return_value = [hit(i) for i in (1, 2, 3, 5, 5, 4, 99)]
        with (
            patch.object(KnowledgeDao, "aquery_by_id", AsyncMock(return_value=SimpleNamespace(type=1, tenant_id=1))),
            patch.object(qa_knowledge.space_flow_retrieval, "abuild_scoped_login_user", AsyncMock()),
            patch.object(KnowledgeRag, "afilter_usable_knowledge_ids", AsyncMock(return_value={42})),
            patch.object(qa_knowledge, "get_async_db_session", session),
            patch.object(KnowledgeRag, "init_knowledge_milvus_vectorstore", AsyncMock(return_value=vector)),
        ):
            yield tool, vector.asimilarity_search_with_relevance_scores
    finally:
        await engine.dispose()


async def test_qa_hits_resolve_ranked_enabled_current_answers_inside_the_selected_library(qa_library):
    qa_tool, search = qa_library
    result = json.loads(await qa_tool.ainvoke({"query": "相似问"}))
    assert result == {"source": "服务问答", "matches": [{"question": "标准问题5", "answer": "答案5"},
                                                   {"question": "标准问题4", "answer": "答案4"}]}
    search.return_value = []
    assert json.loads(await qa_tool.ainvoke({"query": "不相关"}))["matches"] == []


class QAPlanningModel(BaseChatModel):
    @property
    def _llm_type(self):
        return "qa-planning-fixture"

    def bind_tools(self, tools, **kwargs):
        assert {item.name for item in tools} == {"knowledge_42", "submit_request"}
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        question = next(m.content for m in messages if isinstance(m, HumanMessage))
        results = [m for m in messages if isinstance(m, ToolMessage)]
        if question == "你好":
            reply = AIMessage(content="你好，请问有什么可以帮忙？")
        elif not results:
            reply = AIMessage(content="", tool_calls=[{"id": "lookup", "name": "knowledge_42", "args": {"query": question}}])
        elif results[-1].name == "knowledge_42":
            answer = json.loads(results[-1].content)["matches"][0]["answer"]
            if question == "按规定办理":
                reply = AIMessage(content="", tool_calls=[
                    {"id": "submit", "name": "submit_request", "args": {"instruction": answer}},
                ])
            else:
                reply = AIMessage(content=f"根据服务问答，规定为{answer}。")
        else:
            reply = AIMessage(content=f"已办理，回执为{results[-1].content}。")
        return ChatResult(generations=[ChatGeneration(message=reply)])


@pytest.mark.parametrize(("question", "expected_tools", "final"), [
    ("你好", [], "你好，请问有什么可以帮忙？"),
    ("规定是什么", ["knowledge_42"], "根据服务问答，规定为答案5。"),
    ("按规定办理", ["knowledge_42", "submit_request"], "已办理，回执为R-27。"),
])
async def test_workstation_model_decides_when_to_retrieve_and_when_to_continue(qa_library, question, expected_tools, final):
    qa_tool, search = qa_library
    submitted = []

    @tool
    def submit_request(instruction: str) -> str:
        """按提供的办理要求登记申请并返回回执。"""
        submitted.append(instruction)
        return "R-27"

    agent = AssistantAgent(Assistant(runtime_driver="workstation"), "qa-session", 17)
    agent.llm = QAPlanningModel()
    agent.llm_agent_executor = "function call"
    agent.tools = [qa_tool, submit_request]
    assert qa_tool.return_direct is False
    with patch("bisheng.core.ai.agent_loop.get_agent_max_iterations", AsyncMock(return_value=12)):
        await agent.init_agent()
        messages = await agent.run(question)
    results = [m for m in messages if isinstance(m, ToolMessage)]
    assert [m.name for m in results] == expected_tools
    assert search.await_count == int("knowledge_42" in expected_tools)
    if "submit_request" in expected_tools:
        assert submitted == [json.loads(results[0].content)["matches"][0]["answer"]]
    else:
        assert submitted == []
    assert isinstance(messages[-1], AIMessage)
    assert messages[-1].content == final
