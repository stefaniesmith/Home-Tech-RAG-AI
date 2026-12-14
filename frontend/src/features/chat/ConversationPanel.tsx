import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { Conversation, Session } from "../../lib/types";

import { AnswerContent } from "./AnswerContent";
import { ConversationMessage } from "./ConversationMessage";
import { useConversationStream } from "./useConversationStream";

export function ConversationPanel({
  id,
  session,
  onExpired,
  initialMessage,
  embedded = false,
  onUpdated,
}: {
  id: string;
  session: Session;
  onExpired: () => void;
  initialMessage?: string;
  embedded?: boolean;
  onUpdated?: (conversation: Conversation) => void;
}) {
  const citationPrefix = useId();
  const [highlightedSource, setHighlightedSource] = useState("");
  const highlightTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (highlightTimer.current) clearTimeout(highlightTimer.current);
    },
    [],
  );
  const sourceId = (messageId: string, label: string) =>
    `${citationPrefix}-${encodeURIComponent(messageId)}-${label}`;
  function showSource(messageId: string, label: string) {
    const id = sourceId(messageId, label);
    const target = document.getElementById(id);
    if (!target) return;
    if (highlightTimer.current) clearTimeout(highlightTimer.current);
    setHighlightedSource(id);
    target.focus({ preventScroll: true });
    target.scrollIntoView?.({ block: "nearest", behavior: "instant" });
    highlightTimer.current = setTimeout(() => setHighlightedSource(""), 2500);
  }
  const {
    conversation,
    message,
    setMessage,
    draft,
    pendingMessage,
    status,
    error,
    setError,
    busy,
    followLatest,
    submit,
    retryHistory,
  } = useConversationStream({
    id,
    session,
    onExpired,
    initialMessage,
    onUpdated,
  });
  const composer = useRef<HTMLFormElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const startedInitial = useRef(false);
  const end = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (followLatest.current)
      end.current?.scrollIntoView?.({ block: "nearest" });
  }, [draft, conversation, pendingMessage, followLatest]);

  useEffect(() => {
    if (
      conversation &&
      initialMessage &&
      !conversation.messages.length &&
      !startedInitial.current
    ) {
      startedInitial.current = true;
      composer.current?.requestSubmit();
    }
  }, [conversation, initialMessage]);

  const composerReady = Boolean(conversation);
  useLayoutEffect(() => {
    const field = input.current;
    if (!field) return;
    const resize = () => {
      field.style.height = "auto";
      const maximum = 144;
      field.style.height = `${Math.min(field.scrollHeight, maximum)}px`;
      field.style.overflowY = field.scrollHeight > maximum ? "auto" : "hidden";
    };
    resize();
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, [message, composerReady]);

  return (
    <section className="conversation-panel">
      {!embedded && <h1>{conversation?.title || "Conversation"}</h1>}
      {error && (
        <div className="error" role="alert">
          <p>{error}</p>
          {!conversation && (
            <button className="text-button" onClick={retryHistory}>
              Try again
            </button>
          )}
        </div>
      )}
      {!conversation && !error && <p role="status">Loading conversation…</p>}
      {conversation && (
        <>
          {!conversation.messages.length && (
            <p>
              Ask a question about your device. I’ll look for guidance in your
              manuals.
            </p>
          )}
          <div
            className="chat-transcript"
            onScroll={(event) => {
              const pane = event.currentTarget;
              followLatest.current =
                pane.scrollHeight - pane.scrollTop - pane.clientHeight < 96;
            }}
          >
            {conversation.messages.map((item) => (
              <ConversationMessage
                key={item.id}
                item={item}
                sourceId={sourceId}
                showSource={showSource}
                highlightedSource={highlightedSource}
                onError={setError}
              />
            ))}
            {pendingMessage && (
              <article className="chat-message user" aria-label="Your message">
                <p className="message-author">You</p>
                <div className="message-content">{pendingMessage}</div>
              </article>
            )}
            {busy && (
              <article className="chat-message assistant" aria-busy="true">
                <p className="chat-progress" role="status">
                  {status}
                </p>
                <AnswerContent content={draft} />
              </article>
            )}
            <div ref={end} />
          </div>
          <div className="composer-dock">
            <form
              ref={composer}
              className="message-composer"
              onSubmit={submit}
              aria-busy={busy}
            >
              <label className="visually-hidden" htmlFor="chat-message">
                Your question
              </label>
              <textarea
                ref={input}
                id="chat-message"
                value={message}
                onChange={(event) => setMessage(event.target.value)}
                placeholder="Ask about your device…"
                maxLength={8000}
                rows={1}
                required
                disabled={busy}
              />
              <button
                type="submit"
                disabled={busy || !message.trim()}
                aria-label="Send message"
                title={busy ? "Responding…" : "Send message"}
              >
                <svg
                  width="20"
                  height="20"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="M12 19V5M5 12l7-7 7 7" />
                </svg>
              </button>
            </form>
          </div>
        </>
      )}
    </section>
  );
}
