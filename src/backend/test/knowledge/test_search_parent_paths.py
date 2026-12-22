"""Opt-in parent breadcrumbs on visible workbench search results."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bisheng.knowledge.api.endpoints import knowledge_space
from bisheng.knowledge.domain.models.knowledge import AuthTypeEnum, KnowledgeTypeEnum
from bisheng.knowledge.domain.models.knowledge_file import FileType, KnowledgeFile
from bisheng.knowledge.domain.services import knowledge_space_service as module


def _row(row_id, path="", *, kind=FileType.DIR, space_id=9, tenant_id=1):
    return KnowledgeFile(
        id=row_id,
        file_name=f"item-{row_id}",
        file_type=kind.value,
        knowledge_id=space_id,
        tenant_id=tenant_id,
        file_level_path=path,
        level=path.count("/"),
    )


@pytest.fixture
def search(monkeypatch):
    space = SimpleNamespace(
        id=9, user_id=2, tenant_id=1, type=KnowledgeTypeEnum.SPACE.value, auth_type=AuthTypeEnum.PRIVATE
    )
    user = SimpleNamespace(user_id=2, tenant_id=1, is_global_super=False)
    service = module.KnowledgeSpaceService(request=None, login_user=user, knowledge_file_repo=AsyncMock())
    service._require_container_read_permission = AsyncMock(return_value=(space, None))
    service._load_space_listing_scope = AsyncMock(return_value=(space, None))
    service._scan_visible_search_items = AsyncMock()
    service._enrich_with_version_info = AsyncMock()
    service._handle_file_folder_extra_info = AsyncMock(side_effect=lambda rows, **kwargs: [{"id": r.id} for r in rows])
    service._permission_actor = AsyncMock(return_value=user)
    adapter = AsyncMock()
    adapter.resolve_permission_targets_from_rows.side_effect = lambda rows, **kwargs: tuple(
        f"folder-{row.id}" for row in rows
    )
    service._resource_adapter = AsyncMock(return_value=adapter)
    check = AsyncMock(return_value={("folder", "10"): {"visible"}, ("folder", "20"): {"visible"}})
    monkeypatch.setattr(module, "batch_check_verified_business_actions", check)
    return service


def test_workbench_search_paths_are_opt_in_and_batched_for_visible_page(search):
    rows = [_row(101, "/10/20", kind=FileType.FILE), _row(102, "/10/20"), _row(103)]
    search._scan_visible_search_items.return_value = (rows, True)
    lookup = search.knowledge_file_repo.find_by_ids
    lookup.return_value = [_row(20, "/10"), _row(10)]
    app = FastAPI()
    app.include_router(knowledge_space.router, prefix="/api/v1")
    app.dependency_overrides[knowledge_space.get_knowledge_space_service] = lambda: search
    url = "/api/v1/knowledge/space/9/search?page=2&page_size=3"
    with TestClient(app) as client:
        default = client.get(url).json()["data"]
        assert default["data"] == [{"id": 101}, {"id": 102}, {"id": 103}]
        lookup.assert_not_awaited()
        result = client.get(f"{url}&include_path=true").json()["data"]

    path = [{"id": 10, "name": "item-10"}, {"id": 20, "name": "item-20"}]
    assert result == {
        "page": 2,
        "page_size": 3,
        "has_more": True,
        "data": [{"id": 101, "parent_path": path}, {"id": 102, "parent_path": path}, {"id": 103, "parent_path": []}],
    }
    lookup.assert_awaited_once_with([10, 20])
    module.batch_check_verified_business_actions.assert_awaited_once_with(
        actor=search.login_user, targets=("folder-20", "folder-10"), actions=("visible",)
    )


async def test_cursor_search_keeps_its_existing_contract(search):
    search._scan_visible_search_items.return_value = ([_row(101, "/10/20")], True)

    result = await search.asearch_space_children_cursor(9)

    assert result.data == [{"id": 101}]
    assert result.has_more and result.next_cursor
    search.knowledge_file_repo.find_by_ids.assert_not_awaited()


@pytest.mark.parametrize("is_global_super", [False, True])
async def test_restricted_ancestor_hides_entire_path_without_hiding_the_hit(search, is_global_super):
    search.login_user.is_global_super = is_global_super
    search._scan_visible_search_items.return_value = ([_row(101, "/10/20"), _row(102)], False)
    search.knowledge_file_repo.find_by_ids.return_value = [_row(10), _row(20, "/10")]
    module.batch_check_verified_business_actions.return_value = {("folder", "20"): {"visible"}}

    result = await search.search_space_children(9, include_path=True)

    assert result["data"] == [{"id": 101, "parent_path": None}, {"id": 102, "parent_path": []}]
    module.batch_check_verified_business_actions.assert_awaited_once()


async def test_public_space_super_admin_still_checks_scope_without_permission_queries(search):
    search.login_user.is_global_super = True
    space, _ = search._load_space_listing_scope.return_value
    space.auth_type = AuthTypeEnum.PUBLIC
    search._scan_visible_search_items.return_value = ([_row(101, "/10"), _row(102, "/20")], False)
    search.knowledge_file_repo.find_by_ids.return_value = [_row(10), _row(20, tenant_id=2)]

    result = await search.search_space_children(9, include_path=True)

    assert result["data"] == [
        {"id": 101, "parent_path": [{"id": 10, "name": "item-10"}]},
        {"id": 102, "parent_path": None},
    ]
    module.batch_check_verified_business_actions.assert_not_awaited()


@pytest.mark.parametrize(
    "folders",
    [
        [_row(10)],
        [_row(10), _row(20, "/11")],
        [_row(10), _row(20, "/10", kind=FileType.FILE)],
        [_row(10), _row(20, "/10", tenant_id=2)],
        [_row(10), _row(20, "/10", space_id=8)],
    ],
)
async def test_incomplete_moved_or_foreign_folders_are_not_disclosed(search, folders):
    search._scan_visible_search_items.return_value = ([_row(101, "/10/20")], False)
    search.knowledge_file_repo.find_by_ids.return_value = folders

    result = await search.search_space_children(9, include_path=True)

    assert result["data"] == [{"id": 101, "parent_path": None}]


async def test_root_and_invalid_paths_need_no_ancestor_lookups(search):
    rows = [_row(101), _row(102, "/bad"), _row(103, "/10/10"), _row(104, "/104"), _row(105, "/10")]
    rows[-1].level = 0
    search._scan_visible_search_items.return_value = (rows, False)

    result = await search.search_space_children(9, include_path=True)

    assert [row["parent_path"] for row in result["data"]] == [[], None, None, None, None]
    search.knowledge_file_repo.find_by_ids.assert_not_awaited()
    module.batch_check_verified_business_actions.assert_not_awaited()
