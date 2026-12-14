import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  act,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as api from "../../lib/api";
import { AuthForm } from "./AuthForm";
vi.mock("../../lib/api", async (original) => ({
  ...(await original<typeof api>()),
  login: vi.fn(),
  register: vi.fn(),
}));
beforeEach(() => vi.resetAllMocks());
afterEach(cleanup);
it("focuses the first field after changing authentication mode", () => {
  render(<AuthForm onSignedIn={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Create an account" }));
  expect(screen.getByLabelText("First name")).toHaveFocus();
  expect(screen.getByLabelText("Password")).toHaveAttribute(
    "autocomplete",
    "new-password",
  );
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(screen.getByLabelText("Email")).toHaveFocus();
  expect(screen.getByLabelText("Password")).toHaveAttribute(
    "autocomplete",
    "current-password",
  );
});
it("disables credentials during sign-in and focuses an error while preserving input for retry", async () => {
  let reject!: (error: Error) => void;
  vi.mocked(api.login).mockImplementation(
    () =>
      new Promise((_resolve, rejectPromise) => {
        reject = rejectPromise;
      }),
  );
  render(<AuthForm onSignedIn={vi.fn()} />);
  fireEvent.change(screen.getByLabelText("Email"), {
    target: { value: "alice@example.com" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "test credential" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(screen.getByRole("button", { name: "Signing in…" })).toBeDisabled();
  expect(screen.getByLabelText("Email")).toBeDisabled();
  expect(screen.getByLabelText("Password")).toBeDisabled();
  await act(async () => {
    reject(new Error("Email or password was not recognized."));
  });
  await waitFor(() => expect(screen.getByRole("alert")).toHaveFocus());
  expect(screen.getByLabelText("Email")).toHaveValue("alice@example.com");
  expect(screen.getByLabelText("Email")).toBeEnabled();
});
