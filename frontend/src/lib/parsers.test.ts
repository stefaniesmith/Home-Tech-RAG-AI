import { afterEach, expect, it, vi } from "vitest";
import {
  parseSession,
  parseDevice,
  parseDevices,
  parseManual,
  parseUploadTicket,
  parseDownloadTicket,
  parseUploadPolicy,
  parseConversation,
  parseConversations,
} from "./parsers";
import { parseChatEvent } from "./chatEvents";
import {
  getSession,
  login,
  register,
  listDevices,
  getDevice,
  createDevice,
  editDevice,
  completeUpload,
  retryProcessing,
  listConversations,
  getConversation,
  createConversation,
  uploadPolicy,
  uploadManual,
  downloadManual,
} from "./api";

const session = {
  user: {
    id: "u",
    name: "Name",
    first_name: "Name",
    last_name: "",
    email: "name@example.test",
  },
  household: { id: "h", name: "Home", member_count: 1 },
  csrf_token: "private-token",
};
const manual = {
  id: "m",
  filename: "manual.pdf",
  file_size: 20,
  page_count: null,
  processing_status: "uploading",
  processing_error: null,
  created_at: "2026-12-05",
};
const device = {
  id: "d",
  name: "TV",
  category: "Home electronics",
  manufacturer: "Example",
  model_number: null,
  notes: null,
  ownership: "household",
  manual: null,
  replacement: null,
  upload: null,
};
const summary = {
  id: "c",
  title: "Question",
  device_id: null,
  created_at: "2026-12-05",
  updated_at: "2026-12-05",
};
const citation = {
  label: "S1",
  chunk_id: "chunk",
  document_id: "m",
  device_id: "d",
  device_name: "TV",
  filename: "manual.pdf",
  page_number: 1,
  available: false,
};
const conversation = {
  ...summary,
  messages: [
    {
      id: "answer",
      turn_id: "t",
      role: "assistant",
      content: "Saved answer",
      citations: [citation],
    },
  ],
};
afterEach(() => vi.unstubAllGlobals());

it("accepts session restoration, pending/active manuals, nullable fields and future icons", () => {
  expect(parseSession(session)).toEqual(session);
  expect(parseDevice(device)).toEqual(device);
  for (const processing_status of [
    "uploading",
    "awaiting_processing",
    "processing",
    "ready",
    "failed",
  ]) {
    const m = { ...manual, processing_status, page_count: 2 };
    expect(parseManual(m)).toEqual(m);
    const d = {
      ...device,
      icon: "future-icon",
      manual: m,
      replacement: manual,
      upload: manual,
    };
    expect(parseDevices([d])).toEqual([d]);
  }
  expect(parseUploadPolicy({ max_bytes: 20, max_pages: 1 })).toEqual({
    max_bytes: 20,
    max_pages: 1,
  });
  expect(
    parseUploadTicket({
      document_id: "m",
      upload_url: "https://storage.test",
      headers: { "Content-Type": "application/pdf" },
    }),
  ).toBeTruthy();
  expect(parseDownloadTicket({ url: "https://storage.test" })).toBeTruthy();
});
it.each([
  [parseSession, { ...session, user: { ...session.user, email: null } }],
  [
    parseSession,
    { ...session, household: { ...session.household, member_count: "1" } },
  ],
  [parseSession, { ...session, csrf_token: undefined }],
  [parseDevices, {}],
  [parseDevices, [device, null]],
  [parseDevice, { ...device, manual: {} }],
  [parseDevice, { ...device, replacement: undefined }],
  [
    parseDevice,
    { ...device, upload: { ...manual, processing_status: "invalid" } },
  ],
  [parseDevice, { ...device, icon: 3 }],
  [parseManual, { ...manual, file_size: -1 }],
  [parseManual, { ...manual, page_count: "2" }],
  [
    parseUploadTicket,
    { document_id: "m", upload_url: "secret-url", headers: { bad: 1 } },
  ],
  [parseDownloadTicket, { url: null }],
  [parseUploadPolicy, { max_bytes: 10, max_pages: 0 }],
])("rejects malformed responses with controlled errors", (parse, value) => {
  expect(() => parse(value)).toThrow(/response was invalid/);
  try {
    parse(value);
  } catch (error) {
    expect(String(error)).not.toContain("private-token");
    expect(String(error)).not.toContain("secret-url");
  }
});
it("shares HTTP and SSE validation, accepting legacy absent/null sections", () => {
  for (const section of [undefined, null, "Setup"]) {
    const c = {
      ...conversation,
      messages: [
        { ...conversation.messages[0], citations: [{ ...citation, section }] },
      ],
    };
    expect(parseConversation(c)).toEqual(c);
    expect(
      parseChatEvent(JSON.stringify({ type: "complete", conversation: c })),
    ).toEqual({
      type: "complete",
      conversation: JSON.parse(JSON.stringify(c)),
    });
  }
  expect(parseConversations([summary])).toEqual([summary]);
});
it.each([
  { ...conversation, device_id: undefined },
  {
    ...conversation,
    messages: [{ ...conversation.messages[0], role: "tool" }],
  },
  {
    ...conversation,
    messages: [
      { ...conversation.messages[0], citations: [{ ...citation, section: 2 }] },
    ],
  },
  {
    ...conversation,
    messages: [
      {
        ...conversation.messages[0],
        citations: [{ ...citation, page_number: -1 }],
      },
    ],
  },
  { ...conversation, messages: null },
])("rejects malformed history through HTTP and SSE", (value) => {
  expect(() => parseConversation(value)).toThrow("response was invalid");
  expect(() =>
    parseChatEvent(JSON.stringify({ type: "complete", conversation: value })),
  ).toThrow("invalid event");
});

const calls = [
  () => getSession(),
  () => login("email", "password"),
  () =>
    register({
      first_name: "N",
      last_name: "S",
      email: "e",
      password: "p",
    }),
  () => listDevices(),
  () => getDevice("d"),
  () => createDevice({ ...device }, "csrf"),
  () => editDevice("d", device, "csrf"),
  () => completeUpload("m", "csrf"),
  () => retryProcessing("m", "csrf"),
  () => uploadPolicy(),
  () => listConversations(),
  () => getConversation("c"),
  () => createConversation("csrf"),
  () => uploadManual("d", new File(["pdf"], "manual.pdf"), "csrf", () => {}),
  () => downloadManual(manual),
];
it.each(calls.map((call, index) => ({ call, index })))(
  "validates HTTP endpoint $index before use",
  async ({ call }) => {
    const fetch = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify({ unexpected: "private-token" })),
      );
    vi.stubGlobal("fetch", fetch);
    await expect(call()).rejects.toThrow(/response was invalid/);
    expect(fetch).toHaveBeenCalledTimes(1);
  },
);
it("restores a valid session and preserves expired-session status", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(session)))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Sign in again." }), {
          status: 401,
        }),
      ),
  );
  await expect(getSession()).resolves.toEqual(session);
  await expect(getSession()).rejects.toMatchObject({
    status: 401,
    message: "Sign in again.",
  });
});
it("rejects invalid JSON without exposing response text", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response("private-token")),
  );
  await expect(getSession()).rejects.toThrow("server response was invalid");
});
