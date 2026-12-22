"""Board accounting is independent from the merged message used by the agent."""

import asyncio
from types import SimpleNamespace

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGenerationChunk

from bisheng.common.board_observation import BoardObservation
from bisheng.company_board.domain.services.workbench_observation import model_receipts


def chunk(i, o, *, stop=False, content="x"):
    usage = {"input_tokens": i, "output_tokens": o, "total_tokens": i + o}
    return ChatGenerationChunk(
        message=AIMessageChunk(content=content, usage_metadata=usage),
        generation_info={"finish_reason": "stop"} if stop else None,
    )


def stop_marker():
    return ChatGenerationChunk(message=AIMessageChunk(""), generation_info={"finish_reason": "stop"})


class ReceiptStream(BaseChatModel):
    @property
    def _llm_type(self):
        return "board-meter-test"

    def _generate(self, *args, **kwargs):
        raise AssertionError("expected a stream")

    async def _astream(self, messages, **kwargs):
        # Input/output counts only, reproduced from a cumulative OpenAI-compatible response.
        for count in (0, 1, 7, 13, 19, 25, 31, 37, 43, 49, 55, 61, 67):
            yield chunk(24, count)
            await asyncio.sleep(0)
        yield chunk(24, 70, stop=True, content="")
        yield chunk(24, 70, content="")


async def test_interleaved_streams_meter_each_last_receipt_without_mutating_the_response():
    turn = BoardObservation("workbench", 4)
    turn.start()

    async def run():
        chunks = [part async for part in ReceiptStream().astream([HumanMessage("test")], config={"callbacks": [turn]})]
        assert sum(part.usage_metadata["total_tokens"] for part in chunks if part.usage_metadata) == 908

    await asyncio.gather(run(), run())
    rows = list(model_receipts(turn, turn.id, 1, 4, 5))
    assert len({row.id for row in rows}) == 2
    assert [(r.input_tokens, r.output_tokens) for r in rows] == [(24, 70), (24, 70)]
    assert turn.finish() is not None


@pytest.mark.parametrize(
    ("parts", "total", "expected"),
    [
        ([chunk(9, 3, stop=True), chunk(9, 3, content="")], (18, 6), (9, 3)),
        ([chunk(9, 3, stop=True, content=""), chunk(9, 3, stop=True, content="")], (18, 6), (9, 3)),
        ([chunk(9, 3), stop_marker(), chunk(9, 3, content="")], (18, 6), (9, 3)),
        ([chunk(9, 3), stop_marker(), chunk(9, 3)], (18, 6), (18, 6)),
        ([chunk(9, 3), stop_marker(), chunk(0, 3, content="")], (9, 6), (9, 6)),
        ([chunk(9, 0), chunk(9, 1), chunk(9, 5, stop=True)], (27, 6), (9, 5)),
        ([chunk(9, 3)], (9, 3), (9, 3)),
        ([chunk(9, 3), chunk(0, 2, stop=True)], (9, 5), (9, 5)),
        ([chunk(9, 3), chunk(9, 3, stop=True)], (18, 6), (18, 6)),
        ([chunk(9, 3), chunk(9, 2, stop=True), chunk(9, 2, content="")], (27, 7), (27, 7)),
        ([chunk(9, 3, stop=True), chunk(9, 3, content="")], (29, 7), (29, 7)),
        ([chunk(9, 3, stop=True), chunk(9, 3, content="")], (9, 3), (9, 3)),
    ],
)
def test_receipt_shapes(parts, total, expected):
    turn = BoardObservation("employee", 4)
    turn.on_llm_start({}, [], run_id="op")
    for part in parts:
        turn.on_llm_new_token("", chunk=part, run_id="op")
    usage = {"prompt_tokens": total[0], "completion_tokens": total[1]}
    response = SimpleNamespace(llm_output={"token_usage": usage}, generations=[])
    turn.on_llm_end(response, run_id="op")
    assert turn.tokens["op"] == expected
    assert tuple(usage.values()) == total


def test_aborted_stream_does_not_leak_a_receipt():
    turn = BoardObservation("employee", 4)
    turn.on_llm_start({}, [], run_id="op")
    turn.on_llm_new_token("", chunk=chunk(9, 3, stop=True), run_id="op")
    turn.on_llm_error(ValueError(), run_id="op")
    assert not turn.tokens and not turn.facts
    assert not turn._stream_usage
