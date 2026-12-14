import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ConversationSummary, Device } from "../../lib/api";
import { ActivityPanel } from "./ActivityPanel";
import { groupActivity } from "./activityDates";

afterEach(cleanup);
const row = (
  id: string,
  updated: Date,
  device_id: string | null = null,
): ConversationSummary => ({
  id,
  device_id,
  title: `Conversation ${id}`,
  created_at: updated.toISOString(),
  updated_at: updated.toISOString(),
});
const device: Device = {
  id: "tv",
  name: "Living room TV",
  category: "Home electronics",
  manufacturer: "Maker",
  model_number: null,
  notes: null,
  icon: "tv-minimal",
  ownership: "household",
  manual: null,
  replacement: null,
  upload: null,
};
const defaults = {
  devices: [device],
  loading: false,
  error: "",
  onRetry: vi.fn(),
  onNew: vi.fn(),
  onNavigate: vi.fn(),
};
it("groups by local calendar days and sorts newest first without mutating input", () => {
  const now = new Date(2026, 11, 5, 12);
  const rows = [
    row("old", new Date(2026, 11, 3, 23, 59)),
    row("yesterday", new Date(2026, 11, 4, 23, 59)),
    row("morning", new Date(2026, 11, 5, 1)),
    row("recent", new Date(2026, 11, 5, 11)),
  ];
  expect(
    groupActivity(rows, now).map((group) => [
      group.label,
      group.conversations.map((item) => item.id),
    ]),
  ).toEqual([
    ["Today", ["recent", "morning"]],
    ["Yesterday", ["yesterday"]],
    ["Earlier", ["old"]],
  ]);
  expect(rows[0].id).toBe("old");
});
it("uses calendar days across a month boundary and omits empty groups", () => {
  expect(
    groupActivity(
      [row("previous", new Date(2026, 10, 30, 23))],
      new Date(2026, 11, 1, 1),
    ).map((group) => group.label),
  ).toEqual(["Yesterday"]);
  expect(groupActivity([])).toEqual([]);
});
it("shows accessible device context and preserves normal and modified link navigation", () => {
  const navigate = vi.fn();
  render(
    <ActivityPanel
      {...defaults}
      conversations={[
        row("known", new Date(), "tv"),
        row("general", new Date()),
        row("missing", new Date(), "removed"),
      ]}
      onNavigate={navigate}
    />,
  );
  const link = screen.getByRole("link", { name: /Conversation known/ });
  expect(within(link).getByText("Living room TV")).toBeInTheDocument();
  expect(link.querySelector(".lucide-tv-minimal")).toBeInTheDocument();
  expect(screen.getByText("General conversation")).toBeInTheDocument();
  expect(screen.getByText("Device conversation")).toBeInTheDocument();
  // Observe modified navigation without asking JSDOM to open a real URL.
  link.addEventListener("click", (event) => event.preventDefault(), {
    once: true,
  });
  fireEvent.click(link, { ctrlKey: true });
  expect(navigate).not.toHaveBeenCalled();
  fireEvent.click(link);
  expect(navigate).toHaveBeenCalledWith("/conversations/known");
});
it("distinguishes loading, failure with retry, and the empty-state action", () => {
  const retry = vi.fn(),
    start = vi.fn();
  const view = render(
    <ActivityPanel
      {...defaults}
      conversations={[]}
      loading
      onRetry={retry}
      onNew={start}
    />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Loading conversations");
  expect(screen.queryByText("No conversations yet")).not.toBeInTheDocument();
  view.rerender(
    <ActivityPanel
      {...defaults}
      conversations={[]}
      error="Could not load conversations."
      onRetry={retry}
      onNew={start}
    />,
  );
  expect(screen.getByRole("alert")).toHaveTextContent(
    "Could not load conversations.",
  );
  expect(screen.queryByText("No conversations yet")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(retry).toHaveBeenCalledOnce();
  view.rerender(
    <ActivityPanel {...defaults} conversations={[]} onNew={start} />,
  );
  expect(screen.getByText("No conversations yet")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "New conversation" }));
  expect(start).toHaveBeenCalledOnce();
});
it("keeps cached conversations visible if a refresh fails", () => {
  render(
    <ActivityPanel
      {...defaults}
      conversations={[row("cached", new Date())]}
      error="Refresh failed."
    />,
  );
  expect(
    screen.getByRole("link", { name: /Conversation cached/ }),
  ).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("Refresh failed.");
});
