"""F087 P1: BishengSummarizationMiddleware replaces deepagents' summarization per task.

Covers the budgets (spec AC-21, AC-24), the summary retry/failure contract
(AC-17, AC-18), the unknown-window equivalence with the framework (AC-08) and
the harness-profile swap itself (design decision 7).
"""

from __future__ import annotations

from typing import Any

import pytest
from deepagents import create_deep_agent
from deepagents.backends import StateBackend
from deepagents.graph import DeepAgentState
from deepagents.middleware.summarization import SummarizationMiddleware, create_summarization_middleware
from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.exceptions import ContextOverflowError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from bisheng.common.errcode.linsight import LinsightContextCompressFailedError
from bisheng.common.services.llm_error_classifier import classify_for_event
from bisheng.linsight.domain.services.context_budget import (
    BishengSummarizationMiddleware,
    bisheng_summarization,
    estimate_tokens,
)


class _SummaryProbeModel(BaseChatModel):
    """Agent turns from ``replies``; summary calls (no system message) follow ``summaries``."""

    replies: Any = None
    summaries: Any = None
    summary_calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "summary-probe"

    def _get_ls_params(self, stop=None, **kwargs):
        return {"ls_provider": "f087-summary-probe", "ls_model_name": "probe"}

    def bind_tools(self, *args, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if not any(isinstance(m, SystemMessage) for m in messages):
            self.summary_calls += 1
            outcome = next(self.summaries)
            if isinstance(outcome, Exception):
                raise outcome
            return ChatResult(generations=[ChatGeneration(message=AIMessage(outcome))])
        return ChatResult(generations=[ChatGeneration(message=next(self.replies))])


def _model(replies=(), summaries=(), profile=None) -> _SummaryProbeModel:
    return _SummaryProbeModel(replies=iter(replies), summaries=iter(summaries), profile=profile)


# --------------------------------------------------------------------------- #
# Construction: unknown window == framework defaults; known window == budgets
# --------------------------------------------------------------------------- #


def test_unknown_window_matches_the_framework_defaults():
    model = _model()
    ours = BishengSummarizationMiddleware(model, StateBackend(), usable_input=None)
    framework = create_summarization_middleware(model, StateBackend())

    assert ours._lc_helper.trigger == framework._lc_helper.trigger
    assert ours._lc_helper.keep == framework._lc_helper.keep
    assert ours._lc_helper.trim_tokens_to_summarize == framework._lc_helper.trim_tokens_to_summarize is None
    assert ours._truncate_args_trigger == framework._truncate_args_trigger
    assert ours._truncate_args_keep == framework._truncate_args_keep


def test_known_window_budgets():
    model = _model(profile={"max_input_tokens": 100_000})
    ours = BishengSummarizationMiddleware(model, StateBackend(), usable_input=100_000)

    assert ours._lc_helper.trigger == ("fraction", 0.85)
    assert ours._lc_helper.keep == ("fraction", 0.10)
    assert ours._lc_helper.trim_tokens_to_summarize == 50_000  # summary input <= half the usable input
    assert ours.token_counter is estimate_tokens  # partial counts stay a pure estimate


def test_known_window_counts_from_the_usage_base():
    model = _model(profile={"max_input_tokens": 100_000})
    ours = BishengSummarizationMiddleware(model, StateBackend(), usable_input=100_000)
    messages = [
        HumanMessage(content="q"),
        AIMessage(
            content="",
            tool_calls=[{"name": "fetch", "args": {}, "id": "f"}],
            usage_metadata={"input_tokens": 79_990, "output_tokens": 10, "total_tokens": 80_000},
        ),
        ToolMessage(content="中文结果" * 2500, tool_call_id="f"),  # 10000 CJK chars
    ]

    total = ours._count_tokens(messages, SystemMessage(content="system"), [])

    # 80000 reported + ~10000 for the newer tool result: over 85% of 100000.
    assert total >= 90_000


@pytest.mark.parametrize("chars", [595, 120_000])
async def test_inflated_usage_does_not_block_followup_or_force_summary(chars):
    window = 1_048_576
    model = _model(profile={"max_input_tokens": window})
    mw = BishengSummarizationMiddleware(model, StateBackend(), window)
    reply = AIMessage(
        content="答" * chars,
        response_metadata={"model_provider": "f087-summary-probe"},
        usage_metadata={"input_tokens": 1_348_965, "output_tokens": 17_248, "total_tokens": 1_366_213},
    )
    messages = [HumanMessage("绘图"), reply, HumanMessage("继续")]
    request = ModelRequest(model=model, messages=messages, tools=[], state={"messages": messages})
    seen = []

    async def handler(req):
        assert mw._count_tokens(req.messages, req.system_message, req.tools) == estimate_tokens(messages)
        seen.append([m.content for m in req.messages])
        return ModelResponse(result=[AIMessage("ok")])

    await mw.awrap_model_call(request, handler)
    assert seen == [[m.content for m in messages]]
    assert model.summary_calls == 0
    assert reply.usage_metadata["total_tokens"] == 1_366_213


def test_reduced_history_does_not_reuse_pre_summary_usage():
    model = _model(profile={"max_input_tokens": 10_000})
    mw = BishengSummarizationMiddleware(model, StateBackend(), 10_000)
    reply = AIMessage("答", usage_metadata={"input_tokens": 9650, "output_tokens": 10, "total_tokens": 9660})
    _, kept = mw._partition_messages([AIMessage("旧" * 9600), reply, HumanMessage("继续")], 1)
    reduced = [*mw._build_new_messages_with_path("摘要", None), *kept]
    system = SystemMessage("规则")
    tools = [{"name": "fetch", "description": "获取数据"}]
    assert mw._count_tokens(reduced, system, tools) == estimate_tokens([system, *reduced], tools)
    assert reply.usage_metadata["total_tokens"] == 9660


@pytest.mark.parametrize("new_total", [None, 2500])
def test_resume_after_summary_counts_only_post_summary_receipts(new_total):
    model = _model(profile={"max_input_tokens": 10_000})
    mw = BishengSummarizationMiddleware(model, StateBackend(), 10_000)
    kept = AIMessage("答", usage_metadata={"input_tokens": 9650, "output_tokens": 10, "total_tokens": 9660})
    usage = {"input_tokens": 2490, "output_tokens": 10, "total_tokens": new_total} if new_total else None
    messages = [HumanMessage("旧"), kept, AIMessage("新", usage_metadata=usage), HumanMessage("继续")]
    summary = mw._build_new_messages_with_path("摘要", None)[0]
    event = {"summary_message": summary, "cutoff_index": 1}
    request = ModelRequest(model=model, messages=messages, state={"messages": messages, "_summarization_event": event})
    effective = mw._get_effective_messages(request)
    expected = new_total + estimate_tokens(messages[-1:]) if new_total else estimate_tokens(effective)
    assert mw._count_tokens(effective, None, []) == expected
    assert kept.usage_metadata["total_tokens"] == 9660


async def test_inflated_usage_does_not_bypass_real_system_prompt_overflow():
    model = _model(profile={"max_input_tokens": 10_000})
    mw = BishengSummarizationMiddleware(model, StateBackend(), 10_000)
    reply = AIMessage("答", usage_metadata={"input_tokens": 12000, "output_tokens": 10, "total_tokens": 12010})
    req = ModelRequest(model=model, messages=[reply, HumanMessage("继续")], system_message=SystemMessage("大" * 11_000))

    async def handler(request):
        assert mw._count_tokens(request.messages, request.system_message, request.tools) >= 11_000
        raise ContextOverflowError("provider rejected oversized system prompt")

    with pytest.raises(ContextOverflowError, match="provider rejected"):
        await mw.awrap_model_call(req, handler)


def test_name_survives_the_framework_exclusion():
    ours = BishengSummarizationMiddleware(_model(), StateBackend(), usable_input=None)
    assert ours.name == "BishengSummarizationMiddleware"
    assert create_summarization_middleware(_model(), StateBackend()).name == "SummarizationMiddleware"


# --------------------------------------------------------------------------- #
# Summary failure: retry once, then fail the task (never continue on the error text)
# --------------------------------------------------------------------------- #


async def test_summary_failure_is_retried_once():
    model = _model(summaries=[RuntimeError("timeout"), "recovered summary"])
    ours = BishengSummarizationMiddleware(model, StateBackend(), usable_input=None)

    summary = await ours._acreate_summary([HumanMessage(content="old step")])

    assert summary == "recovered summary"
    assert model.summary_calls == 2


async def test_summary_failing_twice_raises():
    model = _model(summaries=[RuntimeError("timeout"), RuntimeError("timeout")])
    ours = BishengSummarizationMiddleware(model, StateBackend(), usable_input=None)

    with pytest.raises(LinsightContextCompressFailedError):
        await ours._acreate_summary([HumanMessage(content="old step")])


def test_sync_summary_failing_twice_raises():
    model = _model(summaries=[RuntimeError("x"), RuntimeError("x")])
    ours = BishengSummarizationMiddleware(model, StateBackend(), usable_input=None)

    with pytest.raises(LinsightContextCompressFailedError):
        ours._create_summary([HumanMessage(content="old step")])


# --------------------------------------------------------------------------- #
# The harness-profile swap, end to end on a real deep agent
# --------------------------------------------------------------------------- #


@tool
def fetch(page: int) -> str:
    """Fetch one page."""
    return f"第{page}页 " + "内容" * 3000


def _build(model, usable_input):
    """Mirror agent_factory: ours first in the main and the subagent middleware lists."""
    backend = StateBackend()
    with bisheng_summarization(model):
        return create_deep_agent(
            model=model,
            tools=[fetch],
            middleware=[BishengSummarizationMiddleware(model, backend, usable_input)],
            subagents=[
                {
                    "name": "general-purpose",
                    "description": "r",
                    "system_prompt": "r",
                    "tools": [fetch],
                    "middleware": [BishengSummarizationMiddleware(model, backend, usable_input)],
                }
            ],
            state_schema=DeepAgentState,
            backend=backend,
            checkpointer=InMemorySaver(),
        )


@pytest.fixture
def instances(monkeypatch):
    created: list = []
    framework_calls = {"n": 0}
    original_init = BishengSummarizationMiddleware.__init__

    def recording_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        created.append(self)

    original_awrap = SummarizationMiddleware.awrap_model_call

    async def counting_awrap(self, request, handler):
        if not isinstance(self, BishengSummarizationMiddleware):
            framework_calls["n"] += 1
        return await original_awrap(self, request, handler)

    monkeypatch.setattr(BishengSummarizationMiddleware, "__init__", recording_init)
    monkeypatch.setattr(SummarizationMiddleware, "awrap_model_call", counting_awrap)
    return created, framework_calls


async def test_main_and_subagent_get_bisheng_summarization(instances):
    created, framework_calls = instances
    delegate = AIMessage(
        "", tool_calls=[{"name": "task", "args": {"description": "d", "subagent_type": "general-purpose"}, "id": "t"}]
    )
    model = _model(
        replies=[delegate, AIMessage("sub done"), AIMessage("main done")], profile={"max_input_tokens": 50_000}
    )

    agent = _build(model, 50_000)
    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": "go"}]}, {"configurable": {"thread_id": "t"}}
    )

    assert result["messages"][-1].content == "main done"
    assert len(created) == 2  # one per graph
    assert all(mw._lc_helper.trim_tokens_to_summarize == 25_000 for mw in created)
    assert framework_calls["n"] == 0


