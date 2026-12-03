"""Retrieve standard answers from a QA library bound to a workstation assistant."""

import json

from langchain_core.tools import BaseTool
from sqlmodel import col, select

from bisheng.common.board_observation import observe_knowledge
from bisheng.common.constants.vectorstore_metadata import QA_KNOWLELDGE_METADATA_SCHEMA
from bisheng.core.database import get_async_db_session
from bisheng.core.vectorstore.multi_retriever import MultiRetriever
from bisheng.knowledge.domain.knowledge_rag import KnowledgeRag
from bisheng.knowledge.domain.models.knowledge import KnowledgeDao, KnowledgeTypeEnum
from bisheng.knowledge.domain.models.knowledge_file import QAKnowledge, QAStatus
from bisheng.knowledge.domain.services import space_flow_retrieval
from bisheng.utils.async_utils import run_async_safe


class AssistantQAKnowledgeTool(BaseTool):
    knowledge_id: int
    source_name: str
    tenant_id: int
    invoke_user_id: int
    access_user_id: int

    def _run(self, query: str, run_manager=None) -> str:
        return run_async_safe(self._arun(query, run_manager), timeout=60)

    async def _arun(self, query: str, run_manager=None) -> str:
        library = await KnowledgeDao.aquery_by_id(self.knowledge_id)
        if library is None or library.type != KnowledgeTypeEnum.QA.value or library.tenant_id != self.tenant_id:
            return json.dumps({"matches": []})
        identity = await space_flow_retrieval.abuild_scoped_login_user(self.access_user_id, self.tenant_id)
        if self.knowledge_id not in await KnowledgeRag.afilter_usable_knowledge_ids(identity, [self.knowledge_id]):
            return json.dumps({"matches": []})
        with observe_knowledge(self.name, run_manager):
            vector = await KnowledgeRag.init_knowledge_milvus_vectorstore(
                self.invoke_user_id, knowledge=library, metadata_schemas=QA_KNOWLELDGE_METADATA_SCHEMA,
            )
            # Use the workflow QA retriever's metric, threshold and Milvus search settings.
            # Read more than one candidate because each synonym has its own indexed row.
            retriever = MultiRetriever(
                vectors=[vector], search_kwargs=[{"k": 10, "param": {"ef": 110}, "score_threshold": 0.6}],
            )
            hits = await retriever.ainvoke(query)
            ids = []
            for doc in hits:
                item_id = str(doc.metadata.get("file_id", ""))
                if item_id.isdecimal() and str(doc.metadata.get("knowledge_id")) == str(self.knowledge_id):
                    if int(item_id) not in ids:
                        ids.append(int(item_id))

            matches = []
            if ids:
                # QA vector file_id points to a QA row, never a document. Resolve its current
                # state and standard answer so stale vector hits cannot expose retired answers.
                statement = select(QAKnowledge).where(
                    col(QAKnowledge.id).in_(ids),
                    QAKnowledge.knowledge_id == self.knowledge_id,
                    QAKnowledge.tenant_id == self.tenant_id,
                    QAKnowledge.status == QAStatus.ENABLED.value,
                )
                async with get_async_db_session() as session:
                    rows = {row.id: row for row in (await session.exec(statement)).all()}
                for item_id in ids:
                    row = rows.get(item_id)
                    if not row or not row.questions:
                        continue
                    try:
                        answers = json.loads(row.answers)
                    except (ValueError, TypeError):
                        continue
                    if isinstance(answers, list) and answers and isinstance(answers[0], str) and answers[0].strip():
                        matches.append({"question": row.questions[0], "answer": answers[0]})
                    if len(matches) == 3:
                        break
            return json.dumps({"source": self.source_name, "matches": matches}, ensure_ascii=False)


async def build_qa_tools(assistant, invoke_user_id, knowledge_rows, allowed_kb_ids):
    """Separate all QA bindings from document retrieval, including inaccessible libraries."""
    qa_rows = {row.id: row for row in knowledge_rows if row.type == KnowledgeTypeEnum.QA.value}
    if not qa_rows:
        return set(), []
    if allowed_kb_ids is None:
        author = await space_flow_retrieval.abuild_scoped_login_user(assistant.user_id, assistant.tenant_id)
        allowed_kb_ids = await KnowledgeRag.afilter_usable_knowledge_ids(author, list(qa_rows))
    tools = [
        AssistantQAKnowledgeTool(
            name=f"knowledge_{row.id}",
            description=f"检索问答知识库「{row.name}」中的相似问题。采用匹配的标准答案时注明来源知识库名称。",
            knowledge_id=row.id, source_name=row.name, tenant_id=row.tenant_id, invoke_user_id=invoke_user_id,
            access_user_id=invoke_user_id if assistant.knowledge_auth else assistant.user_id,
        )
        for row in qa_rows.values()
        if row.tenant_id == assistant.tenant_id and row.id in allowed_kb_ids
    ]
    return set(qa_rows), tools
