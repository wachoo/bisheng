"""Publishing status available to the remote application management surface."""

from bisheng.app_publish.domain.services.remote_dify_publish_service import RemoteDifyPublishService


async def get_remote_dify_publish_status(app_id: str, login_user) -> dict | None:
    return await RemoteDifyPublishService.get_status(app_id, login_user)
