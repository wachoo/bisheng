from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from bisheng.common.errcode.knowledge_space import SpaceFolderNotFoundError
from bisheng.knowledge.domain.models.knowledge_file import FileType
from bisheng.knowledge.domain.models.knowledge_space_file import SpaceFileDao
from bisheng.knowledge.domain.schemas.knowledge_scope import KnowledgeScope
from bisheng.knowledge.domain.services.knowledge_scope import resolve_scope
from bisheng.knowledge.domain.services.knowledge_space_service import KnowledgeSpaceService
from bisheng.workstation.domain.schemas.chat import UseKnowledgeBaseParam


def test_explicit_selection_replaces_hidden_defaults():
    item = KnowledgeScope(space_id=4, type="file", node_id=11)
    selection = UseKnowledgeBaseParam(knowledge_space_ids=[3, 4], knowledge_space_scopes=[item])
    assert selection.knowledge_space_ids == [4]
    assert UseKnowledgeBaseParam(knowledge_space_ids=[3], knowledge_space_scopes=[]).knowledge_space_ids == []
    assert UseKnowledgeBaseParam(knowledge_space_ids=[3]).knowledge_space_ids == [3]
    assert UseKnowledgeBaseParam.model_validate_json(selection.model_dump_json()) == selection


@pytest.mark.parametrize("kind,node", [("folder", None), ("space", 1), ("file", True), ("file", 0), ("other", 1)])
def test_malformed_node(kind, node):
    with pytest.raises(ValidationError):
        KnowledgeScope(space_id=4, type=kind, node_id=node)


@pytest.mark.asyncio
async def test_dynamic_subtree_and_revoked_nodes(monkeypatch):
    folder = SimpleNamespace(id=5, file_level_path="/1")
    check = AsyncMock(side_effect=[folder, folder, SpaceFolderNotFoundError()])
    monkeypatch.setattr(KnowledgeSpaceService, "_require_folder_action", check)
    child = SimpleNamespace(id=11, file_type=FileType.FILE.value)
    new_child = SimpleNamespace(id=12, file_type=FileType.FILE.value)
    children = AsyncMock(side_effect=[[child, child], [new_child]])
    monkeypatch.setattr(SpaceFileDao, "get_children_by_prefix", children)
    user = SimpleNamespace(user_id=1)
    scopes = [KnowledgeScope(space_id=4, type="folder", node_id=5)]
    assert await resolve_scope(4, scopes, user) == {11}
    children.assert_awaited_once_with(4, "/1/5")
    assert await resolve_scope(4, scopes, user) == {12}
    assert await resolve_scope(4, scopes, user) == set()
    assert await resolve_scope(3, scopes, user) == set()
    assert await resolve_scope(4, [], user) == set()
    assert await resolve_scope(4, None, user) is None