async def test_compression_with_failing_summary_fails_as_compress_failed(instances):
    fetches = [AIMessage("", tool_calls=[{"name": "fetch", "args": {"page": i}, "id": f"f{i}"}]) for i in range(4)]
    # Each fetch result is ~3000 CJK tokens: the 4th request crosses 85% of 12000
    # under the CJK counter (it would not under chars/4) and compression starts.
    model = _model(
        replies=[*fetches, AIMessage("done")],
        summaries=[RuntimeError("summary model down"), RuntimeError("summary model down")],
        profile={"max_input_tokens": 12_000},
    )

    agent = _build(model, 12_000)
    with pytest.raises(LinsightContextCompressFailedError) as info:
        await agent.ainvoke({"messages": [{"role": "user", "content": "读完"}]}, {"configurable": {"thread_id": "t"}})

    try:
        raise RuntimeError("Task execution failed") from info.value
    except RuntimeError as wrapped:
        classified = classify_for_event(wrapped)
    assert (classified.error_type, classified.error_code) == ("context_compress_failed", 11076)
    assert model.summary_calls == 2


def test_assembling_outside_the_block_fails_loudly():
    model = _model()
    with bisheng_summarization(model):
        pass  # registers the provider

    with pytest.raises(RuntimeError, match="outside bisheng_summarization"):
        create_deep_agent(model=model, tools=[], checkpointer=InMemorySaver())


