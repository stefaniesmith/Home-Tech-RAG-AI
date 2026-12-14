"""Checkpoint-backed conversation tests with fake chat/embedding providers only."""

import json
from uuid import UUID, uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from qdrant_client import QdrantClient
from sqlalchemy.orm import Session
from test_auth_integration import invitation, register
from test_devices_integration import Storage, create, headers, upload
from test_ingestion import FakeEmbeddings

from hometech.agent.persistence import checkpointer, setup
from hometech.agent.stream import lock_turn, unlock_turn
from hometech.db.models import Conversation
from hometech.ingestion.worker import process_one
from hometech.retrieval.index import VectorIndex
from hometech.services.errors import ApplicationError


class FakeModel:
    def __init__(self):
        self.responses = []
        self.calls = []
        self.fail = False
        self.after_response = None

    def respond(self, messages, tools, emit):
        self.calls.append(messages)
        if self.fail:
            raise RuntimeError("Fake provider failure")
        response = (
            self.responses.pop(0)
            if self.responses
            else {
                "role": "assistant",
                "reply_kind": "clarification",
                "content": "Which device would you like help with?",
            }
        )
        if response.get("content"):
            emit({"type": "delta", "text": response["content"]})
        if self.after_response:
            self.after_response()
        return response


def tool(name, **arguments):
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": str(uuid4()),
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }
        ],
    }


@pytest.fixture
def chat(client):
    register(client)
    model, embeddings = FakeModel(), FakeEmbeddings()
    index = VectorIndex(client.app.state.settings, QdrantClient(":memory:"))
    client.app.state.chat_checkpointer = InMemorySaver()
    client.app.state.chat_resources = model, embeddings, index
    client.app.state.s3.close()
    client.app.state.s3 = Storage()
    try:
        yield model, embeddings, index
    finally:
        index.close()


def new_conversation(client, device_id=None):
    response = client.post(
        "/api/conversations", json={"device_id": device_id}, headers=headers(client)
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def send(client, conversation_id, message="How do I clean it?", request_id=None):
    return client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=headers(client),
        json={"message": message, "request_id": str(request_id or uuid4())},
    )


def events(response):
    assert response.status_code == 200, response.text
    return [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]


def test_conversation_metadata_history_and_followup(client, chat):
    model, _, _ = chat
    conversation_id = new_conversation(client)
    response = send(client, conversation_id, "Hello")
    result = events(response)
    assert result[-1]["type"] == "complete"
    assert not any(event["type"] == "delta" for event in result)
    history = client.get(f"/api/conversations/{conversation_id}").json()
    assert history["title"] == "Hello"
    assert [m["role"] for m in history["messages"]] == ["user", "assistant"]
    send(client, conversation_id, "My microwave")
    assert "Hello" in [m["content"] for m in model.calls[-1]]
    assert len(client.get(f"/api/conversations/{conversation_id}").json()["messages"]) == 4


def test_household_conversations_remain_private(client, chat):
    token = invitation(client)
    id = new_conversation(client)
    send(client, id)
    register(client, "member@example.com", invitation_token=token)
    assert client.get("/api/conversations").json() == []
    assert client.get(f"/api/conversations/{id}").status_code == 404
    assert send(client, id).status_code == 404


def test_inaccessible_device_cannot_start_conversation(client, chat):
    private = create(client, ownership="personal")
    register(client, "outsider@example.com")
    assert (
        client.post(
            "/api/conversations", json={"device_id": private["id"]}, headers=headers(client)
        ).status_code
        == 404
    )


def test_completed_request_id_replays_without_model_call(client, chat):
    model, _, _ = chat
    id, request_id = new_conversation(client), uuid4()
    events(send(client, id, request_id=request_id))
    count = len(model.calls)
    replay = events(send(client, id, request_id=request_id))
    assert replay[-1]["type"] == "complete"
    assert len(model.calls) == count
    assert len(replay[-1]["conversation"]["messages"]) == 2
    assert (
        events(send(client, id, message="Changed text", request_id=request_id))[-1]["type"]
        == "error"
    )


