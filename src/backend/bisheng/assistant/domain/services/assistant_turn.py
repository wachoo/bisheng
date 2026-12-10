"""Presentation history for one assistant generation and its model callbacks."""

import json
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from bisheng.common.utils.delivery_links import visible_delivery_urls

# Assistant skill executors return a same-origin bucket path with a generated object ID.
_OBJECT_PATH = r"/[A-Za-z0-9.-]+/[0-9a-fA-F]{32}(?:[.][A-Za-z0-9_-]+)?"
_FILE_URL = re.compile(_OBJECT_PATH + r"(?:[?][a-zA-Z0-9._~%&=+/-]+)?")
# Treat fenced and inline Markdown code as literal text, including example links.
_DELIVERY_MARKDOWN = re.compile(
    r"^[ ]{0,3}(?P<fence>`{3,}|~{3,})[^\n]*\n[\s\S]*?(?:^[ ]{0,3}(?P=fence)[`~]*[ \t]*$|\Z)"
    r"|^(?: {4}|\t)[^\n]*"
    r"|(?P<ticks>`+)[\s\S]*?(?P=ticks)"
    r"|(?P<image>!)?\[(?P<label>[^\[\]\n]*)\]\((?:<(?P<angle>[^<>\n]+)>|(?P<plain>[^()\s]+))\)",
    re.MULTILINE,
)


def _output_path(target):
    path = unquote(target.removeprefix("./").removeprefix("/"))
    if not path.startswith("output/") or ".." in PurePosixPath(path).parts or "?" in path or "#" in path:
        return None
    return path


def _download_label(path):
    suffix = PurePosixPath(path).suffix[1:].upper()
    return "下载 Word 文档" if suffix == "DOCX" else f"下载{suffix}文件"


def _storage_path(url, storage_hosts):
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in {"", "http", "https"} or (parts.netloc and parts.netloc.lower() not in storage_hosts):
        return None
    return parts.path if _FILE_URL.fullmatch(parts.path) else None


def _executor_files(output, storage_hosts):
    if isinstance(output, str):
        try:
            output = json.loads(output)
        except ValueError:
            return {}
    if not isinstance(output, dict) or output.get("error"):
        return {}
    if "exitcode" in output:
        if type(output["exitcode"]) is not int or output["exitcode"] != 0:
            return {}
    elif "error" not in output or not isinstance(output.get("results"), list):
        return {}
    urls = output.get("file_list")
    if not isinstance(urls, list):
        return {}
    return {path: url for url in urls if isinstance(url, str) and (path := _storage_path(url, storage_hosts))}


class AssistantTurn:
    def __init__(self, storage_hosts=()):
        self.answer_chunks: list[str] = []
        self.steps: list[dict] = []
        self.tools: dict[str, dict] = {}

        self.generated_files: dict[str, str] = {}
        self.generated_file_times: dict[str, datetime] = {}
        self.storage_hosts = {
            urlsplit(host if "://" in host else f"//{host}").netloc.lower()
            for host in storage_hosts if isinstance(host, str) and host
        }

    def record_executor_result(self, output):
        files = _executor_files(output, self.storage_hosts)
        if files:
            from bisheng.company_board.domain.services.deliveries import signed_upload_time

            produced_at = datetime.now(UTC)
            self.generated_files.update(files)
            for path, url in files.items():
                self.generated_file_times.setdefault(path, signed_upload_time(url) or produced_at)

    def deliver_files(self, answer, history):
        if not isinstance(answer, str):
            return answer
        links = [match for match in _DELIVERY_MARKDOWN.finditer(answer) if match["label"] is not None and not match["image"]]
        available = {}
        targets = [match["angle"] or match["plain"] for match in links]
        # Earlier files only repair explicit object URLs. A local output path
        # belongs to the current turn's workspace.
        if any(_storage_path(target, self.storage_hosts) for target in targets):
            from langchain_core.messages import ToolMessage

            for message in history:
                if isinstance(message, ToolMessage) and message.name == "bisheng_code_interpreter":
                    available.update(_executor_files(message.content, self.storage_hosts))
        available.update(self.generated_files)

        outputs = {path for target in targets if (path := _output_path(target))}
        replacements = []
        linked = set()
        for match, target in zip(links, targets, strict=True):
            key = _storage_path(target, self.storage_hosts)
            local = _output_path(target)
            if local and self.generated_files:
                suffix = PurePosixPath(local).suffix.lower()
                files = [path for path in self.generated_files if PurePosixPath(path).suffix.lower() == suffix]
                aliases = [path for path in outputs if PurePosixPath(path).suffix.lower() == suffix]
                # The executor returns object URLs without original filenames.
                # Only match one local filename to one verified product of that type.
                key = files[0] if suffix and len(files) == len(aliases) == 1 else None
            elif key not in available:
                continue

            label = match["label"]
            start = match.start()
            if key in linked and label == _download_label(key) and answer[:start].endswith("\n\n") and (
                match.end() == len(answer) or answer[match.end()] == "\n"
            ):
                # Older answers can already contain the automatically appended download paragraph.
                start -= 2
                replacement = ""
            elif key in linked or key is None:
                # Multiple same-format products have no trustworthy filename mapping.
                # Their verified download links are appended below.
                replacement = label
            else:
                linked.add(key)
                replacement = f"[{label}]({available[key]})"
            replacements.append((start, match.end(), replacement))

        for start, end, replacement in reversed(replacements):
            answer = answer[:start] + replacement + answer[end:]
        return answer + self.download_links(linked)

    def published_file_times(self, answer, attachments=()) -> dict[str, datetime]:
        if not self.generated_file_times:
            return {}
        links = list(attachments)
        if isinstance(answer, str):
            links.extend(visible_delivery_urls(answer))
        paths = {_storage_path(link, self.storage_hosts) for link in links}
        return {path: at for path in paths if (at := self.generated_file_times.get(path)) is not None}

    def download_links(self, linked):
        answer = ""
        for path, url in self.generated_files.items():
            if path not in linked:
                answer += f"\n\n[{_download_label(path)}]({url})"
        return answer

    def record_token(self, token: str, reasoning: str):
        if token:
            self.answer_chunks.append(token)
        if reasoning:
            if not self.steps or self.steps[-1]["type"] != "reasoning":
                self.steps.append({"type": "reasoning", "chunks": []})
            self.steps[-1]["chunks"].append(reasoning)

    def start_tool(self, run_id: str, category: str, tool_key: str):
        step = {"type": "tool", "run_id": run_id, "category": category, "tool_key": tool_key, "status": "stopped"}
        self.steps.append(step)
        self.tools[run_id] = step

    def finish_tool(self, run_id: str, status: str):
        if run_id in self.tools:
            self.tools[run_id]["status"] = status

    def timeline(self) -> list[dict]:
        return [
            {"type": "reasoning", "text": "".join(step["chunks"])} if step["type"] == "reasoning" else step.copy()
            for step in self.steps
        ]


# A cached callback may serve several generations. Tasks spawned by LangChain
# inherit the context of the generation that invoked them.
current_assistant_turn: ContextVar[AssistantTurn | None] = ContextVar("current_assistant_turn", default=None)
