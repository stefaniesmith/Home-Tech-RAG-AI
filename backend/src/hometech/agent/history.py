"""Select complete historical exchanges and sanitize the provider message boundary."""

from typing import cast

from openai.types.chat import ChatCompletionMessageParam

from hometech.agent.context import ToolContext
from hometech.agent.prompts.prompt_loader import load_system_prompt
from hometech.ingestion.pipeline import tokenizer
from hometech.models.conversations import CheckpointMessage, GraphState


def model_messages(state: GraphState, context: ToolContext) -> list[ChatCompletionMessageParam]:
    """Budget historical text only; keep the current turn and its tool pairs intact.

    Retain a contiguous suffix of complete finalized exchanges. An unmatched user,
    draft, or historical tool result is never independently selected. The budget
    excludes system text, current messages, and provider envelope overhead.
    """
    current: list[CheckpointMessage] = []
    exchanges: list[list[CheckpointMessage]] = []
    pending: CheckpointMessage | None = None
    for message in state["messages"]:
        if message.get("turn_id") == state["turn_id"]:
            current.append(message)
        elif message["role"] == "user":
            pending = message
        elif (
            message["role"] == "assistant"
            and not message.get("tool_calls")
            and message.get("content")
            and "citations" in message
        ):
            if pending is not None and pending.get("turn_id") == message.get("turn_id"):
                exchanges.append([pending, message])
            pending = None

    selected: list[CheckpointMessage] = []
    used = 0
    for exchange in reversed(exchanges):
        cost = sum(
            len(tokenizer().encode(message.get("content") or "", disallowed_special=()))
            for message in exchange
        )
        if used + cost > context.settings.chat_history_tokens:
            break
        selected[0:0] = exchange
        used += cost

    def provider(message: CheckpointMessage) -> ChatCompletionMessageParam:
        return cast(
            ChatCompletionMessageParam,
            {
                key: value
                for key, value in message.items()
                if key in {"role", "content", "tool_calls", "tool_call_id"}
            },
        )

    return [
        {"role": "system", "content": load_system_prompt(context.device_id)},
        *map(provider, selected),
        *map(provider, current),
    ]
