"""Per-turn measurements for the authenticated Web assistant entry point."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import PurePosixPath
from threading import RLock
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from langchain_core.callbacks.base import BaseCallbackHandler
from loguru import logger

current_observation = ContextVar("web_board_observation", default=None)
current_workflow_deliveries = ContextVar("workflow_board_deliveries", default=None)
current_workbench_skill_observation = ContextVar("workbench_skill_observation", default=None)


@contextmanager
def observe_workbench_skill_reads(tenant_id, observation):
    token = current_workbench_skill_observation.set((tenant_id, observation) if observation else None)
    try:
        yield
    finally:
        current_workbench_skill_observation.reset(token)


@contextmanager
def observe_workflow_deliveries(receipts):
    token = current_workflow_deliveries.set(receipts)
    try:
        yield
    finally:
        current_workflow_deliveries.reset(token)


# Classify files when the assistant registers a generated delivery.
DOCUMENT_OUTPUT_SUFFIXES = {
    ".csv",
    ".doc",
    ".docx",
    ".gif",
    ".html",
    ".jpeg",
    ".jpg",
    ".pdf",
    ".png",
    ".ppt",
    ".pptx",
    ".svg",
    ".tsv",
    ".webp",
    ".xls",
    ".xlsx",
}


@dataclass(slots=True)
class _StreamUsage:
    """Check for cumulative snapshots without retaining chunks or changing LangChain's messages."""

    prompt: int = 0
    output: int = 0
    output_sum: int = 0
    count: int = 0
    starts_at_zero: bool = False
    finished: bool = False
    repeated_final: bool = False
    possible: bool = True

    def observe(self, usage: dict, finished: bool, receipt_only: bool) -> None:
        if not self.possible:
            return
        i, o, total = (usage.get(k) for k in ("input_tokens", "output_tokens", "total_tokens"))
        if not all(type(n) is int and n >= 0 for n in (i, o, total)) or not i or i + o != total:
            self.possible = False
            return
        if not self.count:
            self.prompt = i
            self.starts_at_zero = o == 0
        elif i != self.prompt or o < self.output:
            self.possible = False
            return
        if self.finished:
            # OpenAI-compatible streams can repeat the stop chunk's totals in an empty usage trailer.
            self.repeated_final = receipt_only and o == self.output
            self.possible = self.repeated_final
        self.finished |= finished
        self.count += 1
        self.output_sum += o
        self.output = o

    def resolve(self, merged: tuple[int, int]) -> tuple[int, int]:
        # Never replace authoritative totals, additive deltas, or a partial observation.
        cumulative = self.starts_at_zero and self.count >= 3 and self.output > 0 and self.finished
        if (
            self.possible
            and (self.repeated_final or cumulative)
            and merged == (self.prompt * self.count, self.output_sum)
        ):
            return self.prompt, self.output
        if self.possible and self.count > 1 and merged != (self.prompt, self.output):
            logger.debug("Board retained reported usage for an ambiguous stream with {} receipts", self.count)
        return merged


