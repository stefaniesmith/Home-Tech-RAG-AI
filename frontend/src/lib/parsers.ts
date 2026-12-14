import { ApiError } from "./errors";
import type {
  Session,
  Manual,
  Device,
  UploadPolicy,
  UploadTicket,
  ConversationSummary,
  Conversation,
  Citation,
  ChatMessage,
} from "./types";

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
export function hasStrings(
  value: Record<string, unknown>,
  keys: string[],
): boolean {
  return keys.every((key) => typeof value[key] === "string");
}
const nullableString = (value: unknown) =>
  value === null || typeof value === "string";
const positiveInteger = (value: unknown) =>
  typeof value === "number" && Number.isSafeInteger(value) && value > 0;

function parser<T>(label: string, valid: (value: unknown) => value is T) {
  return (value: unknown): T => {
    if (!valid(value))
      throw new ApiError(
        `The ${label} response was invalid. Please try again.`,
      );
    return value;
  };
}
export const parseSession = parser<Session>(
  "session",
  (v): v is Session =>
    isRecord(v) &&
    isRecord(v.user) &&
    hasStrings(v.user, ["id", "name", "email", "first_name", "last_name"]) &&
    isRecord(v.household) &&
    hasStrings(v.household, ["id", "name"]) &&
    positiveInteger(v.household.member_count) &&
    typeof v.csrf_token === "string",
);

function isManual(v: unknown): v is Manual {
  return (
    isRecord(v) &&
    hasStrings(v, ["id", "filename", "created_at"]) &&
    positiveInteger(v.file_size) &&
    (v.page_count === null || positiveInteger(v.page_count)) &&
    nullableString(v.processing_error) &&
    typeof v.processing_status === "string" &&
    [
      "uploading",
      "awaiting_processing",
      "processing",
      "ready",
      "failed",
    ].includes(v.processing_status)
  );
}
export const parseManual = parser<Manual>("manual", isManual);
function isDevice(v: unknown): v is Device {
  return (
    isRecord(v) &&
    hasStrings(v, ["id", "name", "category", "manufacturer"]) &&
    (v.icon === undefined || nullableString(v.icon)) &&
    nullableString(v.model_number) &&
    nullableString(v.notes) &&
    (v.ownership === "personal" || v.ownership === "household") &&
    [v.manual, v.replacement, v.upload].every((m) => m === null || isManual(m))
  );
}
// Unknown string icons deliberately reach the established category fallback renderer.
export const parseDevice = parser<Device>("device", isDevice);
export const parseDevices = parser<Device[]>(
  "device list",
  (v): v is Device[] => Array.isArray(v) && v.every(isDevice),
);
export const parseUploadPolicy = parser<UploadPolicy>(
  "upload limits",
  (v): v is UploadPolicy =>
    isRecord(v) && positiveInteger(v.max_bytes) && positiveInteger(v.max_pages),
);
export const parseUploadTicket = parser<UploadTicket>(
  "upload ticket",
  (v): v is UploadTicket =>
    isRecord(v) &&
    hasStrings(v, ["document_id", "upload_url"]) &&
    isRecord(v.headers) &&
    Object.values(v.headers).every((h) => typeof h === "string"),
);
export const parseDownloadTicket = parser<{ url: string }>(
  "download ticket",
  (v): v is { url: string } => isRecord(v) && typeof v.url === "string",
);
export function isCitation(v: unknown): v is Citation {
  return (
    isRecord(v) &&
    hasStrings(v, [
      "label",
      "chunk_id",
      "document_id",
      "device_id",
      "device_name",
      "filename",
    ]) &&
    positiveInteger(v.page_number) &&
    typeof v.available === "boolean" &&
    (v.section === undefined || nullableString(v.section))
  );
}
function isMessage(v: unknown): v is ChatMessage {
  return (
    isRecord(v) &&
    hasStrings(v, ["id", "turn_id", "content"]) &&
    (v.role === "user" || v.role === "assistant") &&
    Array.isArray(v.citations) &&
    v.citations.every(isCitation)
  );
}
function isSummary(v: unknown): v is ConversationSummary {
  return (
    isRecord(v) &&
    hasStrings(v, ["id", "title", "created_at", "updated_at"]) &&
    nullableString(v.device_id)
  );
}
export function isConversation(v: unknown): v is Conversation {
  return (
    isSummary(v) &&
    isRecord(v) &&
    Array.isArray(v.messages) &&
    v.messages.every(isMessage)
  );
}
export const parseConversation = parser<Conversation>(
  "conversation",
  isConversation,
);
export const parseConversationSummary = parser<ConversationSummary>(
  "conversation summary",
  isSummary,
);
export const parseConversations = parser<ConversationSummary[]>(
  "conversation list",
  (v): v is ConversationSummary[] => Array.isArray(v) && v.every(isSummary),
);