def test_failed_turn_can_be_explicitly_retried_without_duplicate_user(client, chat):
    model, _, _ = chat
    id, request_id = new_conversation(client), uuid4()
    model.fail = True
    assert events(send(client, id, request_id=request_id))[-1]["type"] == "error"
    model.fail = False
    assert events(send(client, id, request_id=request_id))[-1]["type"] == "complete"
    assert len(client.get(f"/api/conversations/{id}").json()["messages"]) == 2


def test_search_citations_and_deleted_source_history(client, app_db, chat):
    model, embedder, index = chat
    device = create(client)
    upload(client, client.app.state.s3, device)
    process_one(app_db[1], client.app.state.settings, client.app.state.s3, embedder, index)
    id = new_conversation(client, device["id"])
    model.responses = [
        tool("search_manual", query="clean filter"),
        {"role": "assistant", "content": "Follow the documented procedure [S1]."},
    ]
    completed = events(send(client, id))[-1]
    assert completed["type"] == "complete", completed
    citations = completed["conversation"]["messages"][-1]["citations"]
    assert citations[0]["available"] is True and citations[0]["page_number"] == 1
    assert (
        client.delete(f"/api/devices/{device['id']}/manual", headers=headers(client)).status_code
        == 204
    )
    history = client.get(f"/api/conversations/{id}").json()
    assert history["messages"][-1]["citations"][0]["available"] is False
    model.responses = [
        tool("search_manual", query="next step"),
        {"role": "assistant", "content": "Invented advice"},
    ]
    completed = events(send(client, id, message="What next?"))[-1]
    assert "supporting information" in completed["conversation"]["messages"][-1]["content"]
    # Historical tool passages must not become evidence in the new provider context.
    assert sum(m["role"] == "tool" for m in model.calls[-1]) == 1


def test_unknown_citation_is_not_published(client, chat):
    model, _, _ = chat
    model.responses = [{"role": "assistant", "content": "Do something [S99]."}]
    result = events(send(client, new_conversation(client)))
    assert "verify the sources" in result[-1]["conversation"]["messages"][-1]["content"]
    assert result[-1]["conversation"]["messages"][-1]["citations"] == []


def test_graph_tool_limit_terminates_loop(client, chat):
    model, _, _ = chat
    model.responses = [tool("get_user_devices") for _ in range(10)]
    result = events(send(client, new_conversation(client)))
    assert result[-1]["type"] == "complete"
    assert len(model.calls) == client.app.state.settings.chat_max_tool_rounds


def test_advisory_lock_rejects_overlapping_turns(client, app_db, chat):
    id = new_conversation(client)
    lock = lock_turn(app_db[1], id)
    try:
        with pytest.raises(ApplicationError):
            lock_turn(app_db[1], id)
        assert send(client, id).status_code == 409
    finally:
        unlock_turn(*lock)
    assert events(send(client, id))[-1]["type"] == "complete"


def test_database_checkpoints_survive_new_saver(client, app_db, chat):
    app, engine = app_db
    settings = app.state.settings.model_copy(
        update={"admin_database_url": app.state.settings.database_url}
    )
    setup(settings)
    # Two initializer runs must be harmless.
    setup(settings)
    id = new_conversation(client)
    with checkpointer(settings.database_url) as saver:
        app.state.chat_checkpointer = saver
        assert events(send(client, id, "Remember this conversation"))[-1]["type"] == "complete"
    with checkpointer(settings.database_url) as saver:
        app.state.chat_checkpointer = saver
        history = client.get(f"/api/conversations/{id}").json()
        assert history["messages"][0]["content"] == "Remember this conversation"
        assert events(send(client, id, "Continue"))[-1]["type"] == "complete"
    with Session(engine) as db:
        assert db.get(Conversation, UUID(id)).title == "Remember this conversation"


def test_chat_requires_csrf_and_configuration(client):
    register(client)
    id = new_conversation(client)
    assert (
        client.post(
            f"/api/conversations/{id}/messages", json={"message": "Hi", "request_id": str(uuid4())}
        ).status_code
        == 403
    )
    assert send(client, id).status_code == 503


