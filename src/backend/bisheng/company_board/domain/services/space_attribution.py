import json
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from bisheng.common.errcode.company_board import BoardLedgerInvalidError
from bisheng.company_board.domain.repositories.space_attribution import latest_rules, list_space_choices, write_rules
from bisheng.company_board.domain.services.asset_context import options, today
from bisheng.company_board.domain.services.boards import require_access, tenant_for
from bisheng.core.database import get_async_db_session


class SpaceAttributionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: Literal["department", "space"]
    ids: list[PositiveInt] = Field(min_length=1, max_length=500)
    clear: bool = False
    topic: UUID | None = None
    knowledge_category_id: UUID | None = None


async def space_attribution_settings(user):
    await require_access(user, "manage")
    tenant, day = tenant_for(user), today()
    settings = await options(tenant, day.year)
    async with get_async_db_session() as db:
        departments, spaces = await list_space_choices(db, tenant)
        rules = await latest_rules(db, tenant, day)
    return {
        **settings,
        "departments": departments,
        "spaces": spaces,
        "rules": {key: json.loads(row.payload) for key, row in rules.items()},
    }


async def save_space_attribution(user, body):
    await require_access(user, "manage")
    tenant, day = tenant_for(user), today()
    settings = await options(tenant, day.year)
    payload = {}
    if not body.clear:
        topic_id = str(body.topic) if body.topic else settings["default_topic"]
        topic = next((item for item in settings["topics"] if item["id"] == topic_id), None)
        category_id = (
            str(body.knowledge_category_id) if body.knowledge_category_id else settings["default_knowledge_category_id"]
        )
        category = next((item for item in settings["categories"] if item["id"] == category_id), None)
        if (topic_id and not topic) or not category:
            raise BoardLedgerInvalidError(msg="请选择当前租户可用的专题和业务分类")
        payload = {
            "topic": topic_id,
            "topic_name": topic["name"] if topic else "",
            "knowledge_category_id": category_id,
            "knowledge_category_name": category["name"],
        }
    async with get_async_db_session() as db:
        return {"changed": await write_rules(db, tenant, user.user_id, day, body.scope, body.ids, payload)}