class BoardObservation(BaseCallbackHandler):
    """One observer per user request. Graph branches share it through ContextVar."""

    run_inline = True

    def __init__(self, asset_id, user_id, *, clock=monotonic):
        self.id = uuid4().hex
        self.asset_id = str(asset_id)
        self.user_id = user_id
        self.department_id = None
        self.clock = clock
        self.active = 0.0
        self.since = None
        self.tools = set()
        self.models = set()
        self.call_ids = {}
        self.facts = {}
        self.output_links = {}
        self.categories = {}
        self.tokens = {}
        self._stream_usage: dict[str, _StreamUsage] = {}
        self.started_at = None
        self.input_message_id = None
        self.version_members = set()
        self.delivered_files: dict[str, datetime] = {}
        self.started = False
        self.incomplete = False
        self.lock = RLock()

    def _tick(self, now):
        if self.since is not None and (not self.tools or self.models):
            self.active += now - self.since

    def start(self):
        self.started_at = datetime.now(UTC).replace(tzinfo=None)
        self.started = True
        self.since = self.clock()

    def finish(self):
        with self.lock:
            if self.since is not None:
                self._tick(self.clock())
                self.since = None
            if not self.started or self.tools or self.models or self.incomplete:
                return None
            return round(self.active, 3)

    def _transition(self, runs, run_id, entering):
        with self.lock:
            if self.since is None:
                return
            now = self.clock()
            self._tick(now)
            self.since = now
            if entering:
                runs.add(run_id)
            elif run_id in runs:
                runs.remove(run_id)
            else:
                self.incomplete = True

    def on_tool_start(self, serialized, input_str, *, run_id, **kwargs):
        logical_id = kwargs.get("tool_call_id") or self.call_ids.get(kwargs.get("parent_run_id"))
        if logical_id:
            self.call_ids[run_id] = logical_id
        self._transition(self.tools, run_id, True)

    def on_tool_end(self, output, *, run_id, **kwargs):
        self._transition(self.tools, run_id, False)

    def on_tool_error(self, error, *, run_id, **kwargs):
        self._transition(self.tools, run_id, False)

    def on_llm_start(self, serialized, prompts, *, run_id, **kwargs):
        self._transition(self.models, run_id, True)

    def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        self._transition(self.models, run_id, True)

    def on_llm_new_token(self, token, *, run_id, chunk=None, **kwargs):
        message = getattr(chunk, "message", None)
        usage = getattr(message, "usage_metadata", None)
        info = getattr(chunk, "generation_info", None) or {}
        finished = bool(
            info.get("finish_reason") or (getattr(message, "response_metadata", None) or {}).get("finish_reason")
        )
        if not isinstance(usage, dict):
            # Some servers send a separate stop marker before the final empty usage trailer.
            if finished:
                with self.lock:
                    stream = self._stream_usage.get(str(run_id))
                    if stream:
                        stream.finished = True
            return
        receipt_only = not (token or getattr(message, "content", None) or getattr(message, "tool_call_chunks", None))
        key = str(run_id)
        with self.lock:
            if key not in self._stream_usage:
                self._stream_usage[key] = _StreamUsage()
            self._stream_usage[key].observe(usage, finished, receipt_only)

    def on_llm_end(self, response, *, run_id, **kwargs):
        self._transition(self.models, run_id, False)
        with self.lock:
            stream = self._stream_usage.pop(str(run_id), None)
            if str(run_id) in self.tokens:
                return
        batches = getattr(response, "generations", None) or []
        metadata = (getattr(response, "llm_output", None) or {}).get("token_usage") or {}
        input_count = metadata.get("prompt_tokens")
        output_count = metadata.get("completion_tokens")
        if input_count is None or output_count is None:
            receipts = [
                getattr(getattr(batch[0], "message", None), "usage_metadata", None) for batch in batches if batch
            ]
            if receipts and all(
                isinstance(r, dict)
                and all(type(r.get(k)) is int and r[k] >= 0 for k in ("input_tokens", "output_tokens"))
                for r in receipts
            ):
                input_count = sum(r["input_tokens"] for r in receipts)
                output_count = sum(r["output_tokens"] for r in receipts)
        if all(type(n) is int and n >= 0 for n in (input_count, output_count)):
            counts = (input_count, output_count)
            if stream and len(batches) <= 1 and (not batches or len(batches[0]) == 1):
                counts = stream.resolve(counts)
            with self.lock:
                self.tokens[str(run_id)] = counts
                self.record("model", self.asset_id, "metered", run_id)

    def on_llm_error(self, error, *, run_id, **kwargs):
        with self.lock:
            self._stream_usage.pop(str(run_id), None)
        self._transition(self.models, run_id, False)

    def record(self, kind, asset_id, status, operation=None):
        key = (kind, str(asset_id), str(operation or uuid4().hex))
        with self.lock:
            if key in self.facts and kind in {"skill", "file", "version", "version_member"}:
                return
            self.facts[key] = (status, datetime.now(UTC).replace(tzinfo=None))

    def record_outputs(self, output):
        # Bind registration to files returned by this turn's interpreter.
        if not isinstance(output, dict):
            return
        for link in output.get("file_list") or []:
            if isinstance(link, str):
                try:
                    path = urlsplit(link).path
                except ValueError:
                    continue
                if path:
                    key = sha256(path.encode()).hexdigest()
                    self.output_links[link] = key
                    suffix = PurePosixPath(path).suffix.lower()
                    if suffix in {".png", ".jpeg", ".jpg", ".svg", ".webp", ".gif"}:
                        category = "image"
                    elif suffix in {".htm", ".html"}:
                        category = "page"
                    elif suffix in DOCUMENT_OUTPUT_SUFFIXES or suffix in {".md", ".txt"}:
                        category = "document"
                    else:
                        category = "other"
                    self.categories[key] = category

    def register_outputs(self, links, project="", version=""):
        """Only accept storage objects this run actually generated."""
        if bool(project.strip()) != bool(version.strip()):
            return "Provide both project and version for a code delivery."
        if not links or any(link not in self.output_links for link in links):
            return "Use the exact published file links returned by this task's code interpreter."
        keys = {self.output_links[link] for link in links}
        if project.strip():
            # The caller supplies the stable project identifier. The repository scopes it to the tenant.
            project_version = sha256(repr((project.strip(), version.strip())).encode()).hexdigest()
            self.categories[project_version] = (
                "page" if any(self.categories.get(k) == "page" for k in keys) else "other"
            )
            self.record("version", self.asset_id, "success", project_version)
            for key in keys:
                self.version_members.add(key)
                self.record("version_member", project_version, "included", key)
        else:
            for key in keys - self.version_members:
                self.record("file", self.asset_id, "success", key)
        return "Delivery recorded."


@contextmanager
def observe_knowledge(name, run_manager=None):
    observation = current_observation.get()
    prefix, separator, asset = name.partition("_")
    if observation is None or prefix != "knowledge" or not separator or not asset.isdigit():
        yield
        return
    run_id = getattr(run_manager, "run_id", None)
    operation = observation.call_ids.get(run_id, run_id)
    try:
        yield
    except Exception:
        observation.record("knowledge", asset, "failed", operation)
        raise
    else:
        observation.record("knowledge", asset, "success", operation)
