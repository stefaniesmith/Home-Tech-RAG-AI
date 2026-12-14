import { useEffect, useState } from "react";
import { ApiError, listHouseholdMembers, updateProfile } from "../../lib/api";
import type { Session } from "../../lib/types";
import { HouseholdCard } from "../auth/HouseholdCard";

export function SettingsPanel({
  session,
  onExpired,
  onSessionUpdated,
}: {
  session: Session;
  onExpired: () => void;
  onSessionUpdated?: (session: Session) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [email, setEmail] = useState("");
  const [saving, setSaving] = useState(false);
  const [profileError, setProfileError] = useState("");
  const [saved, setSaved] = useState(false);
  const [currentSession, setCurrentSession] = useState(session);
  function editProfile() {
    setFirstName(currentSession.user.first_name);
    setLastName(currentSession.user.last_name);
    setEmail(currentSession.user.email);
    setProfileError("");
    setSaved(false);
    setEditing(true);
  }
  async function saveProfile(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setProfileError("");
    try {
      const updated = await updateProfile(
        {
          first_name: firstName.trim(),
          last_name: lastName.trim(),
          email: email.trim(),
        },
        session.csrf_token,
      );
      setCurrentSession(updated);
      onSessionUpdated?.(updated);
      setRevision((value) => value + 1);
      setEditing(false);
      setSaved(true);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onExpired();
      else
        setProfileError(
          error instanceof Error
            ? error.message
            : "Could not save your profile.",
        );
    } finally {
      setSaving(false);
    }
  }
  const [members, setMembers] = useState<
    { id: string; name: string; is_you: boolean }[]
  >([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    listHouseholdMembers()
      .then((rows) => {
        if (active) setMembers(Array.isArray(rows) ? rows : []);
      })
      .catch((error) => {
        if (!active) return;
        if (error instanceof ApiError && error.status === 401) onExpired();
        else
          setError(
            error instanceof Error
              ? error.message
              : "Could not load household members.",
          );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [onExpired, revision]);
  return (
    <div className="settings-panel">
      <section className="settings-section" aria-labelledby="account-title">
        <h2 id="account-title">Your account</h2>
        {!editing && (
          <dl className="settings-account">
            <div>
              <dt>Name</dt>
              <dd>{currentSession.user.name}</dd>
            </div>
            <div>
              <dt>Email</dt>
              <dd>{currentSession.user.email}</dd>
            </div>
          </dl>
        )}
        {!editing && <button onClick={editProfile}>Edit profile</button>}
        {editing && (
          <form className="profile-form" onSubmit={saveProfile}>
            <label htmlFor="profile-first-name">First name</label>
            <input
              id="profile-first-name"
              autoComplete="given-name"
              required
              maxLength={80}
              value={firstName}
              onChange={(event) => setFirstName(event.target.value)}
              disabled={saving}
            />
            <label htmlFor="profile-last-name">Last name</label>
            <input
              id="profile-last-name"
              autoComplete="family-name"
              maxLength={80}
              value={lastName}
              onChange={(event) => setLastName(event.target.value)}
              disabled={saving}
            />
            <label htmlFor="profile-email">Email address</label>
            <input
              id="profile-email"
              type="email"
              autoComplete="email"
              required
              maxLength={254}
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              disabled={saving}
            />
            <p className="field-help">
              Use this email address to sign in after saving.
            </p>
            {profileError && (
              <p className="error" role="alert">
                {profileError}
              </p>
            )}
            <div>
              <button disabled={saving}>
                {saving ? "Saving…" : "Save changes"}
              </button>
              <button
                type="button"
                className="text-button"
                disabled={saving}
                onClick={() => setEditing(false)}
              >
                Cancel
              </button>
            </div>
          </form>
        )}
        {saved && <p role="status">Profile updated.</p>}
      </section>
      <section className="settings-section" aria-labelledby="members-title">
        <div className="settings-section-heading">
          <div>
            <h2 id="members-title">Household members</h2>
            <p>{session.household.name}</p>
          </div>
          {!loading && !error && (
            <span className="settings-member-count">
              {members.length} {members.length === 1 ? "member" : "members"}
            </span>
          )}
        </div>
        {loading && (
          <p className="settings-feedback" role="status">
            Loading household members…
          </p>
        )}
        {error && (
          <div className="settings-feedback" role="alert">
            <p>{error}</p>
            <button
              className="text-button"
              onClick={() => setRevision((value) => value + 1)}
            >
              Try again
            </button>
          </div>
        )}
        {!loading && !error && !members.length && (
          <p className="settings-feedback">No members to show.</p>
        )}
        {!!members.length && (
          <ul className="settings-members" aria-label="Household members">
            {members.map((member) => (
              <li key={member.id}>
                <span className="settings-avatar" aria-hidden="true">
                  {member.name.trim().charAt(0).toUpperCase()}
                </span>
                <span className="settings-member-name">{member.name}</span>
                {member.is_you && <span className="settings-you">You</span>}
              </li>
            ))}
          </ul>
        )}
      </section>
      <HouseholdCard session={session} onExpired={onExpired} />
    </div>
  );
}
