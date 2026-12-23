from collections.abc import Sequence
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

NodeId = Annotated[int, Field(gt=0, strict=True)]


class KnowledgeScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    space_id: NodeId
    type: Literal["space", "folder", "file"]
    node_id: NodeId | None = None

    @model_validator(mode="after")
    def validate_node(self) -> Self:
        if (self.type == "space") != (self.node_id is None):
            raise ValueError("Only folders and files require a node ID")
        return self


def to_knowledge_scope_models(scopes: Sequence | None) -> list[KnowledgeScope] | None:
    if scopes is None:
        return None
    if not isinstance(scopes, (list, tuple)):
        raise ValueError("Expected an array of knowledge scopes")
    return list(dict.fromkeys(KnowledgeScope.model_validate(item) for item in scopes))


def normalize_knowledge_space_scopes(scopes: Sequence | None) -> list[dict] | None:
    nodes = to_knowledge_scope_models(scopes)
    return None if nodes is None else [node.model_dump(exclude_none=True) for node in nodes]


def scope_space_ids(scopes: Sequence) -> list[int]:
    return list(dict.fromkeys(node.space_id for node in to_knowledge_scope_models(scopes) or []))


def scopes_for_space(scopes: Sequence | None, space_id: int) -> list[KnowledgeScope] | None:
    nodes = to_knowledge_scope_models(scopes)
    return None if nodes is None else [node for node in nodes if node.space_id == space_id]
