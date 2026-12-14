import { useRef, useState } from "react";
import { ApiError, createInvitation } from "../../lib/api";
import type { Invitation, Session } from "../../lib/types";

export function HouseholdCard({
  session,
  onExpired,
}: {
  session: Session;
  onExpired: () => void;
}) {
  const linkInput = useRef<HTMLInputElement>(null);
  const [invitation, setInvitation] = useState<Invitation | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  async function invite() {
    setPending(true);
    setError("");
    setCopied(false);
    try {
      setInvitation(await createInvitation(session.csrf_token));
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onExpired();
      else
        setError(error instanceof Error ? error.message : "Please try again.");
    } finally {
      setPending(false);
    }
  }
  async function copyLink() {
    if (!invitation) return;
    setError("");
    try {
      await navigator.clipboard.writeText(invitation!.url);
      setCopied(true);
    } catch {
      setCopied(false);
      linkInput.current?.focus();
      linkInput.current?.select();
      setError("Select and copy the link to share it.");
    }
  }
  return (
    <section
      className="settings-section settings-invitations"
      aria-labelledby="household-title"
    >
      <h2 id="household-title">Invite to your household</h2>
      <p className="settings-description">
        Share household devices and manuals with someone at home. Your
        conversations and personal devices stay private.
      </p>
      {!invitation && (
        <button disabled={pending} onClick={invite}>
          {pending ? "Creating link…" : "Invite someone"}
        </button>
      )}
      {invitation && (
        <div className="invitation-result">
          <p className="invitation-created" role="status">
            Link created
          </p>
          <label htmlFor="household-invitation-link">Invitation link</label>
          <div className="invitation-copy-row">
            <input
              id="household-invitation-link"
              ref={linkInput}
              readOnly
              value={invitation.url}
              aria-describedby="invitation-link-help"
              onFocus={(event) => event.target.select()}
            />
            <button disabled={pending} onClick={copyLink}>
              {copied ? "Copied" : "Copy link"}
            </button>
          </div>
          <p className="field-help" id="invitation-link-help">
            For one new account. Expires{" "}
            <time dateTime={invitation.expires_at}>
              {new Date(invitation.expires_at).toLocaleString()}
            </time>
            . Share it only with the person you want to invite.
          </p>
          {copied && (
            <p className="invitation-copied" role="status">
              Link copied to clipboard.
            </p>
          )}
          <button
            className="text-button invitation-another"
            disabled={pending}
            onClick={invite}
          >
            {pending ? "Creating link…" : "Create another link"}
          </button>
        </div>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