# --------------------------------------------------------------------------- #
# Review fixes: the summary input is trimmed, never emptied
# --------------------------------------------------------------------------- #


def _history(steps: int, chars_per_result: int) -> list:
    messages = [HumanMessage(content="读完这批文档并写报告")]
    for i in range(steps):
        messages.append(AIMessage("", tool_calls=[{"name": "fetch", "args": {"page": i}, "id": f"f{i}"}]))
        messages.append(ToolMessage(content=f"第{i}页 " + "内容" * chars_per_result, tool_call_id=f"f{i}"))
    return messages


def test_real_scale_history_produces_a_real_summary():
    """40 steps, ~80K tokens, usable 100K: the summary model must actually be called."""
    model = _model(summaries=["真实摘要"], profile={"max_input_tokens": 100_000})
    ours = BishengSummarizationMiddleware(model, StateBackend(), usable_input=100_000)

    summary = ours._create_summary(_history(40, 1000))

    assert summary == "真实摘要"
    assert model.summary_calls == 1


def test_trimmed_summary_input_keeps_the_instruction_and_the_newest_steps():
    ours = BishengSummarizationMiddleware(_model(profile={"max_input_tokens": 100_000}), StateBackend(), 100_000)
    history = _history(40, 1000)

    trimmed = ours._trim_for_summary(history)

    assert trimmed[0] is history[0]  # the task instruction
    assert trimmed[-1] is history[-1]  # the newest step
    assert not isinstance(trimmed[1], ToolMessage)  # no orphaned tool result
    assert estimate_tokens(trimmed) <= 50_000


