from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pandas as pd

from bisheng.knowledge.api.endpoints import knowledge as endpoint


async def test_qa_export_pages_keep_filters_and_have_distinct_workbooks(monkeypatch):
    rows = [{"questions": [f"q{i}", f"similar{i}"], "answers": f'["a{i}"]'} for i in range(3)]
    files = {}
    calls = []

    async def query(knowledge_id, page_size, page_num, question, answer, keyword=None, status=None):
        calls.append((page_num, question, status))
        start = (page_num - 1) * page_size
        return rows[start : start + page_size], len(rows)

    async def save(file, folder, name):
        assert name not in files
        files[name] = pd.read_excel(BytesIO(await file.read())).values.tolist()
        return name

    monkeypatch.setattr(endpoint.KnowledgeService, "ajudge_qa_knowledge_write", AsyncMock())
    monkeypatch.setattr(endpoint.knowledge_imp, "list_qa_by_knowledge_id", query)
    monkeypatch.setattr(endpoint, "save_uploaded_file", save)
    monkeypatch.setattr(endpoint, "_audit_qa", Mock())
    for library in (11, 12):
        result = await endpoint.get_qa_export_url(
            qa_knowledge_id=library, max_lines=2, question="q", status=1, login_user=SimpleNamespace()
        )
        first, second = result.data["file_list"]
        assert files[first] == [["q0", "a0", "similar0"], ["q1", "a1", "similar1"]]
        assert files[second] == [["q2", "a2", "similar2"]]
        assert calls[-2:] == [(1, "q", 1), (2, "q", 1)]


async def test_disabled_qa_filter_and_stable_page_order(monkeypatch):
    count = AsyncMock(return_value=0)
    query = AsyncMock(return_value=[])
    monkeypatch.setattr(endpoint.QAKnoweldgeDao, "total_count", count)
    monkeypatch.setattr(endpoint.QAKnoweldgeDao, "query_by_condition", query)
    await endpoint.knowledge_imp.list_qa_by_knowledge_id(11, page_size=2, page_num=2, status=0)
    for call in (count, query):
        sql = str(call.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))
        assert ".status = 0" in sql
    assert ".update_time DESC," in sql and ".id DESC" in sql
    assert "LIMIT 2 OFFSET 2" in sql
