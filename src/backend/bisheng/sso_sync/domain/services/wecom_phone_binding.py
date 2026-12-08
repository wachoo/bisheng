"""Bind a phone returned by WeCom to the employee who requested authorization."""

from bisheng.sso_sync.domain.repositories.wecom_phone_binding import bind_wecom_phone
from bisheng.sso_sync.domain.services.wecom_login_state import WeComPhoneState


async def bind_verified_phone(binding: WeComPhoneState, phone: str) -> str:
    return await bind_wecom_phone(
        config_id=binding.config_id,
        corpid=binding.corpid,
        agent_id=binding.agent_id,
        user_id=binding.user_id,
        external_id=binding.userid,
        phone=phone,
    )
