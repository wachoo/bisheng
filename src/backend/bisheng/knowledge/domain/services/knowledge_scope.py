"""Resolve the current subtree. A missing constraint and an empty set are distinct."""

from loguru import logger

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.errcode.knowledge_space import (
    SpaceFileNotFoundError,
    SpaceFolderNotFoundError,
    SpaceNotFoundError,
    SpacePermissionDeniedError,
)
from bisheng.common.errcode.permission import PermissionDeniedError
from bisheng.knowledge.domain.models.knowledge_file import FileType
from bisheng.knowledge.domain.models.knowledge_space_file import SpaceFileDao
from bisheng.knowledge.domain.schemas.knowledge_scope import KnowledgeScope


async def resolve_scope(
    space_id: int,
    scopes: list[KnowledgeScope] | None,
    user: UserPayload,
    *,
    unavailable: set[int] | None = None,
) -> set[int] | None:
    if scopes is None:
        return None
    from bisheng.knowledge.domain.services.knowledge_space_service import KnowledgeSpaceService

    nodes = {node for node in scopes if node.space_id == space_id}
    if any(node.type == "space" for node in nodes):
        return None
    service = KnowledgeSpaceService(None, user)
    files: set[int] = set()
    for node in nodes:
        try:
            if node.type == "file":
                file = await service._require_file_action(node.node_id, "visible", space_id=space_id)
                files.add(file.id)
            else:
                folder = await service._require_folder_action(space_id, node.node_id, "visible")
                children = await SpaceFileDao.get_children_by_prefix(space_id, f"{folder.file_level_path or ''}/{folder.id}")
                files.update(child.id for child in children if child.file_type == FileType.FILE.value)
        except (SpaceFileNotFoundError, SpaceFolderNotFoundError, SpaceNotFoundError,
                SpacePermissionDeniedError, PermissionDeniedError):
            if unavailable is not None:
                unavailable.add(space_id)
            logger.info("Knowledge scope item unavailable")
    logger.debug("Knowledge scope candidate count={}", len(files))
    return files
