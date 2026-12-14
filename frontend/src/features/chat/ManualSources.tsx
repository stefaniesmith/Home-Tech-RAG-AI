import { downloadCitation } from "../../lib/api";
import type { Citation } from "../../lib/types";
import { groupCitations } from "./citationPresentation";

/** Group page references by manual, retaining one download action per document. */
export function ManualSources({
  orderedSources,
  numbers,
  sourceId,
  highlightedSource,
  onError,
}: {
  orderedSources: Citation[];
  numbers: Record<string, number>;
  sourceId: (label: string) => string;
  highlightedSource: string;
  onError: (message: string) => void;
}) {
  return (
    <div className="answer-sources">
      <p className="sources-heading">Sources</p>
      <ul className="citations" aria-label="Sources">
        {groupCitations(orderedSources).map((sources) => {
          const manual = sources[0];
          const downloadable = sources.find((source) => source.available);
          return (
            <li className="source-manual" key={manual.document_id}>
              <div className="source-details">
                <span className="source-title">{manual.device_name}</span>
                <span className="source-filename">{manual.filename}</span>
                <ul
                  className="source-pages"
                  aria-label={`${manual.device_name} page references`}
                >
                  {sources.map((source) => (
                    <li
                      key={source.label}
                      id={sourceId(source.label)}
                      tabIndex={-1}
                      aria-label={`Source ${numbers[source.label]}: ${source.device_name}, Page ${source.page_number}`}
                      className={
                        highlightedSource === sourceId(source.label)
                          ? "source-highlighted"
                          : undefined
                      }
                    >
                      <span className="source-label">
                        {numbers[source.label]}
                      </span>
                      <span>Page {source.page_number}</span>
                      {!source.available && (
                        <span className="field-help">
                          Source no longer available
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
                {downloadable && (
                  <button
                    className="text-button"
                    onClick={() =>
                      downloadCitation(downloadable).catch((error) =>
                        onError(
                          error instanceof Error
                            ? error.message
                            : "Source unavailable.",
                        ),
                      )
                    }
                  >
                    Download manual
                  </button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
