import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as api from "../../lib/api";
import { SettingsPanel } from "./SettingsPanel";
vi.mock("../../lib/api", async (original) => ({
  ...(await original<typeof api>()),
  listHouseholdMembers: vi.fn(),
  createInvitation: vi.fn(),
  updateProfile: vi.fn(),
}));
const session: api.Session = {
  user: {
    id: "u",
    name: "Alice",
    first_name: "Alice",
    last_name: "",
    email: "alice@example.com",
  },
  household: { id: "h", name: "My household", member_count: 2 },
  csrf_token: "csrf",
};
const invitation = {
  url: "http://localhost:5173/#invite=fixture",
  expires_at: "2099-12-07T15:00:00Z",
};
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.listHouseholdMembers).mockResolvedValue([
    { id: "u", name: "Alice", is_you: true },
    { id: "v", name: "Alex", is_you: false },
  ]);
  vi.mocked(api.createInvitation).mockResolvedValue(invitation);
});
afterEach(cleanup);
it("shows read-only account details and a You badge on the correct member", async () => {
  render(<SettingsPanel session={session} onExpired={vi.fn()} />);
  expect(screen.getByText("alice@example.com")).toBeInTheDocument();
  const members = await screen.findByRole("list", {
    name: "Household members",
  });
  expect(within(members).getByText("You").closest("li")).toHaveTextContent(
    "Alice",
  );
  expect(screen.getByText("2 members")).toBeInTheDocument();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
});
it("reports member load failures with retry without showing a false empty state", async () => {
  vi.mocked(api.listHouseholdMembers).mockRejectedValueOnce(
    new Error("Members unavailable."),
  );
  render(<SettingsPanel session={session} onExpired={vi.fn()} />);
  expect(screen.getByRole("status")).toHaveTextContent(
    "Loading household members",
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Members unavailable.",
  );
  expect(screen.queryByText("No members to show.")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await screen.findByRole("list", { name: "Household members" });
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
it("creates and copies the exact invitation link with clear expiry and success feedback", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText },
  });
  render(<SettingsPanel session={session} onExpired={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Invite someone" }));
  const field = await screen.findByLabelText("Invitation link");
  expect(field).toHaveValue(invitation.url);
  expect(api.createInvitation).toHaveBeenCalledWith("csrf");
  expect(document.querySelector("time")).toHaveAttribute(
    "datetime",
    invitation.expires_at,
  );
  expect(screen.getByText(/For one new account/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Copy link" }));
  expect(
    await screen.findByText("Link copied to clipboard."),
  ).toBeInTheDocument();
  expect(writeText).toHaveBeenCalledWith(invitation.url);
});
it("selects the link for manual copying if clipboard access fails and allows retry", async () => {
  const writeText = vi
    .fn()
    .mockRejectedValueOnce(new Error("Denied"))
    .mockResolvedValueOnce(undefined);
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText },
  });
  render(<SettingsPanel session={session} onExpired={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Invite someone" }));
  const field = await screen.findByLabelText("Invitation link");
  fireEvent.click(screen.getByRole("button", { name: "Copy link" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Select and copy the link",
  );
  expect(field).toHaveFocus();
  expect((field as HTMLInputElement).selectionEnd).toBe(invitation.url.length);
  fireEvent.click(screen.getByRole("button", { name: "Copy link" }));
  await screen.findByText("Link copied to clipboard.");
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
it("keeps the previous link if creating another fails and replaces it after a successful retry", async () => {
  render(<SettingsPanel session={session} onExpired={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Invite someone" }));
  await screen.findByLabelText("Invitation link");
  vi.mocked(api.createInvitation).mockRejectedValueOnce(
    new Error("Please try again."),
  );
  fireEvent.click(screen.getByRole("button", { name: "Create another link" }));
  await screen.findByRole("alert");
  expect(screen.getByLabelText("Invitation link")).toHaveValue(invitation.url);
  vi.mocked(api.createInvitation).mockResolvedValueOnce({
    ...invitation,
    url: invitation.url + "-new",
  });
  fireEvent.click(screen.getByRole("button", { name: "Create another link" }));
  await waitFor(() =>
    expect(screen.getByLabelText("Invitation link")).toHaveValue(
      invitation.url + "-new",
    ),
  );
});
it("expires the session on an unauthorized invitation action", async () => {
  const expired = vi.fn();
  vi.mocked(api.createInvitation).mockRejectedValueOnce(
    new api.ApiError("Expired", 401),
  );
  render(<SettingsPanel session={session} onExpired={expired} />);
  fireEvent.click(screen.getByRole("button", { name: "Invite someone" }));
  await waitFor(() => expect(expired).toHaveBeenCalledOnce());
});

it("saves profile edits and updates the displayed account", async () => {
  const updated = {
    ...session,
    user: {
      ...session.user,
      name: "Alice Smith",
      first_name: "Alice",
      last_name: "Smith",
      email: "new@example.com",
    },
  };
  vi.mocked(api.updateProfile).mockResolvedValue(updated);
  const onSessionUpdated = vi.fn();
  render(
    <SettingsPanel
      session={session}
      onExpired={vi.fn()}
      onSessionUpdated={onSessionUpdated}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Edit profile" }));
  fireEvent.change(screen.getByLabelText("Last name"), {
    target: { value: "Smith" },
  });
  fireEvent.change(screen.getByLabelText("Email address"), {
    target: { value: "new@example.com" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await screen.findByText("Profile updated.");
  expect(api.updateProfile).toHaveBeenCalledWith(
    { first_name: "Alice", last_name: "Smith", email: "new@example.com" },
    "csrf",
  );
  expect(onSessionUpdated).toHaveBeenCalledWith(updated);
  expect(screen.getByText("new@example.com")).toBeInTheDocument();
});
it("keeps edits available when saving fails", async () => {
  vi.mocked(api.updateProfile).mockRejectedValue(
    new api.ApiError("An account already uses this email.", 409),
  );
  render(<SettingsPanel session={session} onExpired={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Edit profile" }));
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "An account already uses this email.",
  );
  expect(screen.getByLabelText("First name")).toHaveValue("Alice");
});
