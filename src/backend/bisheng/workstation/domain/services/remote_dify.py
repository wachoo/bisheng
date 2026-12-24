"""A successful Dify launch updates personal Workbench history."""

from starlette.concurrency import run_in_threadpool

from bisheng.app_runtime.application.remote_dify import RemoteDifyAppService
from bisheng.database.models.user_link import UserLinkDao
from bisheng.workstation.domain.services.constants import USED_APP_RECENT_TYPE


async def _record_open(user_id: int, app_id: str) -> None:
    await run_in_threadpool(UserLinkDao.touch_user_link, user_id=user_id, type=USED_APP_RECENT_TYPE, type_detail=app_id)


async def launch_remote_dify(app_id: str, login_user, *, supports_redirect: bool = False) -> dict:
    return await RemoteDifyAppService.launch(
        app_id, login_user, record_open=_record_open, supports_redirect=supports_redirect
    )
