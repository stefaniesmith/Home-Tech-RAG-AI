"""Offline policy contracts, including known gaps in model-selected reply kinds."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from hometech.agent.citations import normalize_citations
from hometech.agent.finalization import finalize, supported_answer
from hometech.agent.replies import ReplyKind

SOURCE = {
    "chunk_id": "chunk-1",
    "document_id": "document-1",
    "device_id": "device-1",
    "device_name": "Test device",
    "filename": "synthetic.pdf",
    "page_number": 1,
}


def state_with(*messages, sources=None):
    return {
        "messages": list(messages),
        "turn_id": "current",
        "sources": sources or {},
        "rounds": 0,
        "answer": None,
    }


def reply(text, kind="manual_answer"):
    return {"role": "assistant", "content": text, "reply_kind": kind}


def search(turn="current"):
    return {
        "role": "assistant",
        "turn_id": turn,
        "tool_calls": [
            {
                "id": "call",
                "type": "function",
                "function": {"name": "search_manual", "arguments": "{}"},
            }
        ],
    }


def lookup(result, turn="current", role="tool", name="get_user_devices"):
    return {"role": role, "turn_id": turn, "name": name, "content": json.dumps(result)}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("See [source: s1, S2].", "See [S1] [S2]."),
        ("[Sources: S2 and s1]", "[S2] [S1]"),
        ("[S1; S99]", "[S1] [S99]"),
        (
            "[page 15] [Settings] [source: S1, unknown]",
            "[page 15] [Settings] [source: S1, unknown]",
        ),
    ],
)
def test_normalization_preserves_unknown_labels_and_arbitrary_prose(text, expected):
    assert normalize_citations(text) == expected


def test_grouped_known_citations_preserve_first_appearance_without_mutating_state():
    response = reply("Read [sources: S2, S1] then [S2].")
    state = state_with(
        search(), response, sources={"S1": SOURCE, "S2": {**SOURCE, "chunk_id": "chunk-2"}}
    )
    before = deepcopy(state)
    assert supported_answer(state, response) == ("Read [S2] [S1] then [S2].", ["S2", "S1"])
    assert state == before


@pytest.mark.parametrize("kind", list(ReplyKind))
def test_unknown_citation_is_rejected_for_every_reply_kind(kind):
    text, refs = supported_answer(
        state_with(sources={"S1": SOURCE}), reply("Read [S1, S99].", kind)
    )
    assert "couldn't verify the sources" in text
    assert refs == []


@pytest.mark.parametrize("kind", ["manual_answer", "unknown", None])
def test_manual_missing_or_unknown_kind_requires_citations(kind):
    response = reply("Press the button.", kind)
    if kind is None:
        del response["reply_kind"]
    text, refs = supported_answer(state_with(search(), sources={"S1": SOURCE}), response)
    assert "couldn't produce a supported answer" in text
    assert refs == []


@pytest.mark.parametrize("current_search", [False, True])
def test_historical_sources_and_search_do_not_supply_current_evidence(current_search):
    old = {
        **reply("Earlier instructions [S1]."),
        "turn_id": "old",
        "citations": [{"label": "S1", **SOURCE}],
    }
    state = state_with(search("old"), old, *([search()] if current_search else []))
    text, refs = supported_answer(state, reply("Press the button."))
    assert (
        "couldn't find supporting information" if current_search else "couldn't verify that answer"
    ) in text
    assert refs == []
    text, refs = supported_answer(state, reply("Earlier instructions [S1]."))
    assert (
        "couldn't find supporting information" if current_search else "couldn't verify the sources"
    ) in text
    assert refs == []


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        ("social", "Hello!"),
        ("clarification", "Which device do you mean?"),
        ("unavailable_information", "Purchase prices aren't stored here."),
    ],
)
@pytest.mark.parametrize("sources", [{}, {"S1": SOURCE}])
def test_conversational_reply_does_not_require_citations_even_after_search(kind, text, sources):
    assert supported_answer(state_with(search(), sources=sources), reply(text, kind)) == (text, [])


@pytest.mark.parametrize("result", [[], [{"id": "device-1", "name": "Test device"}]])
def test_current_successful_device_lookup_allows_device_information(result):
    response = reply("Here is your device list.", "device_information")
    assert supported_answer(state_with(lookup(result)), response) == (response["content"], [])


@pytest.mark.parametrize(
    "messages",
    [
        [],
        [lookup({"error": "Unavailable"})],
        [lookup(None)],
        [lookup([], turn="old")],
        [lookup([], role="assistant")],
        [lookup([], name="search_manual")],
    ],
)
def test_absent_failed_or_historical_device_lookup_cannot_authorize_device_reply(messages):
    text, refs = supported_answer(
        state_with(*messages), reply("Your device is a washer.", "device_information")
    )
    assert "couldn't verify that answer" in text
    assert refs == []


@pytest.fixture(params=["social", "clarification", "unavailable_information"])
def mislabeled_instruction(request):
    return reply("Press and hold the reset button for ten seconds.", request.param)


def test_known_gap_mislabeled_instructions_pass_without_evidence(mislabeled_instruction):
    # Characterization, not the desired safety contract: actual instructions should
    # require fresh evidence regardless of kind. Classification/enforcement needs
    # a separate policy decision; this batch deliberately preserves behavior.
    assert supported_answer(state_with(), mislabeled_instruction) == (
        mislabeled_instruction["content"],
        [],
    )


@pytest.mark.parametrize("available", [True, False])
def test_finalization_rechecks_availability_and_preserves_checkpoint_input(monkeypatch, available):
    import hometech.agent.finalization as policy

    response = reply("Read [S1].")
    state = state_with(search(), response, sources={"S1": SOURCE})
    before = deepcopy(state)
    auth = object()
    checked = []

    class FakeSession:
        def __init__(self, engine):
            assert engine == "offline-engine"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    def available_sources(db, actual_auth, ids):
        assert isinstance(db, FakeSession)
        assert actual_auth is auth
        checked.extend(ids)
        return {"chunk-1": SOURCE} if available else {}

    monkeypatch.setattr(policy, "Session", FakeSession)
    monkeypatch.setattr(policy, "available_sources", available_sources)
    runtime = SimpleNamespace(context=SimpleNamespace(engine="offline-engine", auth=auth))
    result = finalize(state, runtime)
    assert checked == ["chunk-1"]
    assert result["messages"][-1] == result["answer"]
    if available:
        assert result["answer"]["content"] == "Read [S1]."
        assert result["answer"]["citations"] == [{"label": "S1", **SOURCE}]
    else:
        assert "manual changed or became unavailable" in result["answer"]["content"]
        assert result["answer"]["citations"] == []
    assert state == before
