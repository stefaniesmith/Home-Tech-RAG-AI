from types import SimpleNamespace
from uuid import uuid4

import pytest

from hometech.agent.history import model_messages
from hometech.agent.prompts.prompt_loader import load_system_prompt, render_prompt
from hometech.agent.replies import ReplyKind
from hometech.ingestion.pipeline import tokenizer


def prepare(messages, budget=100):
    return model_messages(
        {"messages": messages, "turn_id": "now"},
        SimpleNamespace(settings=SimpleNamespace(chat_history_tokens=budget), device_id=None),
    )[1:]


def exchange(question="hello", answer="hi", turn="old"):
    return [
        {"role": "user", "content": question, "turn_id": turn},
        {"role": "assistant", "content": answer, "turn_id": turn, "citations": []},
    ]


def test_prompt_substitution_and_literal_braces():
    device = uuid4()
    prompt = load_system_prompt(device)
    assert str(device) in prompt
    assert "{{" not in prompt
    for kind in ReplyKind:
        assert kind.value in prompt
    assert "No device is selected." in load_system_prompt()
    template = " ".join("{{" + kind.name + "}}" for kind in ReplyKind)
    template += ' {{DEVICE_CONTEXT}} {"literal": true}'
    assert render_prompt(template, None).endswith('{"literal": true}')
    for broken in [template.replace("{{SOCIAL}}", ""), template + "{{UNKNOWN}}"]:
        with pytest.raises(ValueError):
            render_prompt(broken, None)


def test_no_history_and_tiny_budget():
    assert prepare([]) == []
    assert prepare(exchange(), 0) == []
    assert prepare(exchange("hello", "hi"), 1) == []


def test_budget_selects_whole_recent_exchanges_without_skipping_oversize():
    recent = exchange("new question", "new answer", "recent")
    cost = sum(len(tokenizer().encode(m["content"])) for m in recent)
    history = exchange("old question", "old answer") + recent
    assert [m["content"] for m in prepare(history, cost)] == ["new question", "new answer"]
    assert prepare(history, cost - 1) == []
    assert prepare(exchange() + exchange("x " * 500, "big", "big"), 10) == []


def test_incomplete_drafts_and_historical_passages_are_excluded():
    messages = exchange() + [
        {"role": "user", "content": "abandoned", "turn_id": "abandoned"},
        {"role": "assistant", "content": "draft", "turn_id": "abandoned"},
        {"role": "tool", "content": "secret historical passage"},
        {"role": "assistant", "content": "orphan", "citations": [], "turn_id": "other"},
    ]
    assert [m["content"] for m in prepare(messages)] == ["hello", "hi"]


def test_current_tool_pairs_and_only_provider_fields_survive():
    calls = [
        {"id": "call", "type": "function", "function": {"name": "search_manual", "arguments": "{}"}}
    ]
    current = [
        {"role": "user", "content": "question", "turn_id": "now", "id": "id"},
        {"role": "assistant", "tool_calls": calls, "content": None, "turn_id": "now"},
        {
            "role": "tool",
            "tool_call_id": "call",
            "content": "current passage",
            "turn_id": "now",
            "name": "search_manual",
        },
    ]
    assert prepare(exchange() + current, 0) == [
        {"role": "user", "content": "question"},
        {"role": "assistant", "tool_calls": calls, "content": None},
        {"role": "tool", "tool_call_id": "call", "content": "current passage"},
    ]


def test_legacy_missing_turn_ids_and_checkpoint_fields():
    messages = exchange()
    for message in messages:
        del message["turn_id"]
        message["legacy_field"] = "private"
    assert prepare(messages) == [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi"},
    ]
