"""Answer evidence policy, independent of graph construction and provider transport."""

import json
import re
from typing import cast

from langgraph.runtime import Runtime
from sqlalchemy.orm import Session

from hometech.agent.citations import normalize_citations
from hometech.agent.context import ToolContext
from hometech.agent.replies import ReplyKind
from hometech.core.tracing import observed
from hometech.models.conversations import (
    CheckpointCitation,
    CheckpointMessage,
    GraphState,
    GraphUpdate,
)
from hometech.models.enums import ToolName
from hometech.services.conversations import available_sources


@observed("finalization", "CHAIN")
def finalize(state: GraphState, runtime: Runtime[ToolContext]) -> GraphUpdate:
    """Finalize one answer with fresh evidence and a final SQL availability check."""
    response = state["messages"][-1].copy()
    text, references = supported_answer(state, response)
    with Session(runtime.context.engine) as db:
        ids = [state["sources"][ref]["chunk_id"] for ref in references]
        valid = available_sources(db, runtime.context.auth, ids)
    if any(id not in valid for id in ids):
        text = "The manual changed or became unavailable while I was answering. Please try again so I can check the current documentation."
        references = []
    response["content"] = text
    response["citations"] = [
        cast(CheckpointCitation, {"label": ref, **state["sources"][ref]}) for ref in references
    ]
    return {"messages": [*state["messages"][:-1], response], "answer": response}


def supported_answer(state: GraphState, response: CheckpointMessage) -> tuple[str, list[str]]:
    """Apply reply-kind and fresh-evidence rules without changing persisted state."""
    text = response.get("content") or "I couldn't complete that answer. Please try again."
    text = normalize_citations(text)
    try:
        kind = ReplyKind(response.get("reply_kind", ReplyKind.MANUAL_ANSWER.value))
    except ValueError:
        kind = ReplyKind.MANUAL_ANSWER
    device_lookup = any(
        message.get("turn_id") == state["turn_id"]
        and message.get("name") == ToolName.GET_USER_DEVICES
        and message["role"] == "tool"
        and isinstance(json.loads(message.get("content") or ""), list)
        for message in state["messages"]
    )
    if kind == ReplyKind.DEVICE_INFORMATION and not device_lookup:
        kind = ReplyKind.MANUAL_ANSWER
    needs_evidence = kind == ReplyKind.MANUAL_ANSWER
    references = list(dict.fromkeys(re.findall(r"\[(S\d+)\]", text)))
    invalid_references = any(ref not in state["sources"] for ref in references)
    if invalid_references:
        text = "I couldn't verify the sources for that answer. Please try asking a more specific question."
        references = []
    elif needs_evidence and state["sources"] and not references:
        text = "I found some documentation, but couldn't produce a supported answer. Could you make the question more specific?"
    searched = any(
        message.get("turn_id") == state["turn_id"]
        and any(
            call["function"]["name"] == ToolName.SEARCH_MANUAL
            for call in message.get("tool_calls", [])
        )
        for message in state["messages"]
    )
    if needs_evidence and searched and not state["sources"]:
        text = "I couldn't find supporting information in the available manuals. Could you confirm the device and describe what you need help with?"
        references = []
    if needs_evidence and not state["sources"] and not searched and not invalid_references:
        text = "I couldn't verify that answer against the device's manual. Please try asking a more specific question."
        references = []
    return text, references
