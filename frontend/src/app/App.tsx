import { useCallback, useEffect, useState } from "react";
import { ApiError, getSession, logout, previewInvitation } from "../lib/api";
import type { InvitationPreview, Session } from "../lib/types";
import { AuthForm } from "../features/auth/AuthForm";
import { Workspace } from "./Workspace";

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [sessionNotice, setSessionNotice] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [pendingLogout, setPendingLogout] = useState(false);
  const [invitationToken, setInvitationToken] = useState<string | undefined>(
    () =>
      new URLSearchParams(window.location.hash.slice(1)).get("invite") ||
      undefined,
  );
  const [invitation, setInvitation] = useState<InvitationPreview>();
  const [invitationError, setInvitationError] = useState("");

  useEffect(() => {
    const updateInvitation = () =>
      setInvitationToken(
        new URLSearchParams(window.location.hash.slice(1)).get("invite") ||
          undefined,
      );
    window.addEventListener("hashchange", updateInvitation);
    return () => window.removeEventListener("hashchange", updateInvitation);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    getSession(controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setSession(value);
      })
      .catch((error) => {
        if (
          !controller.signal.aborted &&
          !(error instanceof ApiError && error.status === 401)
        )
          setError(
            error instanceof Error ? error.message : "Please try again.",
          );
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [attempt]);

  useEffect(() => {
    if (!invitationToken) return;
    const controller = new AbortController();
    setInvitation(undefined);
    setInvitationError("");
    previewInvitation(invitationToken, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setInvitation(value);
      })
      .catch((error) => {
        if (!controller.signal.aborted)
          setInvitationError(
            error instanceof Error
              ? error.message
              : "Could not open the invitation.",
          );
      });
    return () => controller.abort();
  }, [invitationToken]);

  const sessionExpired = useCallback(() => {
    setSession(null);
    setError("");
    setSessionNotice("Your session has expired. Please sign in again.");
  }, []);

  function clearInvitation() {
    setInvitationToken(undefined);
    setInvitation(undefined);
    setInvitationError("");
    window.history.replaceState(
      null,
      "",
      window.location.pathname + window.location.search,
    );
  }
  function signedIn(value: Session) {
    setSession(value);
    setError("");
    setSessionNotice("");
    clearInvitation();
  }
  async function signOut() {
    if (!session) return;
    setPendingLogout(true);
    setError("");
    try {
      await logout(session.csrf_token);
      setSession(null);
      clearInvitation();
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) setSession(null);
      else
        setError(error instanceof Error ? error.message : "Please try again.");
    } finally {
      setPendingLogout(false);
    }
  }

  if (session && !loading) {
    return (
      <Workspace
        session={session}
        onSessionUpdated={setSession}
        onExpired={sessionExpired}
        onSignOut={signOut}
        pendingLogout={pendingLogout}
        accountError={error}
        notice={
          invitationToken ? (
            <p className="notice">
              You’re already signed in. Invitations are for new accounts only.{" "}
              <button className="text-button" onClick={clearInvitation}>
                Continue to your household
              </button>
            </p>
          ) : undefined
        }
      />
    );
  }

  return (
    <div className="shell auth-shell">
      <header>
        <a className="brand" href="/">
          <img
            className="brand-logo"
            src="/brand/logo.svg"
            alt="Home Tech Help"
          />
        </a>
      </header>
      <main>
        {loading ? (
          <p role="status">Opening Home Tech Help…</p>
        ) : (
          <>
            {sessionNotice && <p role="status">{sessionNotice}</p>}
            {error && (
              <div className="error" role="alert">
                <p>{error}</p>
                {!session && (
                  <button onClick={() => setAttempt((value) => value + 1)}>
                    Try again
                  </button>
                )}
              </div>
            )}
            {!error && (
              <>
                <div className="auth-layout">
                  <div className="auth-introduction">
                    <h1>
                      Your helpful assistant for the technology and appliances
                      in your home.
                    </h1>
                    <p className="intro">
                      Get answers, step-by-step instructions, and
                      troubleshooting help for the things you use every day.
                    </p>
                  </div>
                  <div className="auth-entry">
                    {invitationError ? (
                      <section className="auth-card">
                        <p role="alert">{invitationError}</p>
                        <button onClick={clearInvitation}>
                          Continue without invitation
                        </button>
                      </section>
                    ) : invitationToken && !invitation ? (
                      <p role="status">Opening invitation…</p>
                    ) : (
                      <AuthForm
                        onSignedIn={signedIn}
                        invitationToken={invitationToken}
                        invitation={invitation}
                      />
                    )}
                  </div>
                </div>
              </>
            )}
          </>
        )}
      </main>
    </div>
  );
}