def test_a_single_oversized_step_is_clipped_not_dropped():
    ours = BishengSummarizationMiddleware(_model(profile={"max_input_tokens": 10_000}), StateBackend(), 10_000)
    history = _history(1, 20_000)  # one tool result ~20K tokens > the 5K summary budget

    trimmed = ours._trim_for_summary(history)

    assert trimmed and estimate_tokens(trimmed) <= 5_000 + 10


def test_too_long_to_summarize_counts_as_a_failure():
    class _Empty(BishengSummarizationMiddleware):
        def _trim_for_summary(self, messages):
            return []

    model = _model(profile={"max_input_tokens": 100_000})
    ours = _Empty(model, StateBackend(), usable_input=100_000)
    ours._lc_helper._trim_messages_for_summary = ours._trim_for_summary

    with pytest.raises(LinsightContextCompressFailedError):
        ours._create_summary(_history(3, 100))


async def test_subagent_summary_failure_fails_the_task_as_compress_failed():
    """SubagentContextOverflowMiddleware only absorbs overflows; a compression failure
    inside the researcher must still end the whole task as context_compress_failed."""
    from bisheng.core.config.settings import LinsightConf
    from bisheng.linsight.domain.services.resilience_middleware import (
        SubagentContextOverflowMiddleware,
        build_resilience_middleware,
    )

    delegate = AIMessage(
        "", tool_calls=[{"name": "task", "args": {"description": "d", "subagent_type": "general-purpose"}, "id": "t"}]
    )
    sub_fetches = [AIMessage("", tool_calls=[{"name": "fetch", "args": {"page": i}, "id": f"s{i}"}]) for i in range(4)]
    model = _model(
        replies=[delegate, *sub_fetches, AIMessage("sub done"), AIMessage("main done")],
        summaries=[RuntimeError("down"), RuntimeError("down")],
        profile={"max_input_tokens": 12_000},
    )
    backend = StateBackend()
    conf = LinsightConf()
    researcher_resilience = build_resilience_middleware(conf, is_subagent=True)
    with bisheng_summarization(model):
        agent = create_deep_agent(
            model=model,
            tools=[fetch],
            middleware=[
                BishengSummarizationMiddleware(model, backend, 12_000),
                build_resilience_middleware(conf, is_subagent=False),
                SubagentContextOverflowMiddleware(researcher_resilience, {}),
            ],
            subagents=[
                {
                    "name": "general-purpose",
                    "description": "r",
                    "system_prompt": "r",
                    "tools": [fetch],
                    "middleware": [BishengSummarizationMiddleware(model, backend, 12_000), researcher_resilience],
                }
            ],
            state_schema=DeepAgentState,
            backend=backend,
            checkpointer=InMemorySaver(),
        )

    with pytest.raises(LinsightContextCompressFailedError):
        await agent.ainvoke({"messages": [{"role": "user", "content": "go"}]}, {"configurable": {"thread_id": "t"}})
