import { useEffect, useRef, useState } from "react";
import { ApiError, getConversation, sendMessage } from "../../lib/api";
import type { Conversation, Session } from "../../lib/types";

/** Own history loading, stream cancellation, and idempotent failed-turn retries. */
export function useConversationStream({
  id,
  session,
  onExpired,
  initialMessage,
  onUpdated,
}: {
  id: string;
  session: Session;
  onExpired: () => void;
  initialMessage?: string;
  onUpdated?: (conversation: Conversation) => void;
}) {
  const [conversation, setConversation] = useState<Conversation>();
  const [historyAttempt, setHistoryAttempt] = useState(0);
  const [message, setMessage] = useState(initialMessage || "");
  const [draft, setDraft] = useState("");
  const [pendingMessage, setPendingMessage] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const controller = useRef<AbortController | null>(null);
  const retry = useRef<{ message: string; id: string } | null>(null);
  const followLatest = useRef(true);
  useEffect(() => {
    let active = true;
    getConversation(id)
      .then((value) => {
        if (active) {
          setConversation(value);
          onUpdated?.(value);
        }
      })
      .catch((error) => {
        if (!active) return;
        if (error instanceof ApiError && error.status === 401) onExpired();
        else
          setError(
            error instanceof Error
              ? error.message
              : "Could not open conversation.",
          );
      });
    return () => {
      active = false;
      controller.current?.abort();
    };
  }, [id, onExpired, onUpdated, historyAttempt]);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const text = message.trim();
    if (!text || busy) return;
    const requestId =
      retry.current?.message === text ? retry.current.id : crypto.randomUUID();
    retry.current = { message: text, id: requestId };
    const abort = new AbortController();
    controller.current = abort;
    followLatest.current = true;
    setBusy(true);
    setError("");
    setDraft("");
    setPendingMessage(text);
    setMessage("");
    setStatus("Starting response…");
    try {
      await sendMessage(
        id,
        text,
        requestId,
        session.csrf_token,
        (event) => {
          if (event.type === "status") {
            setStatus(event.text);
            setDraft("");
          }
          if (event.type === "delta") setDraft((value) => value + event.text);
          if (event.type === "complete") {
            setConversation(event.conversation);
            onUpdated?.(event.conversation);
            setMessage("");
            setDraft("");
            setPendingMessage("");
          }
        },
        abort.signal,
      );
      retry.current = null;
    } catch (error) {
      if (abort.signal.aborted) return;
      setMessage(text);
      if (error instanceof ApiError && error.status === 401) onExpired();
      else {
        setError(
          error instanceof Error
            ? error.message
            : "The response could not be completed.",
        );
        // Reload durable history so incomplete prose is never presented as a saved answer.
        try {
          setConversation(await getConversation(id));
        } catch {
          /* Keep the original error. */
        }
      }
    } finally {
      if (!abort.signal.aborted) {
        setBusy(false);
        setStatus("");
        setDraft("");
        setPendingMessage("");
      }
    }
  }
  return {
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
    retryHistory: () => {
      setError("");
      setHistoryAttempt((value) => value + 1);
    },
  };
}
