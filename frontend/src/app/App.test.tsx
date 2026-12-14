import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";

const session = {
  user: {
    id: "user-1",
    name: "Alice",
    first_name: "Alice",
    last_name: "",
    email: "alice@example.com",
  },
  household: { id: "house-1", name: "My household", member_count: 1 },
  csrf_token: "csrf-value",
};
const response = (status: number, body: unknown) => ({
  ok: status < 400,
  status,
  json: async () => body,
});
const signedOut = () => response(401, { detail: "Please sign in." });
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

it("restores a signed-in session and shows account information", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(200, session)));
  render(<App />);
  expect(
    await screen.findByRole("heading", { name: "Welcome, Alice." }),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("link", { name: "Settings" }));
  expect(screen.getByText("alice@example.com")).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Invite someone" }),
  ).toBeInTheDocument();
});

it("offers a retry when the session endpoint cannot be reached", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
  render(<App />);
  expect(
    await screen.findByRole("button", { name: "Try again" }),
  ).toBeInTheDocument();
  expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
});

it("registers an account and opens the protected home", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(signedOut())
    .mockResolvedValueOnce(response(201, session));
  vi.stubGlobal("fetch", fetch);
  render(<App />);
  fireEvent.click(
    await screen.findByRole("button", { name: "Create an account" }),
  );
  fireEvent.change(screen.getByLabelText("First name"), {
    target: { value: "Alice" },
  });
  fireEvent.change(screen.getByLabelText("Last name"), {
    target: { value: "Smith" },
  });
  fireEvent.change(screen.getByLabelText("Email"), {
    target: { value: "alice@example.com" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "several memorable words together" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create account" }));
  expect(
    await screen.findByRole("heading", { name: "Welcome, Alice." }),
  ).toBeInTheDocument();
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({
    first_name: "Alice",
    last_name: "Smith",
    email: "alice@example.com",
    password: "several memorable words together",
  });
});

it("uses the invitation fragment when registering and clears it afterward", async () => {
  window.history.replaceState(null, "", "/#invite=private-token");
  const fetch = vi.fn().mockImplementation(async (url: string) => {
    if (url.endsWith("/session")) return signedOut();
    if (url.endsWith("/preview"))
      return response(200, {
        household_name: "Our household",
        expires_at: "2026-12-04T00:00:00Z",
      });
    return response(201, session);
  });
  vi.stubGlobal("fetch", fetch);
  render(<App />);
  expect(await screen.findByText("Our household")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("First name"), {
    target: { value: "Alice" },
  });
  fireEvent.change(screen.getByLabelText("Last name"), {
    target: { value: "Smith" },
  });
  fireEvent.change(screen.getByLabelText("Email"), {
    target: { value: "alice@example.com" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "several memorable words together" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create account" }));
  await screen.findByRole("heading", { name: "Welcome, Alice." });
  const registration = fetch.mock.calls.find(([url]) =>
    url.endsWith("/register"),
  );
  expect(JSON.parse(registration![1].body).invitation_token).toBe(
    "private-token",
  );
  expect(window.location.hash).toBe("");
});

it("does not fall back to ordinary registration for an expired invitation", async () => {
  window.history.replaceState(null, "", "/#invite=expired-token");
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockImplementation(async (url: string) =>
        url.endsWith("/session")
          ? signedOut()
          : response(410, { detail: "This invitation is unavailable." }),
      ),
  );
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "This invitation is unavailable.",
  );
  expect(
    screen.queryByRole("button", { name: "Create account" }),
  ).not.toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Continue without invitation" }),
  );
  expect(await screen.findByLabelText("Email")).toBeInTheDocument();
});

it("creates an invitation with CSRF protection and signs out", async () => {
  const fetch = vi.fn().mockImplementation(async (url: string) => {
    if (url.endsWith("/session")) return response(200, session);
    if (url.endsWith("/logout")) return response(204, null);
    return response(201, {
      url: "http://localhost:5173/#invite=secret",
      expires_at: "2026-12-04T00:00:00Z",
    });
  });
  vi.stubGlobal("fetch", fetch);
  render(<App />);
  fireEvent.click(await screen.findByRole("link", { name: "Settings" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "Invite someone" }),
  );
  expect(await screen.findByLabelText("Invitation link")).toHaveValue(
    "http://localhost:5173/#invite=secret",
  );
  const create = fetch.mock.calls.find(([url]) => url.endsWith("/invitations"));
  expect(create![1].headers["X-CSRF-Token"]).toBe(session.csrf_token);
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  await waitFor(() =>
    expect(
      screen.getByRole("heading", { name: "Welcome back" }),
    ).toBeInTheDocument(),
  );
  expect(screen.queryByText("alice@example.com")).not.toBeInTheDocument();
});

it("shows the sign-in form immediately if an authenticated action finds an expired session", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockImplementation(async (url: string) =>
        url.endsWith("/session")
          ? response(200, session)
          : response(401, { detail: "Expired" }),
      ),
  );
  render(<App />);
  expect(
    await screen.findByRole("heading", { name: "Welcome back" }),
  ).toBeInTheDocument();
  expect(
    screen.getByText("Your session has expired. Please sign in again."),
  ).toBeInTheDocument();
});

