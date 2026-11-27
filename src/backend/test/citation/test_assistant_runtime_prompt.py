"""Assistant retrieval results must carry usable references into the final answer."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from bisheng.api.services import assistant_agent
from bisheng.citation.domain.services.citation_prompt_helper import CITATION_PROMPT_RULES


class AssistantPromptTest(unittest.IsolatedAsyncioTestCase):
    async def test_workspace_tool_keeps_authenticated_hits_and_original_slice_metadata(self):
        from langchain_core.documents import Document
        from bisheng.tool.domain.langchain.work_knowledge import WorkKnowledgeSearch

        doc = Document(page_content="source", metadata={"document_id": 19, "chunk_index": 7, "page": 2})
        tool = WorkKnowledgeSearch(user_id=12, tenant_id=3)
        agent = SimpleNamespace(citation_registry_collector=assistant_agent.CitationRegistryCollector())
        wrapped = assistant_agent.AssistantAgent.wrap_citation_tool(agent, tool)
        with (
            patch.object(WorkKnowledgeSearch, "retrieve_hits", AsyncMock(return_value=[(5, doc)])) as fetch,
            patch.object(type(wrapped), "_aformat_knowledge_results", AsyncMock(return_value="marked")) as register,
        ):
            self.assertEqual(await wrapped.ainvoke({"query": "question", "space_ids": [5]}), "marked")
            fetch.assert_awaited_once_with("question", [5])
            enriched = register.await_args.args[0][0]
            self.assertEqual(enriched.metadata, {**doc.metadata, "knowledge_id": 5, "access_scope": "per_user"})
            self.assertNotIn("knowledge_id", doc.metadata)
        with patch.object(WorkKnowledgeSearch, "retrieve_hits", AsyncMock(side_effect=PermissionError("revoked"))):
            with self.assertRaises(PermissionError):
                await wrapped.ainvoke({"query": "question", "space_ids": [5]})

    async def test_wrapping_workspace_search_keeps_the_runtime_authorization_gate(self):
        from bisheng.common.constants.enums.telemetry import ApplicationTypeEnum
        from bisheng.tool.domain.langchain.work_knowledge import WorkKnowledgeSearch
        from bisheng.tool.domain.services.executor import ToolExecutor

        source = WorkKnowledgeSearch(user_id=12, tenant_id=3)
        executor = ToolExecutor.init_by_tool_instance(
            source, SimpleNamespace(id=8, is_preset=1, name="Search", tool_key=source.name),
            app_id="assistant", app_name="test", app_type=ApplicationTypeEnum.ASSISTANT, user_id=12,
        )
        agent = SimpleNamespace(citation_registry_collector=assistant_agent.CitationRegistryCollector())
        wrapped = assistant_agent.AssistantAgent.wrap_citation_tool(agent, executor)
        self.assertIsInstance(wrapped.tool, ToolExecutor)
        self.assertFalse(executor.tool_instance.return_citation_documents)
        self.assertTrue(wrapped.tool.tool_instance.return_citation_documents)
        with (
            patch("bisheng.tool.domain.services.executor.uses_account_availability", return_value=True),
            patch.object(ToolExecutor, "_require_current_use", AsyncMock(side_effect=PermissionError("revoked"))) as gate,
            patch.object(WorkKnowledgeSearch, "retrieve_hits", AsyncMock()) as fetch,
            patch("bisheng.tool.domain.services.executor.telemetry_service.log_event", AsyncMock()),
        ):
            with self.assertRaises(PermissionError):
                await wrapped.ainvoke({"query": "q", "space_ids": [5]})
            gate.assert_awaited_once()
            fetch.assert_not_awaited()

    async def test_prompt_matches_executor_and_available_sources(self):
        for mode in ("function call", "ReAct"):
            for with_sources in (True, False):
                with self.subTest(mode=mode, with_sources=with_sources):
                    agent = SimpleNamespace(
                        llm_agent_executor=mode,
                        agent_executor_dict={},
                        assistant=SimpleNamespace(prompt="Answer succinctly."),
                        llm=SimpleNamespace(model_name="test"),
                        tools=[],
                        has_citation_tools=lambda enabled=with_sources: enabled,
                    )
                    attribute = "ConfigurableAssistant" if mode == "ReAct" else "create_react_agent"
                    with patch.object(assistant_agent, attribute) as factory:
                        await assistant_agent.AssistantAgent.init_agent(agent)
                    prompt_key = "assistant_message" if mode == "ReAct" else "prompt"
                    prompt = factory.call_args.kwargs[prompt_key]
                    self.assertTrue(prompt.startswith(agent.assistant.prompt))
                    self.assertEqual(prompt.count(CITATION_PROMPT_RULES), int(with_sources))


if __name__ == "__main__":
    unittest.main()
