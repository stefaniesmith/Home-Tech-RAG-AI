import { ApiError } from "./errors";
import { parseChatEvent } from "./chatEvents";
import type { ChatEvent } from "./types";

/** Decode split UTF-8 SSE frames, require completion, and always release the reader. */
export async function readChatStream(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: ChatEvent) => void,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let pending = "";
  let completed = false;
  try {
    while (true) {
      const { value, done } = await reader.read();
      pending += decoder.decode(value, { stream: !done });
      let boundary;
      while ((boundary = pending.indexOf("\n\n")) !== -1) {
        const frame = pending.slice(0, boundary);
        pending = pending.slice(boundary + 2);
        const data = frame
          .split("\n")
          .filter((line) => line.startsWith("data: "))
          .map((line) => line.slice(6))
          .join("\n");
        if (data) {
          const event = parseChatEvent(data);
          if (event.type === "error")
            throw new ApiError(event.message, event.status);
          if (event.type === "complete") completed = true;
          onEvent(event);
        }
      }
      if (done) break;
    }
    if (!completed)
      throw new ApiError(
        "The connection ended before completion. Reopen the conversation to check saved progress.",
      );
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
