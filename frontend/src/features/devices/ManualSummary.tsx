import { FileText } from "lucide-react";
import type { Manual } from "../../lib/types";
import { downloadManual, retryProcessing } from "../../lib/api";
import { MANUAL_STATUS_LABELS as statuses } from "./manualStatus";

/** Present a current or replacement manual with its processing and file actions. */
export function ManualSummary({
  manual,
  replacement = false,
  pending,
  showUpload,
  onToggleUpload,
  run,
  csrf,
}: {
  manual: Manual;
  replacement?: boolean;
  pending: boolean;
  showUpload: boolean;
  onToggleUpload: () => void;
  run: (action: () => Promise<unknown>) => Promise<void>;
  csrf: string;
}) {
  return (
    <div key={manual.id} className="manual-summary">
      <div className="manual-file-heading">
        <span className="home-device-icon">
          <FileText size={22} strokeWidth={1.7} aria-hidden="true" />
        </span>
        <div className="manual-file-info">
          <h4>{replacement ? "Replacement manual" : manual.filename}</h4>
          {replacement && <p className="manual-filename">{manual.filename}</p>}
          <p className="manual-file-meta">
            {manual.page_count
              ? `${manual.page_count} ${manual.page_count === 1 ? "page" : "pages"} · `
              : ""}
            {manual.file_size >= 1048576
              ? `${(manual.file_size / 1048576).toFixed(1)} MB`
              : `${Math.max(1, Math.round(manual.file_size / 1024))} KB`}
          </p>
        </div>
        <span className={`manual-status ${manual.processing_status}`}>
          {statuses[manual.processing_status]}
        </span>
      </div>
      {manual.processing_error && (
        <p role="alert" className="error">
          {manual.processing_error}
        </p>
      )}
      <div className="manual-file-actions">
        <button
          className="text-button"
          disabled={pending}
          onClick={() => run(() => downloadManual(manual))}
        >
          Download {replacement ? "replacement" : "manual"}
        </button>
        {manual.processing_status === "failed" && (
          <button
            className="secondary"
            disabled={pending}
            onClick={() => run(() => retryProcessing(manual.id, csrf))}
          >
            Retry processing
          </button>
        )}
        {!replacement && (
          <button
            className="text-button"
            disabled={pending}
            aria-expanded={showUpload}
            aria-controls="manual-upload-form"
            onClick={onToggleUpload}
          >
            {showUpload ? "Cancel replacement" : "Replace manual"}
          </button>
        )}
      </div>
    </div>
  );
}
