import { isRecord, isConversation } from "./parsers";
import { ApiError } from "./errors";
import type { ChatEvent } from "./types";

function isChatEvent(value: unknown): value is ChatEvent {
  if (!isRecord(value)) return false;
  switch (value.type) {
    case "status":
    case "delta":
      return typeof value.text === "string";
    case "complete":
      return isConversation(value.conversation);
    case "error":
      return (
        typeof value.message === "string" &&
        (value.status === undefined ||
          (typeof value.status === "number" &&
            Number.isInteger(value.status) &&
            value.status >= 100 &&
            value.status <= 599))
      );
    default:
      return false;
  }
}

/** Validate the full wire envelope before provisional or durable content reaches the UI. */
export function parseChatEvent(data: string): ChatEvent {
  let value: unknown;
  try {
    value = JSON.parse(data);
  } catch {
    throw new ApiError(
      "The response contained an invalid event. Please try again.",
    );
  }
  if (!isChatEvent(value))
    throw new ApiError(
      "The response contained an invalid event. Please try again.",
    );
  return value;
}
