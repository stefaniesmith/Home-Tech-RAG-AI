import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Sidebar } from "../features/navigation/Sidebar";
import {
  ApiError,
  createConversation,
  listConversations,
  listDevices,
} from "../lib/api";
import type { ConversationSummary, Device, Session } from "../lib/types";
import { ActivityPanel } from "../features/activity/ActivityPanel";
import { HomePanel } from "../features/home/HomePanel";
import { SettingsPanel } from "../features/settings/SettingsPanel";
import { DevicesPanel } from "../features/devices/DevicesPanel";
import { ConversationPanel } from "../features/chat/ConversationPanel";

export function Workspace({
  session,
  onExpired,
  onSessionUpdated,
  onSignOut,
  pendingLogout,
  accountError,
  notice,
}: {
  session: Session;
  onExpired: () => void;
  onSessionUpdated?: (session: Session) => void;
  onSignOut: () => void;
  pendingLogout: boolean;
  accountError?: string;
  notice?: ReactNode;
}) {
  const [path, setPath] = useState(window.location.pathname);
  const [isMobile, setIsMobile] = useState(
    () => window.matchMedia?.("(max-width: 800px)").matches ?? false,
  );
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [conversationLoading, setConversationLoading] = useState(true);
  const [conversationError, setConversationError] = useState("");
  const [conversationRevision, setConversationRevision] = useState(0);
  const [activeConversation, setActiveConversation] =
    useState<ConversationSummary>();
  const menuButton = useRef<HTMLButtonElement>(null);
  const homeQuestion = useRef<HTMLTextAreaElement>(null);
  const pageHeading = useRef<HTMLHeadingElement>(null);
  const mainPane = useRef<HTMLElement>(null);
  const focusDestination = useRef<"heading" | "question">("heading");
  const previousPath = useRef(path);
  const closeSidebar = useCallback(() => setSidebarOpen(false), []);
  const refreshConversations = useCallback(
    () => setConversationRevision((value) => value + 1),
    [],
  );
  const conversationUpdated = useCallback((row: ConversationSummary) => {
    setActiveConversation(row);
    setConversationRevision((value) => value + 1);
  }, []);
  const [devices, setDevices] = useState<Device[]>([]);
  const [devicesState, setDevicesState] = useState<
    "loading" | "ready" | "failed"
  >("loading");
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [selected, setSelected] = useState("");
  const [question, setQuestion] = useState("");
  const [initialQuestion, setInitialQuestion] = useState<{
    id: string;
    text: string;
  }>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const isHome = path === "/";
  const isActivity = path === "/activity";
  const isSettings = path === "/settings";
  const isDevices = path === "/devices" || path.startsWith("/devices/");
  const conversationId = path.match(/^\/conversations\/([a-f0-9-]+)$/)?.[1];
  function navigate(target: string, focus: "heading" | "question" = "heading") {
    focusDestination.current = focus;
    if (target === path)
      window.requestAnimationFrame(() => {
        if (focus === "question") homeQuestion.current?.focus();
        else pageHeading.current?.focus({ preventScroll: true });
      });
    window.history.pushState(null, "", target);
    setPath(target);
    setError("");
    setSidebarOpen(false);
  }
  function report(error: unknown) {
    if (error instanceof ApiError && error.status === 401) onExpired();
    else
      setError(
        error instanceof Error
          ? error.message
          : "The request could not be completed.",
      );
  }
  useEffect(() => {
    const changed = () => {
      focusDestination.current = "heading";
      setPath(window.location.pathname);
      setError("");
      setSidebarOpen(false);
    };
    window.addEventListener("popstate", changed);
    return () => window.removeEventListener("popstate", changed);
  }, []);
  useEffect(() => {
    if (previousPath.current === path) return;
    previousPath.current = path;
    const frame = window.requestAnimationFrame(() => {
      if (mainPane.current) mainPane.current.scrollTop = 0;
      if (focusDestination.current === "question")
        homeQuestion.current?.focus();
      else pageHeading.current?.focus({ preventScroll: true });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [path]);
  useEffect(() => {
    const media = window.matchMedia?.("(max-width: 800px)");
    if (!media) return;
    const changed = () => {
      setIsMobile(media.matches);
      setSidebarOpen(false);
    };
    media.addEventListener("change", changed);
    return () => media.removeEventListener("change", changed);
  }, []);
  useEffect(() => {
    let active = true;
    setConversationLoading(true);
    setConversationError("");
    listConversations()
      .then((rows) => {
        if (active) setConversations(Array.isArray(rows) ? rows : []);
      })
      .catch((error) => {
        if (!active) return;
        if (error instanceof ApiError && error.status === 401) onExpired();
        else
          setConversationError(
            error instanceof Error
              ? error.message
              : "Could not load conversations.",
          );
      })
      .finally(() => {
        if (active) setConversationLoading(false);
      });
    return () => {
      active = false;
    };
  }, [path, conversationRevision, onExpired]);
  useEffect(() => {
    if (!isHome && !isActivity && !conversationId) return;
    let active = true;
    setDevicesState("loading");
    listDevices()
      .then((rows) => {
        if (active) {
          setDevices(Array.isArray(rows) ? rows : []);
          setDevicesState("ready");
        }
      })
      .catch((error) => {
        if (!active) return;
        setDevicesState("failed");
        if (error instanceof ApiError && error.status === 401) onExpired();
        else
          setError(
            error instanceof Error ? error.message : "Could not load devices.",
          );
      });
    return () => {
      active = false;
    };
  }, [isHome, isActivity, conversationId, onExpired]);
  async function start(deviceId?: string, initial = "") {
    setBusy(true);
    setError("");
    try {
      const created = await createConversation(session.csrf_token, deviceId);
      setInitialQuestion(
        initial.trim() ? { id: created.id, text: initial.trim() } : undefined,
      );
      navigate(`/conversations/${created.id}`);
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }
  function link(target: string, label: string, active = false) {
    return (
      <a
        href={target}
        aria-current={active ? "page" : undefined}
        onClick={(event) => {
          if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
            return;
          event.preventDefault();
          navigate(target);
        }}
      >
        {label}
      </a>
    );
  }
  function newConversation() {
    setQuestion("");
    setSelected("");
    setInitialQuestion(undefined);
    navigate("/", "question");
  }
  const currentConversation =
    activeConversation?.id === conversationId
      ? activeConversation
      : conversations.find((row) => row.id === conversationId);
  const deviceName = devices.find(
    (device) => device.id === currentConversation?.device_id,
  )?.name;
  const conversationTitle =
    currentConversation?.title === "New conversation" && deviceName
      ? `New conversation — ${deviceName}`
      : currentConversation?.title || "Conversation";
  const title = isHome
    ? `Welcome, ${session.user.name}.`
    : isDevices
      ? "Devices"
      : isActivity
        ? "Activity"
        : isSettings
          ? "Settings"
          : conversationId
            ? conversationTitle
            : "Page not found";
  return (
    <div className="workspace-shell">
      <a className="skip-navigation" href="#workspace-main">
        Skip to content
      </a>
      <button
        className="sidebar-backdrop"
        aria-label="Dismiss navigation"
        hidden={!isMobile || !sidebarOpen}
        tabIndex={-1}
        onClick={closeSidebar}
      />
      <Sidebar
        session={session}
        path={path}
        conversations={conversations}
        loading={conversationLoading}
        error={conversationError}
        onRefresh={refreshConversations}
        onNavigate={navigate}
        onNew={newConversation}
        onSignOut={onSignOut}
        pendingLogout={pendingLogout}
        isMobile={isMobile}
        isOpen={sidebarOpen}
        onClose={closeSidebar}
        triggerRef={menuButton}
      />
      <div className="workspace-primary" inert={isMobile && sidebarOpen}>
        <header className="workspace-header">
          <img
            hidden={!isMobile}
            className="mobile-brand"
            src="/brand/logo.svg"
            alt="Home Tech Help"
          />
          <button
            hidden={!isMobile}
            ref={menuButton}
            className="mobile-menu"
            aria-label="Open navigation"
            aria-controls="workspace-navigation"
            aria-expanded={sidebarOpen}
            onClick={() => setSidebarOpen(true)}
          >
            ☰
          </button>
          <h1 ref={pageHeading} tabIndex={-1} title={title}>
            {title}
          </h1>
        </header>
        <div className="workspace-notices">
          {notice}
          {accountError && (
            <p className="error" role="alert">
              {accountError}
            </p>
          )}
        </div>
        <main
          ref={mainPane}
          id="workspace-main"
          tabIndex={-1}
          className={`workspace-content${conversationId ? " workspace-content-chat" : ""}`}
        >
          <div className="workspace-page">
            {error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
            {isHome && (
              <HomePanel
                devices={devices}
                devicesState={devicesState}
                question={question}
                selected={selected}
                busy={busy}
                questionRef={homeQuestion}
                onQuestionChange={setQuestion}
                onSelectedChange={setSelected}
                onStart={start}
                onNavigate={navigate}
              />
            )}
            {isDevices && (
              <DevicesPanel
                session={session}
                onExpired={onExpired}
                onAsk={(id) => start(id)}
                route={path}
                onNavigate={navigate}
              />
            )}
            {isActivity && (
              <ActivityPanel
                conversations={conversations}
                devices={devicesState === "ready" ? devices : []}
                loading={conversationLoading}
                error={conversationError}
                onRetry={refreshConversations}
                onNew={newConversation}
                onNavigate={navigate}
              />
            )}
            {isSettings && (
              <SettingsPanel
                session={session}
                onExpired={onExpired}
                onSessionUpdated={onSessionUpdated}
              />
            )}
            {conversationId && (
              <ConversationPanel
                key={conversationId}
                id={conversationId}
                initialMessage={
                  initialQuestion?.id === conversationId
                    ? initialQuestion.text
                    : undefined
                }
                session={session}
                onExpired={onExpired}
                embedded
                onUpdated={conversationUpdated}
              />
            )}
            {!isHome &&
              !isDevices &&
              !isActivity &&
              !isSettings &&
              !conversationId && (
                <section>
                  <p>This page is unavailable.</p>
                  {link("/", "Return home")}
                </section>
              )}
          </div>
        </main>
      </div>
    </div>
  );
}