def test_source_removed_during_answer_is_not_cited(client, app_db, chat):
    model, embedder, index = chat
    device = create(client)
    upload(client, client.app.state.s3, device)
    process_one(app_db[1], client.app.state.settings, client.app.state.s3, embedder, index)
    id = new_conversation(client, device["id"])
    model.responses = [
        tool("search_manual", query="clean"),
        {"role": "assistant", "content": "Follow these steps [S1]."},
    ]

    def remove_after_answer():
        if len(model.calls) == 2:
            client.delete(f"/api/devices/{device['id']}/manual", headers=headers(client))

    model.after_response = remove_after_answer
    result = events(send(client, id))[-1]["conversation"]["messages"][-1]
    assert "became unavailable" in result["content"]
    assert result["citations"] == []


def test_device_tool_cannot_override_conversation_scope(client, chat):
    model, _, _ = chat
    first, second = create(client), create(client)
    id = new_conversation(client, first["id"])
    model.responses = [
        tool("search_manual", query="clean", device_id=second["id"]),
        {"role": "assistant", "content": "No evidence"},
    ]
    result = events(send(client, id))[-1]
    assert "supporting information" in result["conversation"]["messages"][-1]["content"]
    assert "different device" in model.calls[-1][-1]["content"]


def test_household_members_does_not_expose_another_household(client, chat):
    token = invitation(client)
    response = register(client, "member@example.com", invitation_token=token, first_name="Bob")
    assert response.status_code == 201, response.text
    members = client.get("/api/household/members").json()
    assert {m["name"] for m in members} == {"Alice Smith", "Bob Smith"}
    assert sum(m["is_you"] for m in members) == 1
    response = register(client, "other@example.com", first_name="Other")
    assert response.status_code == 201, response.text
    assert [m["name"] for m in client.get("/api/household/members").json()] == ["Other Smith"]


def test_provider_adapter_preserves_parsed_tool_arguments(monkeypatch):
    from types import SimpleNamespace as NS

    from openai.lib._parsing._completions import validate_input_tools

    from hometech.agent.model import ChatModel
    from hometech.agent.replies import Reply
    from hometech.agent.tools import TOOLS
    from hometech.core.config import Settings

    calls = []

    def stream(**kwargs):
        calls.append(kwargs)

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def __iter__(self):
                return iter([])

            def get_final_completion(self):
                call = NS(
                    id="call-1",
                    function=NS(
                        name="search_manual", arguments='{"query":"filter","device_id":null}'
                    ),
                )
                return NS(choices=[NS(message=NS(tool_calls=[call], refusal=None, parsed=None))])

        return Stream()

    monkeypatch.setattr(
        "hometech.agent.model.OpenAI",
        lambda **kwargs: NS(chat=NS(completions=NS(stream=stream)), close=lambda: None),
    )
    model = ChatModel(Settings(_env_file=None, openai_api_key="offline-placeholder"))
    result = model.respond([{"role": "user", "content": "test"}], TOOLS, lambda _: None)
    assert calls[0]["model"] == "gpt-4.1-mini"
    assert calls[0]["response_format"] is Reply
    validate_input_tools(TOOLS)
    assert json.loads(result["tool_calls"][0]["function"]["arguments"]) == {
        "query": "filter",
        "device_id": None,
    }
    model.close()


def test_manual_instructions_without_fresh_retrieval_are_not_saved(client, chat):
    model, _, _ = chat
    model.responses = [
        {"role": "assistant", "content": "Remove the cover and bypass the interlock."}
    ]
    result = events(send(client, new_conversation(client)))
    saved = result[-1]["conversation"]["messages"][-1]
    assert "interlock" not in saved["content"]
    assert not any(event["type"] == "delta" for event in result)
    assert "verify" in saved["content"]
    assert saved["citations"] == []


