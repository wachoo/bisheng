"""Request-local, opt-in summaries of tools executed on the server."""

import json
from pathlib import PurePosixPath
from urllib.parse import parse_qs, urlsplit

from langchain_core.callbacks import AsyncCallbackHandler
from loguru import logger

from bisheng.assistant.domain.services.assistant_turn import AssistantTurn
from bisheng.common.services.config_service import settings
from bisheng.tool.domain.services.executor import ToolExecutor
from bisheng_langchain.gpts.tools.code_interpreter.tool import CodeInterpreterTool


class AssistantApiResults(AsyncCallbackHandler):
    def __init__(self, tools, *, include_steps: bool, include_files: bool):
        self.include_steps = include_steps
        self.include_files = include_files
        self.tools = {tool.name: tool for tool in tools}
        storage = settings.get_minio_conf() if include_files else None
        self.bucket = storage.tmp_bucket if storage else None
        self.turn = AssistantTurn((storage.sharepoint, storage.endpoint) if storage else ())

    async def on_tool_start(self, serialized, input_str, *, run_id, parent_run_id=None, **kwargs):
        name = (serialized or {}).get("name")
        if name not in self.tools or parent_run_id in self.turn.tools:
            return
        category = "knowledge" if name.startswith("knowledge_") else "tool"
        if name == "read_assistant_skill":
            category = "skill"
        self.turn.start_tool(run_id, category, name)

    async def on_tool_end(self, output, *, run_id, **kwargs):
        step = self.turn.tools.get(run_id)
        if step is None:
            return
        result = getattr(output, "content", output)
        failed = getattr(output, "status", None) == "error"
        tool = self.tools[step["tool_key"]]
        # A custom tool with the interpreter's name must never mint a download entry.
        interpreter = isinstance(getattr(tool, "tool_instance", tool), CodeInterpreterTool)
        if interpreter:
            if isinstance(result, str):
                try:
                    result = json.loads(result)
                except ValueError:
                    result = None
            failed = failed or not isinstance(result, dict)
        if isinstance(tool, ToolExecutor):
            failed = failed or tool.result_failed(result)
        if interpreter and self.include_files and not failed:
            self.turn.record_executor_result(result)
        if step["category"] == "skill":
            failed = failed or result in ("Skill unavailable", "Skill file unavailable")
        self.turn.finish_tool(run_id, "failed" if failed else "success")

    async def on_tool_error(self, error, *, run_id, **kwargs):
        self.turn.finish_tool(run_id, "failed")

    def _files(self):
        for path, url in self.turn.generated_files.items():
            parts = urlsplit(url)
            if path.startswith(f"/{self.bucket}/") and parse_qs(parts.query).get("X-Amz-Signature"):
                yield {"name": PurePosixPath(path).name, "download_url": parts._replace(scheme="", netloc="").geturl()}

    def fields(self) -> dict:
        logger.info(
            "assistant_api_result calls={} failed={} collected_files={}",
            len(self.turn.steps),
            sum(step["status"] == "failed" for step in self.turn.steps),
            len(self.turn.generated_files),
        )
        fields = {}
        if self.include_steps:
            fields["steps"] = [
                {"type": step["category"], "name": step["tool_key"], "status": step["status"]}
                for step in self.turn.steps
            ]
        if self.include_files:
            fields["files"] = list(self._files())
        return fields
