"""Exercise real SDK parsing against an in-memory HTTP transport, never the API."""

import json
from types import MethodType

import httpx
import pytest
from openai import OpenAI
from openai.resources.chat.completions import Completions

from hometech.agent.model import ChatModel
from hometech.agent.tools import TOOLS
from hometech.core.config import Settings

# Capture before the autouse no-OpenAI guard. Restore it only on a single client
# whose transport cannot access the network; other clients remain blocked.
_CREATE = Completions.create


@pytest.mark.parametrize("kind", ["limitation", "tool", "refusal"])
def test_structured_sdk_stream_with_offline_transport(monkeypatch, kind):
    seen = []

    def handle(request):
        body = json.loads(request.content)
        seen.append(body)
        assert body["response_format"]["type"] == "json_schema"
        assert body["response_format"]["json_schema"]["strict"] is True
        assert all(tool["function"]["strict"] for tool in body["tools"])
        if kind == "limitation":
            deltas = [
                {"role": "assistant", "content": '{"kind":"unavailable_information","text":"I don'},
                {"content": "'t know your purchase price." + '"}'},
            ]
            finish = "stop"
        elif kind == "tool":
            deltas = [
                {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "call-test",
                            "type": "function",
                            "function": {
                                "name": "search_manual",
                                "arguments": '{"query":"filter",',
                            },
                        }
                    ],
                },
                {"tool_calls": [{"index": 0, "function": {"arguments": '"device_id":null}'}}]},
            ]
            finish = "tool_calls"
        else:
            deltas = [{"role": "assistant", "refusal": "I can't help with that request."}]
            finish = "stop"
        frames = []
        for delta, reason in [(d, None) for d in deltas] + [({}, finish)]:
            frames.append(
                "data: "
                + json.dumps(
                    {
                        "id": "chatcmpl-offline",
                        "object": "chat.completion.chunk",
                        "created": 0,
                        "model": "gpt-4.1-mini",
                        "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
                    }
                )
                + "\n\n"
            )
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content="".join(frames) + "data: [DONE]\n\n",
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        client = OpenAI(api_key="offline-placeholder", http_client=http)
        monkeypatch.setattr(
            client.chat.completions, "create", MethodType(_CREATE, client.chat.completions)
        )
        monkeypatch.setattr("hometech.agent.model.OpenAI", lambda **kwargs: client)
        model = ChatModel(Settings(_env_file=None, openai_api_key="offline-placeholder"))
        emitted = []
        result = model.respond(
            [{"role": "user", "content": "How much did my TV cost?"}], TOOLS, emitted.append
        )
        assert len(seen) == 1
        if kind != "tool":
            # Checkpoint state must contain a plain string, not a custom Enum object.
            assert type(result["reply_kind"]) is str
        if kind == "limitation":
            assert result["reply_kind"] == "unavailable_information"
            assert result["content"] == "I don't know your purchase price."
            assert "".join(event["text"] for event in emitted) == result["content"]
        elif kind == "tool":
            assert json.loads(result["tool_calls"][0]["function"]["arguments"]) == {
                "query": "filter",
                "device_id": None,
            }
        else:
            assert result["reply_kind"] == "unavailable_information"
            assert result["content"] == "I can't help with that request."
        model.close()
