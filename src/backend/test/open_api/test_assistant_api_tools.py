"""Exercise the v2 adapter, identity resolution, skill binding and native tool graph. 覆盖 AC: AC-02, AC-03."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

from bisheng.api.services import assistant_agent, assistant_skills
from bisheng.assistant.domain.services.assistant_api_results import AssistantApiResults
from bisheng.assistant.domain.services.published_assistant_service import PublishedAssistantService
from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.database.models.assistant import Assistant
from bisheng.linsight.domain.models.linsight_skill import LinsightSkillDao
from bisheng.open_endpoints.api.endpoints import assistant as endpoint
from bisheng.permission.application import business_authorization
from bisheng.permission.application.identity import get_current_permission_actor
from bisheng.tool.domain.models.gpts_tools import GptsToolsDao
from bisheng.tool.domain.services import executor
from bisheng_langchain.gpts.tools.code_interpreter.tool import CodeInterpreterTool
from test.open_api.test_assistant_completion_errors import ASSISTANT_ID, _post, _sse_payloads
from test.open_api.test_assistant_completion_errors import authorized as authorized

FILE = "/tmp-dir/" + "a" * 32 + ".docx?X-Amz-Signature=abc"


class ToolModel(BaseChatModel):
    streaming: bool = True
    names: list[str] = []

    @property
    def _llm_type(self):
        return "assistant-api-test"

    def bind_tools(self, tools, **kwargs):
        self.names = [item.name for item in tools]
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        observations = [m for m in messages if isinstance(m, ToolMessage)]
        if not observations and "read_assistant_skill" in self.names:
            reply = AIMessage(
                content="", tool_calls=[{"name": "read_assistant_skill", "args": {"name": "demo"}, "id": "a"}]
            )
        elif not observations and "knowledge_42" in self.names:
            reply = AIMessage(content="", tool_calls=[{"name": "knowledge_42", "args": {"query": "faq"}, "id": "k"}])
        elif (
            len(observations) == 1
            and observations[0].content == "private-marker"
            and "bisheng_code_interpreter" in self.names
        ):
            reply = AIMessage(
                content="",
                tool_calls=[{"name": "bisheng_code_interpreter", "args": {"python_code": "secret"}, "id": "b"}],
            )
        else:
            reply = AIMessage(content="done" if len(observations) == 2 else "no skill")
        return ChatResult(generations=[ChatGeneration(message=reply)])

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):
        message = self._generate(messages).generations[0].message
        yield ChatGenerationChunk(message=AIMessageChunk(content=message.content, tool_calls=message.tool_calls))


@pytest.fixture
def configured(authorized, monkeypatch, tmp_path):
    operator = UserPayload(user_id=12, user_name="owner", tenant_id=9, user_role=[])
    monkeypatch.setattr(endpoint, "get_open_api_operator", lambda: operator)
    assistant = Assistant(
        id=ASSISTANT_ID.replace("-", ""),
        name="demo",
        knowledge_auth=False,
        tenant_id=9,
        user_id=12,
        runtime_driver="workstation",
        prompt="Use the tool",
        skill_ids=[1, 2, 3, 4],
    )
    monkeypatch.setattr(PublishedAssistantService, "get_info", AsyncMock(return_value=assistant))
    links = [SimpleNamespace(tool_id=5, knowledge_id=None)]

    async def require_current_source(agent):
        agent._source_links = tuple(links)

    monkeypatch.setattr(assistant_agent.AssistantAgent, "_require_current_source", require_current_source)
    monkeypatch.setattr("bisheng.core.ai.agent_loop.get_agent_max_iterations", AsyncMock(return_value=12))

    async def init_llm(agent):
        agent.llm = ToolModel(streaming=config.streaming)
        agent.llm_agent_executor = "function call"

    monkeypatch.setattr(assistant_agent.AssistantAgent, "init_llm", init_llm)
    config = SimpleNamespace(streaming=True, allowed=True, output={"exitcode": 0, "file_list": [FILE]}, calls=[])

    config.tools_allowed = True
    config.links = links

    async def execute(code):
        config.calls.append(code)
        return config.output

    async def tool_visible(user, *, resource_type, resource_id, action):
        assert get_current_permission_actor().fga_subject == "service_account:31"
        assert (resource_type, resource_id, action) == ("tool", 77, "visible")
        return config.tools_allowed

    item = SimpleNamespace(id=5, type=77, name="code", tool_key="bisheng_code_interpreter", is_preset=1)
    group = SimpleNamespace(id=77, tenant_id=9, is_preset=1)
    monkeypatch.setattr(GptsToolsDao, "aget_list_by_ids", AsyncMock(return_value=[item]))
    monkeypatch.setattr(GptsToolsDao, "aget_all_tool_type", AsyncMock(return_value=[group]))
    monkeypatch.setattr(executor, "check_business_action", tool_visible)
    monkeypatch.setattr("bisheng.utils.http_middleware._check_is_global_super", AsyncMock(return_value=False))
    monkeypatch.setattr(
        executor.ToolExecutor,
        "_init_preset_tool",
        Mock(side_effect=lambda *a, **kw: CodeInterpreterTool(executor=SimpleNamespace(arun=execute))),
    )
    store = Mock()
    store.materialize.return_value = tmp_path
    store.read_text.return_value = "private-marker"
    monkeypatch.setattr(assistant_skills, "SkillStore", lambda: store)
    monkeypatch.setattr(assistant_skills.UserSkillsService, "records", AsyncMock(return_value=[]))

    def row(i, tenant=9, owner=0, source="manual"):
        return SimpleNamespace(
            id=i,
            tenant_id=tenant,
            owner_user_id=owner,
            source=source,
            enabled=True,
            name="demo",
            display_name="demo",
            description="demo",
            content_hash="h",
        )

    rows = [row(1), row(2, owner=12), row(3, tenant=8), row(4, source="personal")]
    monkeypatch.setattr(LinsightSkillDao, "list_enabled", AsyncMock(return_value=rows))

    async def allowed_actions(login_user, *, actor, resource_ids, resource_type, actions):
        assert actions == ("visible",)
        assert actor.fga_subject == "service_account:31" and resource_type == "linsight_skill"
        assert list(resource_ids) == [1]
        return {"1": {"visible"} if config.allowed else set()}

    monkeypatch.setattr(business_authorization, "batch_check_business_actions", allowed_actions)
    return config


async def ask(stream=False, **flags):
    response = await _post(
        {"model": ASSISTANT_ID, "messages": [{"role": "user", "content": "generate"}], "stream": stream, **flags}
    )
    assert response.status_code == 200, response.text
    if not stream:
        return response.json()
    events = _sse_payloads(response.text)
    assert events[-1] == "[DONE]"
    chunks = [json.loads(data) for data in events[:-1]]
    assert all("files" not in chunk and "steps" not in chunk for chunk in chunks[:-1])
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop", chunks
    return chunks[-1]


@pytest.mark.parametrize(("stream", "supports_stream"), [(False, True), (True, True), (True, False)])
async def test_system_skill_and_file(configured, stream, supports_stream):
    configured.streaming = supports_stream
    result = await ask(stream, include_steps=True, include_files=True)
    assert configured.calls == ["secret"]
    assert [s["type"] for s in result["steps"]] == ["skill", "tool"]
    assert [s["status"] for s in result["steps"]] == ["success", "success"]
    assert [f["download_url"] for f in result["files"]] == [FILE]
    assert "secret" not in str(result) and "private-marker" not in str(result)
    configured.allowed = False
    revoked = await ask(stream, include_steps=True, include_files=True)
    assert revoked["steps"] == revoked["files"] == []
    assert configured.calls == ["secret"]


async def test_react_stream_preserves_final_answer_and_skill_summary(configured, monkeypatch):
    async def prepare(agent):
        agent.current_agent_executor = "ReAct"

    async def run(agent, inputs, callback):
        reader = next(t for t in agent.tools if t.name == "read_assistant_skill")
        await reader.ainvoke({"name": "demo"}, config={"callbacks": callback})
        return [AIMessage(content="done")]

    monkeypatch.setattr(assistant_agent.AssistantAgent, "init_agent", prepare)
    monkeypatch.setattr(assistant_agent.AssistantAgent, "react_run", run)
    result = await ask(stream=True, include_steps=True)
    assert result["choices"][0]["delta"]["content"] == "done"
    assert result["steps"] == [{"type": "skill", "name": "read_assistant_skill", "status": "success"}]


async def test_legacy_response_and_failed_file(configured):
    result = await ask()
    assert result["choices"][0]["message"]["content"] == "done"
    assert "steps" not in result and "files" not in result
    configured.output["exitcode"] = 1
    failed = await ask(include_files=True, include_steps=True)
    assert failed["files"] == []
    assert failed["steps"][-1]["status"] == "failed"
    configured.output = {
        "exitcode": 0,
        "file_list": [
            "https://other.invalid" + FILE,
            "/tmp-dir/../bad",
            FILE.split("?")[0],
            FILE.replace("tmp-dir", "other"),
        ],
    }
    result = await ask(include_files=True)
    assert result["files"] == [] and "steps" not in result


async def test_skill_cannot_grant_its_own_interpreter(configured):
    configured.tools_allowed = False
    result = await ask(include_steps=True)
    assert [s["type"] for s in result["steps"]] == ["skill"]
    assert configured.calls == []
    assert "files" not in result


async def test_knowledge_remains_available_when_skill_and_tool_are_denied(configured, monkeypatch):
    from bisheng.assistant.domain.services.qa_knowledge import AssistantQAKnowledgeTool
    from bisheng.knowledge.domain.knowledge_rag import KnowledgeRag
    from bisheng.knowledge.domain.models.knowledge import KnowledgeDao
    from bisheng.knowledge.domain.services import space_flow_retrieval

    configured.links.append(SimpleNamespace(tool_id=None, knowledge_id=42, flow_id=None))
    configured.allowed = configured.tools_allowed = False
    library = SimpleNamespace(id=42, tenant_id=9, type=1, name="FAQ")
    monkeypatch.setattr(KnowledgeDao, "get_list_by_ids", lambda ids: [library])
    monkeypatch.setattr(KnowledgeDao, "aget_list_by_ids", AsyncMock(return_value=[library]))
    monkeypatch.setattr(space_flow_retrieval, "abuild_scoped_login_user", AsyncMock())
    monkeypatch.setattr(KnowledgeRag, "afilter_usable_knowledge_ids", AsyncMock(return_value={42}))
    retrieve = AsyncMock(return_value="answer")
    monkeypatch.setattr(AssistantQAKnowledgeTool, "_arun", retrieve)
    result = await ask(include_steps=True)
    assert result["steps"] == [{"type": "knowledge", "name": "knowledge_42", "status": "success"}]
    retrieve.assert_awaited_once()
    assert configured.calls == []


@pytest.mark.parametrize("error", ["Tool call failed: private details", '{"isError":true}'])
async def test_mcp_soft_failure_is_redacted(error):
    tool = executor.ToolExecutor.model_construct(
        name="mcp_lookup", tool_is_preset=2, tool_key="lookup", tool_instance=SimpleNamespace()
    )
    result = AssistantApiResults([tool], include_steps=True, include_files=False)
    await result.on_tool_start({"name": tool.name}, "private query", run_id="r")
    await result.on_tool_end(error, run_id="r")
    assert result.fields() == {"steps": [{"name": "mcp_lookup", "type": "tool", "status": "failed"}]}
