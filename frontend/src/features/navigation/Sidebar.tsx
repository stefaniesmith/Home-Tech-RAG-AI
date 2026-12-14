import { useEffect, useRef } from "react";
import type { RefObject } from "react";
import type { ConversationSummary, Session } from "../../lib/types";

export function Sidebar({
  session,
  path,
  conversations,
  loading,
  error,
  onRefresh,
  onNavigate,
  onNew,
  onSignOut,
  pendingLogout,
  isMobile,
  isOpen,
  onClose,
  triggerRef,
}: {
  session: Session;
  path: string;
  conversations: ConversationSummary[];
  loading: boolean;
  error: string;
  onRefresh: () => void;
  onNavigate: (path: string) => void;
  onNew: () => void;
  onSignOut: () => void;
  pendingLogout: boolean;
  isMobile: boolean;
  isOpen: boolean;
  onClose: () => void;
  triggerRef: RefObject<HTMLButtonElement | null>;
}) {
  const panel = useRef<HTMLElement>(null);
  const close = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  useEffect(() => {
    if (isMobile && isOpen) close.current?.focus();
    else if (isMobile && wasOpen.current) triggerRef.current?.focus();
    wasOpen.current = isOpen;
    if (!isMobile || !isOpen) return;
    const keyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
      if (event.key !== "Tab") return;
      const elements = panel.current?.querySelectorAll<HTMLElement>(
        "a[href], button:not([disabled])",
      );
      if (!elements?.length) return;
      const first = elements[0],
        last = elements[elements.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", keyDown);
    return () => document.removeEventListener("keydown", keyDown);
  }, [isMobile, isOpen, onClose, triggerRef]);

  function follow(event: React.MouseEvent<HTMLAnchorElement>, target: string) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
      return;
    event.preventDefault();
    onNavigate(target);
  }
  function navigation(target: string, label: string, active: boolean) {
    return (
      <a
        href={target}
        aria-current={active ? "page" : undefined}
        onClick={(event) => follow(event, target)}
      >
        {label}
      </a>
    );
  }
  return (
    <aside
      ref={panel}
      id="workspace-navigation"
      className={`workspace-sidebar${isOpen ? " sidebar-open" : ""}`}
      hidden={isMobile && !isOpen}
      role={isMobile ? "dialog" : undefined}
      aria-modal={isMobile && isOpen ? true : undefined}
      aria-label="Navigation"
    >
      <div className="sidebar-brand">
        <a className="brand" href="/" onClick={(event) => follow(event, "/")}>
          <img
            className="brand-logo"
            src="/brand/logo-light.svg?v=mint-bubble-white-home-mint-help"
            alt="Home Tech Help"
          />
        </a>
        <button
          ref={close}
          hidden={!isMobile}
          className="sidebar-close"
          aria-label="Close navigation"
          onClick={onClose}
        >
          ×
        </button>
      </div>
      <button className="new-conversation" onClick={onNew}>
        <span aria-hidden="true">＋</span> New conversation
      </button>
      <nav className="sidebar-links" aria-label="Main navigation">
        {navigation("/", "Home", path === "/")}
        {navigation("/devices", "Devices", path.startsWith("/devices"))}
        {navigation("/activity", "Activity", path === "/activity")}
      </nav>
      <div className="sidebar-recent-heading">
        <h2>Recent conversations</h2>
        <button
          aria-label="Refresh conversations"
          disabled={loading}
          onClick={onRefresh}
        >
          ↻
        </button>
      </div>
      <nav className="sidebar-recents" aria-label="Recent conversations">
        {error && (
          <p className="sidebar-status" role="alert">
            {error}
          </p>
        )}
        {loading && !conversations.length ? (
          <p className="sidebar-status" role="status">
            Loading conversations…
          </p>
        ) : conversations.length ? (
          <ul>
            {conversations.slice(0, 12).map((row) => (
              <li key={row.id}>
                <a
                  href={`/conversations/${row.id}`}
                  title={row.title}
                  aria-current={
                    path === `/conversations/${row.id}` ? "page" : undefined
                  }
                  onClick={(event) => follow(event, `/conversations/${row.id}`)}
                >
                  <span className="sidebar-conversation-title">
                    {row.title}
                  </span>
                  <time dateTime={row.updated_at}>
                    {new Date(row.updated_at).toLocaleDateString(undefined, {
                      month: "short",
                      day: "numeric",
                    })}
                  </time>
                </a>
              </li>
            ))}
          </ul>
        ) : (
          !error && (
            <p className="sidebar-status">
              Your conversations will appear here.
            </p>
          )
        )}
      </nav>
      <div className="sidebar-account">
        <div className="sidebar-user">
          <span className="account-initial" aria-hidden="true">
            {Array.from(session.user.name)[0]?.toUpperCase()}
          </span>
          <div>
            <strong>{session.user.name}</strong>
            <span>{session.household.name}</span>
          </div>
        </div>
        <nav className="sidebar-links" aria-label="Account navigation">
          {navigation("/settings", "Settings", path === "/settings")}
        </nav>
        <button
          className="sidebar-signout"
          disabled={pendingLogout}
          onClick={onSignOut}
        >
          {pendingLogout ? "Signing out…" : "Sign out"}
        </button>
      </div>
    </aside>
  );
}
