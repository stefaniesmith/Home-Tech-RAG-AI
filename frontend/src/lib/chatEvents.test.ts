import { expect, it } from "vitest";
import { parseChatEvent } from "./chatEvents";
import { readChatStream } from "./stream";

const citation = {
  label: "S1",
  chunk_id: "chunk",
  document_id: "manual",
  device_id: "tv",
  device_name: "TV",
  filename: "manual.pdf",
  page_number: 22,
  available: true,
};
const conversation = {
  id: "chat",
  title: "Settings",
  device_id: null,
  created_at: "2026-12-05T00:00:00Z",
  updated_at: "2026-12-05T00:00:00Z",
  messages: [
    {
      id: "answer",
      turn_id: "turn",
      role: "assistant",
      content: "See [S1].",
      citations: [citation],
    },
  ],
};
it("accepts all event variants and additional forward-compatible fields", () => {
  for (const event of [
    { type: "status", text: "Searching…" },
    { type: "delta", text: "Hello" },
    { type: "error", message: "Try again", status: 429 },
    { type: "error", message: "Try again" },
    { type: "complete", conversation },
  ])
    expect(parseChatEvent(JSON.stringify({ ...event, extra: true }))).toEqual({
      ...event,
      extra: true,
    });
});
it.each([
  null,
  [],
  { type: "unknown" },
  { type: "delta", text: 3 },
  { type: "status" },
  { type: "error", message: "Oops", status: "401" },
  { type: "error", message: "Oops", status: 999 },
  { type: "complete", conversation: { id: "chat" } },
  {
    type: "complete",
    conversation: {
      ...conversation,
      messages: [{ ...conversation.messages[0], role: "tool" }],
    },
  },
  {
    type: "complete",
    conversation: {
      ...conversation,
      messages: [
        {
          ...conversation.messages[0],
          citations: [{ ...citation, available: "true" }],
        },
      ],
    },
  },
  {
    type: "complete",
    conversation: {
      ...conversation,
      messages: [
        {
          ...conversation.messages[0],
          citations: [{ ...citation, page_number: 0 }],
        },
      ],
    },
  },
])("rejects malformed event data before UI consumers see it: %j", (event) => {
  expect(() => parseChatEvent(JSON.stringify(event))).toThrow("invalid event");
});
it("rejects malformed JSON", () => {
  expect(() => parseChatEvent("{broken")).toThrow("invalid event");
});
it("cancels and releases a malformed stream without publishing its event", async () => {
  let canceled = false;
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(
        new TextEncoder().encode(
          'data: {"type":"complete","conversation":null}\n\n',
        ),
      );
    },
    cancel() {
      canceled = true;
    },
  });
  const events: unknown[] = [];
  await expect(
    readChatStream(body, (event) => events.push(event)),
  ).rejects.toThrow("invalid event");
  expect(events).toEqual([]);
  expect(canceled).toBe(true);
  expect(body.locked).toBe(false);
});
