import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Citation } from "../../lib/types";
import { orderCitations } from "./citationPresentation";
import { remarkCitations } from "./remarkCitations";

/** One renderer for saved answers and the provisional streaming draft. */
export function AnswerContent({
  content,
  citations = [],
  onCitationClick,
  sourceId,
  citationNumbers,
}: {
  content: string;
  citations?: Citation[];
  onCitationClick?: (label: string) => void;
  sourceId?: (label: string) => string;
  citationNumbers?: Record<string, number>;
}) {
  const numbers =
    citationNumbers ||
    Object.fromEntries(
      orderCitations(content, citations).map((source, index) => [
        source.label,
        index + 1,
      ]),
    );
  const labels = citations.map((source) => source.label);
  const citationsForUrl = (url: string) => {
    if (!onCitationClick || !/^#citations-S[1-9]\d*(?:-S[1-9]\d*)*$/.test(url))
      return [];
    const targets = url.slice("#citations-".length).split("-");
    return targets.every((label) => labels.includes(label)) ? targets : [];
  };
  return (
    <div className="message-content answer-content">
      <Markdown
        remarkPlugins={[
          remarkGfm,
          [remarkCitations, { labels: onCitationClick ? labels : [] }],
        ]}
        skipHtml
        allowedElements={[
          "p",
          "br",
          "strong",
          "em",
          "del",
          "h1",
          "h2",
          "h3",
          "h4",
          "h5",
          "h6",
          "ul",
          "ol",
          "li",
          "blockquote",
          "pre",
          "code",
          "hr",
          "a",
          "table",
          "thead",
          "tbody",
          "tr",
          "th",
          "td",
        ]}
        urlTransform={(url) =>
          citationsForUrl(url).length || /^https?:\/\//i.test(url) ? url : ""
        }
        components={{
          h1: ({ children }) => <h3>{children}</h3>,
          h2: ({ children }) => <h3>{children}</h3>,
          h3: ({ children }) => <h4>{children}</h4>,
          h4: ({ children }) => <h4>{children}</h4>,
          h5: ({ children }) => <h4>{children}</h4>,
          h6: ({ children }) => <h4>{children}</h4>,
          a: ({ href, children }) => {
            const group = href ? citationsForUrl(href) : [];
            if (group.length) {
              return (
                <span className="citation-group">
                  {group.map((label, index) => {
                    const source = citations.find(
                      (item) => item.label === label,
                    )!;
                    return (
                      <button
                        key={`${label}-${index}`}
                        type="button"
                        className="citation-badge"
                        aria-label={`Source ${numbers[label]}: ${source.device_name}, Page ${source.page_number}`}
                        aria-controls={sourceId?.(label)}
                        title={`${source.device_name} · Page ${source.page_number}`}
                        onClick={() => onCitationClick?.(label)}
                      >
                        {numbers[label]}
                      </button>
                    );
                  })}
                </span>
              );
            }
            return href ? (
              <a href={href} target="_blank" rel="noopener noreferrer">
                {children}
              </a>
            ) : (
              <span>{children}</span>
            );
          },
          table: ({ children }) => (
            <div
              className="answer-table"
              tabIndex={0}
              role="region"
              aria-label="Answer table"
            >
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {content}
      </Markdown>
    </div>
  );
}