@pytest.mark.parametrize(
    "marker", ["[source: S1, S2]", "[S1, S2]", "[Sources: s1 and S2]", "[S1] [S2]"]
)
def test_grouped_citations_preserve_streamed_answer(client, app_db, chat, marker):
    from pdf_fixtures import pdf_bytes

    model, embedder, index = chat
    device = create(client)
    upload(client, client.app.state.s3, device, data=pdf_bytes(pages=2))
    process_one(app_db[1], client.app.state.settings, client.app.state.s3, embedder, index)
    model.responses = [
        tool("search_manual", query="child safety settings"),
        {"role": "assistant", "content": f"Enable the documented child safety setting {marker}."},
    ]
    result = events(
        send(
            client, new_conversation(client, device["id"]), "How do I enable child safety settings?"
        )
    )
    saved = result[-1]["conversation"]["messages"][-1]
    assert saved["content"] == "Enable the documented child safety setting [S1] [S2]."
    assert [source["label"] for source in saved["citations"]] == ["S1", "S2"]
    assert all(source["available"] for source in saved["citations"])
    assert any(event["type"] == "delta" for event in result)


def test_grouped_unknown_citation_is_rejected(client, app_db, chat):
    model, embedder, index = chat
    device = create(client)
    upload(client, client.app.state.s3, device)
    process_one(app_db[1], client.app.state.settings, client.app.state.s3, embedder, index)
    model.responses = [
        tool("search_manual", query="child safety settings"),
        {"role": "assistant", "content": "Follow these steps [source: S1, S99]."},
    ]
    saved = events(send(client, new_conversation(client, device["id"])))[-1]["conversation"][
        "messages"
    ][-1]
    assert "verify the sources" in saved["content"]
    assert saved["citations"] == []


def test_citation_normalization_does_not_convert_arbitrary_brackets():
    from hometech.agent.citations import normalize_citations

    assert (
        normalize_citations("[page 15] [Settings] [source: S1, unknown]")
        == "[page 15] [Settings] [source: S1, unknown]"
    )


@pytest.mark.parametrize("scoped", [False, True])
def test_purchase_price_limitation_is_preserved_without_citations(client, chat, scoped):
    model, embedder, _ = chat
    tv = create(client, name="TV", category="Home electronics")
    create(client, name="Microwave")
    answer = "I don't know what you paid for your TV. Purchase prices aren't stored here; check your receipt or seller."
    model.responses = [
        tool("get_user_devices"),
        {"role": "assistant", "reply_kind": "unavailable_information", "content": answer},
    ]
    result = events(
        send(
            client,
            new_conversation(client, tv["id"] if scoped else None),
            "How much did my TV cost?",
        )
    )
    saved = result[-1]["conversation"]["messages"][-1]
    assert saved["content"] == answer
    assert saved["citations"] == []
    assert embedder.calls == []


def test_clarification_preserves_the_actual_device_options(client, chat):
    model, _, _ = chat
    create(client, name="TV", category="Home electronics")
    create(client, name="Microwave")
    answer = "Do you mean child safety settings on your TV or your microwave?"
    model.responses = [
        tool("get_user_devices"),
        {"role": "assistant", "reply_kind": "clarification", "content": answer},
    ]
    saved = events(
        send(client, new_conversation(client), "How do I enable child safety settings?")
    )[-1]["conversation"]["messages"][-1]
    assert saved["content"] == answer and saved["citations"] == []


def test_irrelevant_retrieval_does_not_override_an_information_limitation(client, app_db, chat):
    model, embedder, index = chat
    tv = create(client, name="TV")
    upload(client, client.app.state.s3, tv)
    process_one(app_db[1], client.app.state.settings, client.app.state.s3, embedder, index)
    answer = "The retrieved manual doesn't state what you paid for the TV. Check your receipt."
    model.responses = [
        tool("search_manual", query="purchase price"),
        {"role": "assistant", "reply_kind": "unavailable_information", "content": answer},
    ]
    saved = events(send(client, new_conversation(client, tv["id"]), "How much did my TV cost?"))[
        -1
    ]["conversation"]["messages"][-1]
    assert saved["content"] == answer and saved["citations"] == []


def test_manual_answer_still_requires_citations_after_retrieval(client, app_db, chat):
    model, embedder, index = chat
    device = create(client)
    upload(client, client.app.state.s3, device)
    process_one(app_db[1], client.app.state.settings, client.app.state.s3, embedder, index)
    model.responses = [
        tool("search_manual", query="filter"),
        {"role": "assistant", "reply_kind": "manual_answer", "content": "Remove the filter."},
    ]
    saved = events(send(client, new_conversation(client, device["id"])))[-1]["conversation"][
        "messages"
    ][-1]
    assert "supported answer" in saved["content"] and saved["citations"] == []


