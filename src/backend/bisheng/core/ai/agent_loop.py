"""Native tool-calling loop shared by daily chat and workstation-driven assistants."""

from langchain_core.runnables import RunnableConfig
from loguru import logger

DEFAULT_AGENT_MAX_ITERATIONS = 50


async def get_agent_max_iterations() -> int:
    """Return the DB-configured max recursion depth for the ReAct agent loop.

    Reads `daily_chat.agent_max_iterations` from the DB config (via
    ConfigService.aget_daily_chat_conf). Any failure path returns 50.
    The DailyChatConf field validator already normalises missing/invalid/
    <=0 values to 50, so this just a defensive wrapper over the async fetch.
    """
    try:
        from bisheng.common.services.config_service import settings as bisheng_settings

        conf = await bisheng_settings.aget_daily_chat_conf()
        n = int(conf.agent_max_iterations)
        return n if n > 0 else DEFAULT_AGENT_MAX_ITERATIONS
    except Exception as exc:
        logger.warning(f"Failed to read agent_max_iterations, falling back to 50: {exc}")
        return DEFAULT_AGENT_MAX_ITERATIONS


def handle_agent_tool_error(e: Exception) -> str:
    """Turn a tool execution error into ToolMessage content so the ReAct loop
    keeps running instead of crashing the whole agent stream.

    LangGraph's default ``handle_tool_errors`` (``_default_handle_tool_errors``)
    only swallows ``ToolInvocationError`` (bad-args validation) and re-raises
    everything else, so a genuine runtime failure (e.g. an upstream API
    returning 403) propagates out of ``astream_events`` and aborts the chat.
    Feeding the error back to the model as the tool's output lets the agent
    react to it (retry, pick another tool, or tell the user) like a normal
    observation.
    """
    logger.warning(f"[agent_chat] tool execution error fed back to model: {e!r}")
    return f"工具执行失败: {e}"


async def build_workstation_loop(model, tools, prompt):
    """Build the graph with caller-supplied tools and the configured recursion budget."""
    from langgraph.prebuilt import ToolNode, create_react_agent

    node = ToolNode(tools, handle_tool_errors=handle_agent_tool_error)
    graph = create_react_agent(model, node, prompt=prompt)
    return graph, RunnableConfig(recursion_limit=await get_agent_max_iterations())
