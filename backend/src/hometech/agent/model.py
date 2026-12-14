"""Direct OpenAI SDK adapter; the graph owns orchestration, not the SDK."""

from collections.abc import Callable

from openai import Omit, OpenAI
from openai.types.chat import ChatCompletionMessageParam, ChatCompletionToolUnionParam

from hometech.agent.replies import Reply, ReplyKind
from hometech.core.config import Settings
from hometech.core.limits import PROVIDER_TIMEOUT_SECONDS
from hometech.core.tracing import fields, observed
from hometech.models.conversations import CheckpointMessage, ProgressEvent


class ChatModel:
    """Adapt typed graph messages to direct SDK structured-output streaming."""

    def __init__(self, settings: Settings) -> None:
        """Construct a bounded-time SDK client without making a model request."""
        if settings.openai_api_key is None:
            raise ValueError("Configure an OpenAI API key before constructing the chat provider")
        self.settings = settings
        self.client = OpenAI(
            api_key=settings.openai_api_key.get_secret_value(),
            timeout=PROVIDER_TIMEOUT_SECONDS,
            max_retries=0,
        )

    @observed("sdk.chat", "LLM")
    def respond(
        self,
        messages: list[ChatCompletionMessageParam],
        tools: list[ChatCompletionToolUnionParam],
        emit: Callable[[ProgressEvent], None],
    ) -> CheckpointMessage:
        """Stream only parsed reply text and return plain checkpoint-compatible assistant fields."""
        fields(model=self.settings.openai_model)
        emitted = ""
        # The SDK parses structured output and streamed tool arguments. Only the
        # human-facing text field is emitted, never the JSON envelope or kind.
        with self.client.chat.completions.stream(
            model=self.settings.openai_model,
            messages=messages,
            tools=tools,
            tool_choice="auto",
            parallel_tool_calls=False,
            max_completion_tokens=self.settings.chat_max_output_tokens,
            response_format=Reply,
            stream_options={"include_usage": True},
            reasoning_effort="none" if self.settings.openai_model == "gpt-6-luna" else Omit(),
        ) as stream:
            for event in stream:
                if event.type != "content.delta" or not isinstance(event.parsed, dict):
                    continue
                partial = event.parsed.get("text", "")
                if isinstance(partial, str) and partial.startswith(emitted):
                    addition = partial[len(emitted) :]
                    if addition:
                        emit({"type": "delta", "text": addition})
                    emitted = partial
            completion = stream.get_final_completion()
            usage = getattr(completion, "usage", None)
            if usage:
                fields(
                    input_tokens=usage.prompt_tokens,
                    output_tokens=usage.completion_tokens,
                    cached_input_tokens=(
                        usage.prompt_tokens_details.cached_tokens
                        if usage.prompt_tokens_details
                        else 0
                    ),
                )
            message = completion.choices[0].message
        if message.tool_calls:
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.function.name,
                            "arguments": call.function.arguments,
                        },
                    }
                    for call in message.tool_calls
                ],
            }
        if message.refusal:
            return {
                "role": "assistant",
                "content": message.refusal,
                "reply_kind": ReplyKind.UNAVAILABLE_INFORMATION.value,
            }
        if message.parsed is None:
            raise ValueError("The response could not be parsed")
        return {
            "role": "assistant",
            "content": message.parsed.text,
            "reply_kind": message.parsed.kind.value,
        }

    def close(self) -> None:
        """Release the owned SDK HTTP connection pool."""
        self.client.close()
