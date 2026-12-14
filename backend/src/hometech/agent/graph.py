"""A bounded assistant/tool loop; permissions live in per-request runtime context."""

import json
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from hometech.agent.context import ToolContext
from hometech.agent.finalization import finalize
from hometech.agent.history import model_messages
from hometech.agent.replies import ReplyKind
from hometech.agent.tools import TOOLS, run_tool, tool_json
from hometech.core.limits import TOOL_CALLS_PER_ROUND
from hometech.core.tracing import fields, observed
from hometech.models.conversations import (
    CheckpointMessage,
    GraphState,
    GraphUpdate,
    ProgressEvent,
)
from hometech.models.enums import ToolName
from hometech.models.retrieval import ToolFailure, ToolResult
from hometech.services.errors import ApplicationError

# Compatibility alias: runtime and stored state remain ordinary dictionaries.
State = GraphState


def build_graph(
    checkpointer: BaseCheckpointSaver[Any],
) -> CompiledStateGraph[State, ToolContext, State, State]:
    """Wire bounded assistant, tool, and finalization nodes against the supplied checkpointer."""

    @observed("graph.assistant", "CHAIN")
    def assistant(state: State, runtime: Runtime[ToolContext]) -> GraphUpdate:
        """Run one provider step or produce the bounded-search fallback."""
        fields(rounds=state["rounds"])
        context = runtime.context
        writer = get_stream_writer()
        writer({"type": "status", "text": "Thinking…"})
        if state["rounds"] >= context.settings.chat_max_tool_rounds:
            response: CheckpointMessage = {
                "role": "assistant",
                "reply_kind": ReplyKind.UNAVAILABLE_INFORMATION.value,
                "content": "I couldn't find enough supporting information within this search. Could you make the question more specific?",
            }
        else:

            def emit(event: ProgressEvent) -> None:
                """Withhold provisional instructions until fresh evidence exists for this turn."""
                # Do not display unsupported draft instructions before evidence exists.
                # Clarifications without sources appear when the finalized reply is ready.
                if event.get("type") != "delta" or state["sources"]:
                    writer(event)

            response = context.model.respond(model_messages(state, context), TOOLS, emit)
        response = {**response, "id": str(uuid4()), "turn_id": state["turn_id"]}
        return {"messages": [*state["messages"], response]}

    @observed("graph.tools", "CHAIN")
    def tools(state: State, runtime: Runtime[ToolContext]) -> GraphUpdate:
        """Run bounded tool calls and append paired results while retaining source registration."""
        writer = get_stream_writer()
        sources = dict(state["sources"])
        messages = list(state["messages"])
        calls = messages[-1]["tool_calls"]
        # Bound tool fan-out even if a provider ignores parallel_tool_calls=False.
        for i, call in enumerate(calls):
            name = call["function"]["name"]
            writer(
                {
                    "type": "status",
                    "text": "Searching your manuals…"
                    if name == ToolName.SEARCH_MANUAL
                    else "Checking your devices…",
                }
            )
            try:
                if i >= TOOL_CALLS_PER_ROUND:
                    raise ValueError("Too many tool calls")
                result: ToolResult = run_tool(
                    name, json.loads(call["function"]["arguments"]), runtime.context, sources
                )
            except (ValueError, ApplicationError) as error:
                result = ToolFailure(
                    error="The requested information is unavailable. Check the device or ask for clarification."
                )
                if isinstance(error, ApplicationError) and error.status_code in {401, 503}:
                    raise
            messages.append(
                {
                    "id": str(uuid4()),
                    "role": "tool",
                    "name": name,
                    "tool_call_id": call["id"],
                    "content": tool_json(result),
                    "turn_id": state["turn_id"],
                }
            )
        return {"messages": messages, "sources": sources, "rounds": state["rounds"] + 1}

    builder = StateGraph(State, context_schema=ToolContext)
    builder.add_node("assistant", assistant)
    builder.add_node("tools", tools)
    builder.add_node("finalize", finalize)
    builder.add_edge(START, "assistant")
    builder.add_conditional_edges(
        "assistant",
        lambda state: "tools" if state["messages"][-1].get("tool_calls") else "finalize",
    )
    builder.add_edge("tools", "assistant")
    builder.add_edge("finalize", END)
    return builder.compile(checkpointer=checkpointer)
