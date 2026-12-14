import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as api from "../../lib/api";
import { ConversationPanel } from "./ConversationPanel";

vi.mock("../../lib/api", async (original) => ({
  ...(await original<typeof api>()),
  getConversation: vi.fn(),
  sendMessage: vi.fn(),
  downloadCitation: vi.fn(),
}));
const session: api.Session = {
  user: {
    id: "u",
    name: "Alice",
    first_name: "Alice",
    last_name: "",
    email: "a@example.com",
  },
  household: { id: "h", name: "Home", member_count: 1 },
  csrf_token: "csrf",
};
const conversation: api.Conversation = {
  id: "c",
  title: "New conversation",
  device_id: null,
  created_at: "2026-12-03T00:00:00Z",
  updated_at: "2026-12-03T00:00:00Z",
  messages: [],
};
const complete: api.Conversation = {
  ...conversation,
  title: "Clean filter",
  messages: [
    {
      id: "u1",
      turn_id: "t",
      role: "user",
      content: "Clean filter",
      citations: [],
    },
    {
      id: "a1",
      turn_id: "t",
      role: "assistant",
      content: "Clean it monthly [S1].",
      citations: [
        {
          label: "S1",
          chunk_id: "chunk",
          document_id: "doc",
          device_id: "device",
          device_name: "Microwave",
          filename: "manual.pdf",
          page_number: 33,
          available: true,
        },
      ],
    },
  ],
};
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.getConversation).mockResolvedValue(conversation);
  vi.mocked(api.downloadCitation).mockResolvedValue(undefined);
});
afterEach(cleanup);