it("opens an invitation added to the URL while the app is already open", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation(async (url: string) =>
      url.endsWith("/session")
        ? signedOut()
        : response(200, {
            household_name: "Inviting household",
            expires_at: "2026-12-04T00:00:00Z",
          }),
    ),
  );
  render(<App />);
  await screen.findByRole("heading", { name: "Welcome back" });
  window.history.replaceState(null, "", "/#invite=new-invitation-token");
  fireEvent(window, new HashChangeEvent("hashchange"));
  expect(
    await screen.findByRole("heading", { name: "Create your account" }),
  ).toBeInTheDocument();
  expect(screen.getByText("Inviting household")).toBeInTheDocument();
});

it("opens a mobile navigation drawer, traps focus, and restores focus on Escape", async () => {
  vi.stubGlobal(
    "matchMedia",
    vi.fn().mockReturnValue({
      matches: true,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }),
  );
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockImplementation(async (url: string) =>
        response(200, url.endsWith("/session") ? session : []),
      ),
  );
  render(<App />);
  const opener = await screen.findByRole("button", { name: "Open navigation" });
  expect(
    screen.queryByRole("dialog", { name: "Navigation" }),
  ).not.toBeInTheDocument();
  fireEvent.click(opener);
  const drawer = screen.getByRole("dialog", { name: "Navigation" });
  expect(drawer).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Close navigation" }),
  ).toHaveFocus();
  expect(document.querySelector(".workspace-primary")).toHaveAttribute("inert");
  const signOut = screen.getByRole("button", { name: "Sign out" });
  signOut.focus();
  fireEvent.keyDown(document, { key: "Tab" });
  expect(screen.getByRole("link", { name: "Home Tech Help" })).toHaveFocus();
  fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
  expect(signOut).toHaveFocus();
  fireEvent.keyDown(document, { key: "Escape" });
  expect(
    screen.queryByRole("dialog", { name: "Navigation" }),
  ).not.toBeInTheDocument();
  expect(opener).toHaveFocus();
  expect(document.querySelector(".workspace-primary")).not.toHaveAttribute(
    "inert",
  );
});

it("shows recent conversations and uses New conversation to clear and focus Home", async () => {
  const id = "00000000-0000-4000-8000-000000000001";
  const summary = {
    id,
    title: "Filter help",
    device_id: null,
    created_at: "2026-12-03T00:00:00Z",
    updated_at: "2026-12-03T00:00:00Z",
  };
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation(async (url: string) => {
      if (url.endsWith("/session")) return response(200, session);
      if (url === "/api/conversations") return response(200, [summary]);
      if (url.endsWith(`/conversations/${id}`))
        return response(200, { ...summary, messages: [] });
      return response(200, []);
    }),
  );
  render(<App />);
  fireEvent.click(await screen.findByRole("link", { name: /Filter help/ }));
  expect(
    await screen.findByRole("heading", { name: /Filter help/ }),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Filter help/ })).toHaveAttribute(
    "aria-current",
    "page",
  );
  fireEvent.click(screen.getByRole("button", { name: "New conversation" }));
  const input = await screen.findByLabelText("Your question");
  fireEvent.change(input, { target: { value: "Unsent question" } });
  fireEvent.click(screen.getByRole("button", { name: "New conversation" }));
  expect(input).toHaveValue("");
  await waitFor(() => expect(input).toHaveFocus());
  expect(window.location.pathname).toBe("/");
});

it("moves focus into a new screen and resets its scroll position, including history navigation", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockImplementation(async (url: string) =>
        response(200, url.endsWith("/session") ? session : []),
      ),
  );
  render(<App />);
  await screen.findByRole("heading", { name: "Welcome, Alice." });
  const main = screen.getByRole("main");
  main.scrollTop = 500;
  fireEvent.click(screen.getByRole("link", { name: "Activity" }));
  const heading = await screen.findByRole("heading", {
    name: "Activity",
    level: 1,
  });
  await waitFor(() => expect(heading).toHaveFocus());
  expect(main.scrollTop).toBe(0);
  window.history.pushState(null, "", "/settings");
  fireEvent(window, new PopStateEvent("popstate"));
  await waitFor(() =>
    expect(
      screen.getByRole("heading", { name: "Settings", level: 1 }),
    ).toHaveFocus(),
  );
});