def test_provider_stream_emits_only_parsed_reply_text(monkeypatch):
    from types import SimpleNamespace as NS

    from hometech.agent.model import ChatModel
    from hometech.agent.replies import Reply
    from hometech.core.config import Settings

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def __iter__(self):
            yield NS(type="content.delta", parsed={"kind": "unavailable_information"})
            yield NS(
                type="content.delta", parsed={"kind": "unavailable_information", "text": "I don't"}
            )
            yield NS(
                type="content.delta",
                parsed={"kind": "unavailable_information", "text": "I don't know the price."},
            )

        def get_final_completion(self):
            return NS(
                choices=[
                    NS(
                        message=NS(
                            tool_calls=None,
                            refusal=None,
                            parsed=Reply(
                                kind="unavailable_information", text="I don't know the price."
                            ),
                        )
                    )
                ]
            )

    monkeypatch.setattr(
        "hometech.agent.model.OpenAI",
        lambda **kwargs: NS(
            chat=NS(completions=NS(stream=lambda **kwargs: Stream())), close=lambda: None
        ),
    )
    model = ChatModel(Settings(_env_file=None, openai_api_key="offline-placeholder"))
    emitted = []
    response = model.respond([], [], emitted.append)
    assert "".join(event["text"] for event in emitted) == "I don't know the price."
    assert response["reply_kind"] == "unavailable_information"


@pytest.mark.parametrize("lookup", [False, True])
def test_device_information_requires_a_successful_authorized_lookup(client, chat, lookup):
    model, _, _ = chat
    create(client, name="TV", model_number="TEST-TV")
    answer = "Your TV model is TEST-TV."
    model.responses = ([tool("get_user_devices")] if lookup else []) + [
        {"role": "assistant", "reply_kind": "device_information", "content": answer}
    ]
    saved = events(send(client, new_conversation(client), "What TV model do I have?"))[-1][
        "conversation"
    ]["messages"][-1]
    if lookup:
        assert saved["content"] == answer
    else:
        assert "verify" in saved["content"]
    assert saved["citations"] == []


def test_legacy_plain_dictionary_checkpoint_is_readable_without_migration(client, chat):
    from hometech.agent.graph import build_graph

    id = new_conversation(client)
    graph = build_graph(client.app.state.chat_checkpointer)
    source = {
        "label": "S1",
        "chunk_id": str(uuid4()),
        "document_id": str(uuid4()),
        "device_id": str(uuid4()),
        "device_name": "TV",
        "filename": "old.pdf",
        "page_number": 22,
    }
    answer = {
        "id": "old-answer",
        "turn_id": "old-turn",
        "role": "assistant",
        "content": "Wear gloves.[S1]",
        "citations": [source],
    }
    graph.update_state(
        {"configurable": {"thread_id": id}},
        {
            "messages": [
                {
                    "id": "old-question",
                    "turn_id": "old-turn",
                    "role": "user",
                    "content": "Replace the bulb",
                },
                answer,
            ],
            "turn_id": "old-turn",
            "sources": {},
            "rounds": 0,
            "answer": answer,
        },
        as_node="finalize",
    )
    response = client.get(f"/api/conversations/{id}")
    assert response.status_code == 200
    saved = response.json()["messages"][-1]
    assert saved["content"] == answer["content"]
    assert saved["citations"] == [{**source, "available": False}]
    assert not chat[0].calls


def test_cancelled_stream_releases_its_conversation_lock(client, app_db, chat):
    from hometech.agent.stream import stream_turn
    from hometech.core.security import COOKIE_NAME
    from hometech.models.conversations import MessageRequest

    id = UUID(new_conversation(client))
    lock = lock_turn(app_db[1], id)
    response = stream_turn(
        client.app,
        id,
        MessageRequest(message="Read the manual", request_id=uuid4()),
        client.cookies.get(COOKIE_NAME),
        lock,
    )
    try:
        assert '"type": "status"' in next(response)
    finally:
        response.close()
    replacement_lock = lock_turn(app_db[1], id)
    unlock_turn(*replacement_lock)
    assert not chat[0].calls