it("streams and replaces the draft with the saved answer and citations", async () => {
  vi.mocked(api.sendMessage).mockImplementation(
    async (_id, _text, _requestId, _csrf, emit) => {
      emit({ type: "status", text: "Searching your manuals…" });
      emit({ type: "delta", text: "Draft text" });
      emit({ type: "complete", conversation: complete });
    },
  );
  render(<ConversationPanel id="c" session={session} onExpired={vi.fn()} />);
  fireEvent.change(await screen.findByLabelText("Your question"), {
    target: { value: "Clean filter" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect(
    await screen.findByRole("button", {
      name: "Source 1: Microwave, Page 33",
    }),
  ).toHaveTextContent("1");
  expect(screen.getByText(/Clean it monthly/)).toBeInTheDocument();
  expect(screen.queryByText("Draft text")).not.toBeInTheDocument();
  expect(screen.getByText(/Page 33/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Download manual" }));
  expect(api.downloadCitation).toHaveBeenCalledWith(
    complete.messages[1].citations[0],
  );
});

it("keeps history while marking removed citations unavailable", async () => {
  vi.mocked(api.getConversation).mockResolvedValue({
    ...complete,
    messages: [
      complete.messages[0],
      {
        ...complete.messages[1],
        citations: [{ ...complete.messages[1].citations[0], available: false }],
      },
    ],
  });
  render(<ConversationPanel id="c" session={session} onExpired={vi.fn()} />);
  expect(
    await screen.findByText("Source no longer available"),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Download manual" }),
  ).not.toBeInTheDocument();
});

it("reuses the request ID after a broken stream and clears partial prose", async () => {
  vi.mocked(api.sendMessage).mockImplementation(
    async (_id, _text, _requestId, _csrf, emit) => {
      emit({ type: "delta", text: "Incomplete response" });
      throw new api.ApiError("Connection lost");
    },
  );
  render(<ConversationPanel id="c" session={session} onExpired={vi.fn()} />);
  fireEvent.change(await screen.findByLabelText("Your question"), {
    target: { value: "Clean filter" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Connection lost");
  await waitFor(() =>
    expect(screen.queryByText("Incomplete response")).not.toBeInTheDocument(),
  );
  expect(screen.getByLabelText("Your question")).toHaveValue("Clean filter");
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(api.sendMessage).toHaveBeenCalledTimes(2));
  expect(vi.mocked(api.sendMessage).mock.calls[0][2]).toBe(
    vi.mocked(api.sendMessage).mock.calls[1][2],
  );
});

it("sends the initial Home question once after loading the conversation", async () => {
  vi.mocked(api.sendMessage).mockImplementation(
    async (_id, _text, _requestId, _csrf, emit) =>
      emit({ type: "complete", conversation: complete }),
  );
  render(
    <ConversationPanel
      id="c"
      initialMessage="Clean filter"
      session={session}
      onExpired={vi.fn()}
    />,
  );
  await waitFor(() => expect(api.sendMessage).toHaveBeenCalledTimes(1));
  expect(vi.mocked(api.sendMessage).mock.calls[0][1]).toBe("Clean filter");
});

it("clears and disables the composer immediately while keeping the sent bubble", async () => {
  let finish!: () => void;
  vi.mocked(api.sendMessage).mockImplementation(
    (_id, _text, _requestId, _csrf, emit) =>
      new Promise<void>((resolve) => {
        finish = () => {
          emit({ type: "complete", conversation: complete });
          resolve();
        };
      }),
  );
  render(<ConversationPanel id="c" session={session} onExpired={vi.fn()} />);
  const input = await screen.findByLabelText("Your question");
  fireEvent.change(input, { target: { value: "Clean filter" } });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect(input).toHaveValue("");
  expect(input).toBeDisabled();
  expect(screen.getByText("Clean filter", { exact: true })).toBeInTheDocument();
  await act(async () => {
    finish();
  });
  expect(input).toHaveValue("");
  expect(input).toBeEnabled();
});

it("uses a new request ID when the same question is sent after a successful reply", async () => {
  vi.mocked(api.sendMessage).mockImplementation(
    async (_id, _text, _requestId, _csrf, emit) => {
      emit({ type: "complete", conversation: complete });
    },
  );
  render(<ConversationPanel id="c" session={session} onExpired={vi.fn()} />);
  const input = await screen.findByLabelText("Your question");
  for (let i = 0; i < 2; i++) {
    fireEvent.change(input, { target: { value: "Clean filter" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    await waitFor(() => expect(input).toBeEnabled());
  }
  expect(api.sendMessage).toHaveBeenCalledTimes(2);
  expect(vi.mocked(api.sendMessage).mock.calls[0][2]).not.toBe(
    vi.mocked(api.sendMessage).mock.calls[1][2],
  );
});

it("formats streamed and saved assistant answers while keeping user Markdown literal", async () => {
  let finish!: () => void;
  const content =
    "## Child lock\n\n1. Open **Settings**.\n2. Choose Safety. [S1]";
  vi.mocked(api.sendMessage).mockImplementation(
    (_id, _text, _requestId, _csrf, emit) =>
      new Promise<void>((resolve) => {
        emit({ type: "delta", text: content });
        finish = () => {
          emit({
            type: "complete",
            conversation: {
              ...complete,
              messages: [
                { ...complete.messages[0], content: "**My question**" },
                { ...complete.messages[1], content },
              ],
            },
          });
          resolve();
        };
      }),
  );
  render(<ConversationPanel id="c" session={session} onExpired={vi.fn()} />);
  fireEvent.change(await screen.findByLabelText("Your question"), {
    target: { value: "**My question**" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect(
    await screen.findByRole("heading", { name: "Child lock" }),
  ).toBeInTheDocument();
  expect(screen.getByText("**My question**")).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /Source 1:/ }),
  ).not.toBeInTheDocument();
  await act(async () => {
    finish();
  });
  expect(screen.getAllByRole("heading", { name: "Child lock" })).toHaveLength(
    1,
  );
  expect(screen.getByRole("list", { name: "Sources" })).toHaveTextContent(
    "Page 33",
  );
  expect(screen.getByText("**My question**")).toBeInTheDocument();
});

it("targets the matching source within each answer, including an unavailable source", async () => {
  vi.mocked(api.getConversation).mockResolvedValue({
    ...complete,
    messages: [
      complete.messages[1],
      {
        ...complete.messages[1],
        id: "a2",
        citations: [{ ...complete.messages[1].citations[0], available: false }],
      },
    ],
  });
  render(<ConversationPanel id="c" session={session} onExpired={vi.fn()} />);
  const badges = await screen.findAllByRole("button", {
    name: "Source 1: Microwave, Page 33",
  });
  const ids = badges.map((badge) => badge.getAttribute("aria-controls"));
  expect(ids[0]).not.toBe(ids[1]);
  fireEvent.click(badges[0]);
  expect(document.getElementById(ids[0]!)).toHaveFocus();
  expect(document.getElementById(ids[0]!)).toHaveClass("source-highlighted");
  fireEvent.click(
    screen.getAllByRole("button", {
      name: "Source 1: Microwave, Page 33",
    })[1],
  );
  expect(document.getElementById(ids[1]!)).toHaveFocus();
  expect(document.getElementById(ids[1]!)).toHaveClass("source-highlighted");
  expect(document.getElementById(ids[0]!)).not.toHaveClass(
    "source-highlighted",
  );
  expect(document.getElementById(ids[1]!)).toHaveTextContent(
    "Source no longer available",
  );
  expect(
    screen.getAllByRole("button", { name: "Download manual" }),
  ).toHaveLength(1);
});

it("groups page references under one manual download and renumbers inline and source badges together", async () => {
  const original = complete.messages[1].citations[0];
  vi.mocked(api.getConversation).mockResolvedValue({
    ...complete,
    messages: [
      {
        ...complete.messages[1],
        content: "Use gloves.[S3][S1][S2]",
        citations: [
          original,
          { ...original, label: "S2", page_number: 242 },
          { ...original, label: "S3", page_number: 141 },
        ],
      },
    ],
  });
  render(<ConversationPanel id="c" session={session} onExpired={vi.fn()} />);
  const first = await screen.findByRole("button", {
    name: "Source 1: Microwave, Page 141",
  });
  expect(
    screen.getAllByRole("button", { name: "Download manual" }),
  ).toHaveLength(1);
  expect(screen.getAllByText("manual.pdf", { exact: true })).toHaveLength(1);
  const references = screen.getByRole("list", {
    name: "Microwave page references",
  });
  expect(
    [...references.querySelectorAll(".source-label")].map(
      (el) => el.textContent,
    ),
  ).toEqual(["1", "2", "3"]);
  fireEvent.click(first);
  const target = document.getElementById(first.getAttribute("aria-controls")!);
  expect(target).toHaveFocus();
  expect(target).toHaveTextContent("Page 141");
  fireEvent.click(screen.getByRole("button", { name: "Download manual" }));
  expect(api.downloadCitation).toHaveBeenCalledTimes(1);
  expect(api.downloadCitation).toHaveBeenCalledWith(
    expect.objectContaining({ document_id: original.document_id }),
  );
});

it("does not pull the reader down during streaming and resumes following near the bottom", async () => {
  let emit!: (event: api.ChatEvent) => void;
  let finish!: () => void;
  vi.mocked(api.sendMessage).mockImplementation(
    (_id, _text, _requestId, _csrf, callback) =>
      new Promise<void>((resolve) => {
        emit = callback;
        finish = resolve;
      }),
  );
  const view = render(
    <ConversationPanel id="c" session={session} onExpired={vi.fn()} />,
  );
  const input = await screen.findByLabelText("Your question");
  const transcript =
    view.container.querySelector<HTMLElement>(".chat-transcript")!;
  const end = transcript.lastElementChild as HTMLElement;
  const scroll = vi.fn();
  end.scrollIntoView = scroll;
  Object.defineProperties(transcript, {
    scrollHeight: { configurable: true, value: 1000 },
    clientHeight: { configurable: true, value: 200 },
  });
  fireEvent.change(input, { target: { value: "Help me" } });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect(scroll).toHaveBeenCalled();
  scroll.mockClear();
  transcript.scrollTop = 0;
  fireEvent.scroll(transcript);
  await act(async () => {
    emit({ type: "delta", text: "New streamed text" });
  });
  expect(scroll).not.toHaveBeenCalled();
  transcript.scrollTop = 800;
  fireEvent.scroll(transcript);
  await act(async () => {
    emit({ type: "delta", text: " and more text" });
  });
  expect(scroll).toHaveBeenCalledOnce();
  await act(async () => {
    emit({ type: "complete", conversation: complete });
    finish();
  });
});

it("offers a safe retry when opening conversation history fails", async () => {
  vi.mocked(api.getConversation).mockRejectedValueOnce(
    new api.ApiError("History temporarily unavailable.", 503),
  );
  render(<ConversationPanel id="c" session={session} onExpired={vi.fn()} />);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "History temporarily unavailable.",
  );
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await screen.findByLabelText("Your question");
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(api.getConversation).toHaveBeenCalledTimes(2);
  expect(api.sendMessage).not.toHaveBeenCalled();
});
