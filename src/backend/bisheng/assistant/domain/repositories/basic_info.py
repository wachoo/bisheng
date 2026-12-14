from datetime import datetime

from sqlmodel import select

from bisheng.common.errcode.assistant import AssistantNameRepeatError, AssistantNotEditError, AssistantNotExistsError
from bisheng.core.database import get_async_db_session
from bisheng.database.models.assistant import Assistant, AssistantStatus


async def save_basic_info(assistant_id: str, *, name: str, desc: str, logo: str | None) -> Assistant:
    async with get_async_db_session() as db:
        # Check publication under the same row lock as the metadata write.
        query = select(Assistant).where(Assistant.id == assistant_id, Assistant.is_delete == 0).with_for_update()
        assistant = (await db.exec(query)).first()
        if assistant is None:
            raise AssistantNotExistsError()
        if assistant.status == AssistantStatus.ONLINE.value:
            raise AssistantNotEditError()
        if name != assistant.name:
            duplicate = select(Assistant.id).where(
                Assistant.tenant_id == assistant.tenant_id,
                Assistant.user_id == assistant.user_id,
                Assistant.id != assistant.id,
                Assistant.is_delete == 0,
                Assistant.name == name,
            )
            if (await db.exec(duplicate)).first() is not None:
                raise AssistantNameRepeatError()
            assistant.name = name
        assistant.desc = desc
        if logo:
            assistant.logo = logo
        assistant.update_time = datetime.now()
        await db.commit()
        await db.refresh(assistant)
        return assistant
