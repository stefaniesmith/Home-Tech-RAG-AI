import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { login, register } from "../../lib/api";
import type { InvitationPreview, Session } from "../../lib/types";

interface Props {
  onSignedIn: (session: Session) => void;
  invitationToken?: string;
  invitation?: InvitationPreview;
}

export function AuthForm({ onSignedIn, invitationToken, invitation }: Props) {
  const [mode, setMode] = useState<"login" | "register">(
    invitationToken ? "register" : "login",
  );
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const isRegister = mode === "register";
  const firstField = useRef<HTMLInputElement>(null);
  const errorMessage = useRef<HTMLParagraphElement>(null);
  const previousMode = useRef(mode);
  useEffect(() => {
    if (previousMode.current !== mode) firstField.current?.focus();
    previousMode.current = mode;
  }, [mode]);
  useEffect(() => {
    if (error) errorMessage.current?.focus();
  }, [error]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "");
    const password = String(form.get("password") ?? "");
    setError("");
    setPending(true);
    try {
      const session = isRegister
        ? await register({
            first_name: String(form.get("first_name") ?? ""),
            last_name: String(form.get("last_name") ?? ""),
            email,
            password,
            ...(invitationToken ? { invitation_token: invitationToken } : {}),
          })
        : await login(email, password);
      onSignedIn(session);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Please try again.");
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="auth-card" aria-labelledby="auth-title">
      <h2 id="auth-title">
        {isRegister ? "Create your account" : "Welcome back"}
      </h2>
      {invitation && (
        <p>
          You’ve been invited to join{" "}
          <strong>{invitation.household_name}</strong>. Create a new account to
          join. This link can be used once.
        </p>
      )}
      {invitationToken && !isRegister && (
        <p>
          Existing accounts cannot join a different household. Signing in will
          open your current household.
        </p>
      )}
      <form key={mode} onSubmit={submit} aria-busy={pending}>
        <fieldset className="auth-fields" disabled={pending}>
          <legend className="visually-hidden">Account credentials</legend>
          {isRegister && (
            <>
              <label>
                First name
                <input
                  ref={firstField}
                  name="first_name"
                  autoComplete="given-name"
                  required
                  maxLength={80}
                />
              </label>
              <label>
                Last name
                <input
                  name="last_name"
                  autoComplete="family-name"
                  required
                  maxLength={80}
                />
              </label>
            </>
          )}
          <label>
            Email
            <input
              ref={isRegister ? undefined : firstField}
              name="email"
              type="email"
              autoComplete="email"
              required
              maxLength={254}
            />
          </label>
          <label>
            Password
            <input
              name="password"
              type="password"
              autoComplete={isRegister ? "new-password" : "current-password"}
              required
              minLength={isRegister ? 15 : 1}
              maxLength={128}
              aria-describedby={isRegister ? "password-help" : undefined}
            />
          </label>
          {isRegister && (
            <p className="field-help" id="password-help">
              Use at least 15 characters. A few memorable words work well.
            </p>
          )}
        </fieldset>
        {error && (
          <p ref={errorMessage} tabIndex={-1} className="error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" disabled={pending}>
          {pending
            ? isRegister
              ? "Creating account…"
              : "Signing in…"
            : isRegister
              ? "Create account"
              : "Sign in"}
        </button>
      </form>
      <p>
        {isRegister ? "Already have an account?" : "New here?"}{" "}
        <button
          className="text-button"
          disabled={pending}
          onClick={() => {
            setMode(isRegister ? "login" : "register");
            setError("");
          }}
        >
          {isRegister ? "Sign in" : "Create an account"}
        </button>
      </p>
    </section>
  );
}
