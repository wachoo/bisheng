"""Keep per-user remote application responses out of browser and intermediary caches."""

from loguru import logger
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse


def is_remote_dify_request(path: str) -> bool:
    prefixes = ("/api/v1/remote-dify-apps", "/api/v1/workbench/remote-dify")
    return any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes)


class RemoteDifyNoStoreMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not is_remote_dify_request(scope["path"]):
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_no_store(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        try:
            await self.app(scope, receive, send_no_store)
        except Exception as exc:
            if response_started:
                raise
            # Database errors may include statements containing WebApp URLs.
            logger.error("{} {} failed ({})", scope["method"], scope["path"], type(exc).__name__)
            response = JSONResponse(
                status_code=500,
                content={"status_code": 500, "status_message": "Internal server error"},
            )
            await response(scope, receive, send_no_store)
