import {
  parseSession,
  parseDevice,
  parseDevices,
  parseManual,
  parseUploadPolicy,
  parseUploadTicket,
  parseDownloadTicket,
  parseConversation,
  parseConversationSummary,
  parseConversations,
} from "./parsers";
import { ApiError } from "./errors";
export { ApiError } from "./errors";
import { readChatStream } from "./stream";
import type {
  Invitation,
  InvitationPreview,
  Registration,
  Manual,
  DeviceFields,
  Device,
  UploadTicket,
  ConversationSummary,
  Citation,
  ChatEvent,
} from "./types";
export type {
  Session,
  Invitation,
  InvitationPreview,
  Registration,
  Manual,
  DeviceFields,
  Device,
  UploadPolicy,
  UploadTicket,
  ConversationSummary,
  Citation,
  ChatMessage,
  Conversation,
  ChatEvent,
} from "./types";
async function request<T>(
  path: string,
  options: {
    body?: unknown;
    csrf?: string;
    signal?: AbortSignal;
    method?: "GET" | "POST" | "PATCH" | "DELETE";
  } = {},
  parse?: (value: unknown) => T,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method: options.method ?? (options.body !== undefined ? "POST" : "GET"),
      credentials: "same-origin",
      headers: {
        ...(options.body !== undefined
          ? { "Content-Type": "application/json" }
          : {}),
        ...(options.csrf ? { "X-CSRF-Token": options.csrf } : {}),
      },
      body:
        options.body !== undefined ? JSON.stringify(options.body) : undefined,
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError")
      throw error;
    throw new ApiError("We couldn’t connect. Please try again.");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new ApiError(
      typeof data?.detail === "string"
        ? data.detail
        : "The request could not be completed.",
      response.status,
    );
  }
  if (response.status === 204 && !parse) return undefined as T;
  let value: unknown;
  try {
    value = await response.json();
  } catch {
    throw new ApiError("The server response was invalid. Please try again.");
  }
  return parse ? parse(value) : (value as T);
}

export const getSession = (signal?: AbortSignal) =>
  request("/api/auth/session", { signal }, parseSession);
export const login = (email: string, password: string) =>
  request("/api/auth/login", { body: { email, password } }, parseSession);
export const register = (body: Registration) =>
  request("/api/auth/register", { body }, parseSession);
export const logout = (csrf: string) =>
  request<void>("/api/auth/logout", { body: {}, csrf });
export const createInvitation = (csrf: string) =>
  request<Invitation>("/api/household/invitations", { body: {}, csrf });
export const previewInvitation = (token: string, signal?: AbortSignal) =>
  request<InvitationPreview>("/api/invitations/preview", {
    body: { token },
    signal,
  });
export const listDevices = () => request("/api/devices", {}, parseDevices);
export const getDevice = (id: string) =>
  request(`/api/devices/${id}`, {}, parseDevice);
export const uploadPolicy = () =>
  request("/api/manuals/upload-policy", {}, parseUploadPolicy);
export const createDevice = (
  values: DeviceFields & { ownership: string },
  csrf: string,
) => request("/api/devices", { body: values, csrf }, parseDevice);
export const editDevice = (id: string, values: DeviceFields, csrf: string) =>
  request<Device>(
    `/api/devices/${id}`,
    {
      body: values,
      csrf,
      method: "PATCH",
    },
    parseDevice,
  );
export const deleteDevice = (id: string, csrf: string) =>
  request<void>(`/api/devices/${id}`, { csrf, method: "DELETE" });
export const deleteManual = (id: string, csrf: string) =>
  request<void>(`/api/devices/${id}/manual`, { csrf, method: "DELETE" });
export const cancelUpload = (id: string, csrf: string) =>
  request<void>(`/api/documents/${id}`, { csrf, method: "DELETE" });
export const completeUpload = (id: string, csrf: string) =>
  request(`/api/documents/${id}/complete`, { body: {}, csrf }, parseManual);
export async function uploadManual(
  id: string,
  file: File,
  csrf: string,
  progress: (text: string) => void,
) {
  const ticket = await request<UploadTicket>(
    `/api/devices/${id}/manuals/upload-url`,
    { body: { filename: file.name, file_size: file.size }, csrf },
    parseUploadTicket,
  );
  progress("Uploading PDF…");
  try {
    const result = await fetch(ticket.upload_url, {
      method: "PUT",
      headers: ticket.headers,
      body: file,
      credentials: "omit",
      mode: "cors",
    });
    if (!result.ok) throw new Error("Storage upload failed");
  } catch {
    await cancelUpload(ticket.document_id, csrf).catch(() => {});
    throw new ApiError(
      "The PDF upload did not finish. Please choose the file and try again.",
    );
  }
  progress("Checking PDF…");
  return completeUpload(ticket.document_id, csrf);
}
export async function downloadManual(
  manual: Pick<Manual, "id" | "filename">,
): Promise<void> {
  const { url } = await request<{ url: string }>(
    `/api/documents/${manual.id}/download-url`,
    {},
    parseDownloadTicket,
  );
  const response = await fetch(url, { credentials: "omit", mode: "cors" });
  if (!response.ok)
    throw new ApiError("The manual could not be downloaded. Please try again.");
  const objectUrl = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = manual.filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

export const retryProcessing = (id: string, csrf: string) =>
  request(`/api/documents/${id}/retry`, { body: {}, csrf }, parseManual);
export const listConversations = () =>
  request("/api/conversations", {}, parseConversations);
export const getConversation = (id: string) =>
  request(`/api/conversations/${id}`, {}, parseConversation);
export const createConversation = (csrf: string, deviceId?: string) =>
  request<ConversationSummary>(
    "/api/conversations",
    {
      body: { device_id: deviceId },
      csrf,
    },
    parseConversationSummary,
  );

export async function sendMessage(
  id: string,
  message: string,
  requestId: string,
  csrf: string,
  onEvent: (event: ChatEvent) => void,
  signal: AbortSignal,
) {
  const response = await fetch(`/api/conversations/${id}/messages`, {
    method: "POST",
    credentials: "same-origin",
    signal,
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
    body: JSON.stringify({ message, request_id: requestId }),
  });
  if (!response.ok) {
    const result = await response.json().catch(() => null);
    throw new ApiError(
      result?.detail || "The response could not be started.",
      response.status,
    );
  }
  if (!response.body)
    throw new ApiError("Streaming is unavailable in this browser.");
  await readChatStream(response.body, onEvent);
}

export async function downloadCitation(source: Citation) {
  return downloadManual({ id: source.document_id, filename: source.filename });
}

export const listHouseholdMembers = () =>
  request<{ id: string; name: string; is_you: boolean }[]>(
    "/api/household/members",
  );

export const updateProfile = (
  body: { first_name: string; last_name: string; email: string },
  csrf: string,
) =>
  request("/api/auth/profile", { body, csrf, method: "PATCH" }, parseSession);
