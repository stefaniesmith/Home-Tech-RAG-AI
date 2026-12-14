import { afterEach, expect, it, vi } from "vitest";
import { sendMessage } from "./api";

afterEach(() => vi.unstubAllGlobals());
const conversation = {
  id: "c",
  title: "Test",
  device_id: null,
  created_at: "2026-12-05T00:00:00Z",
  updated_at: "2026-12-05T00:00:00Z",
  messages: [],
};

function streamResponse(text: string) {
  const bytes = new TextEncoder().encode(text);
  return {
    ok: true,
    status: 200,
    body: new ReadableStream<Uint8Array>({
      start(controller) {
        // Split into single bytes, including inside multibyte Unicode characters.
        for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
        controller.close();
      },
    }),
  };
}
it("parses split SSE frames and Unicode without losing text", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValue(
      streamResponse(
        `data: {"type":"delta","text":"café 🏠"}\n\ndata: ${JSON.stringify({ type: "complete", conversation })}\n\n`,
      ),
    );
  vi.stubGlobal("fetch", fetch);
  const events: unknown[] = [];
  await sendMessage(
    "c",
    "Hello",
    "request",
    "csrf",
    (event) => events.push(event),
    new AbortController().signal,
  );
  expect(events).toEqual([
    { type: "delta", text: "café 🏠" },
    { type: "complete", conversation },
  ]);
  expect(fetch.mock.calls[0][1].headers["X-CSRF-Token"]).toBe("csrf");
});
it("rejects a stream that ends before its completion event", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        streamResponse('data: {"type":"delta","text":"partial"}\n\n'),
      ),
  );
  await expect(
    sendMessage(
      "c",
      "Hello",
      "request",
      "csrf",
      () => {},
      new AbortController().signal,
    ),
  ).rejects.toThrow("before completion");
});
