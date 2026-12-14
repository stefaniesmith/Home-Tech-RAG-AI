import type { ChatMessage } from "../../lib/types";
import { AnswerContent } from "./AnswerContent";
import { ManualSources } from "./ManualSources";
import { orderCitations } from "./citationPresentation";

/** Render saved user text or a supported answer with its page references. */
export function ConversationMessage({
  item,
  sourceId,
  showSource,
  highlightedSource,
  onError,
}: {
  item: ChatMessage;
  sourceId: (messageId: string, label: string) => string;
  showSource: (messageId: string, label: string) => void;
  highlightedSource: string;
  onError: (message: string) => void;
}) {
  const orderedSources = orderCitations(item.content, item.citations);
  const numbers = Object.fromEntries(
    orderedSources.map((source, index) => [source.label, index + 1]),
  );
  return (
    <article
      className={`chat-message ${item.role}`}
      aria-label={item.role === "user" ? "Your message" : "Assistant response"}
    >
      <p className="message-author">
        {item.role === "user" ? "You" : "Home Tech Help"}
      </p>
      {item.role === "assistant" ? (
        <AnswerContent
          content={item.content}
          citations={orderedSources}
          citationNumbers={numbers}
          sourceId={(label) => sourceId(item.id, label)}
          onCitationClick={(label) => showSource(item.id, label)}
        />
      ) : (
        <div className="message-content">{item.content}</div>
      )}
      {!!item.citations.length && (
        <ManualSources
          orderedSources={orderedSources}
          numbers={numbers}
          sourceId={(label) => sourceId(item.id, label)}
          highlightedSource={highlightedSource}
          onError={onError}
        />
      )}
    </article>
  );
}
