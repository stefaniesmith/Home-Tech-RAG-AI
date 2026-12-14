import { useState } from "react";
import { ManualSummary } from "./ManualSummary";
import { MANUAL_STATUS_LABELS as statuses } from "./manualStatus";
import { FileText } from "lucide-react";
import type { FormEvent } from "react";
import {
  cancelUpload,
  completeUpload,
  deleteManual,
  uploadManual,
} from "../../lib/api";
import type { Device, UploadPolicy } from "../../lib/types";

export function ManualPanel({
  device,
  csrf,
  policy,
  onChanged,
  onError,
  onStart,
}: {
  device: Device;
  csrf: string;
  policy: UploadPolicy;
  onChanged: () => Promise<void>;
  onError: (error: unknown) => void;
  onStart: () => void;
}) {
  const upload = device.upload;
  const [showUpload, setShowUpload] = useState(false);
  const [pending, setPending] = useState(false);
  const [progress, setProgress] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  async function run(action: () => Promise<unknown>) {
    onStart();
    setPending(true);
    try {
      await action();
    } catch (error) {
      onError(error);
    } finally {
      await onChanged();
      setPending(false);
      setProgress("");
    }
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const field = form.elements.namedItem("manual");
    const file =
      field instanceof HTMLInputElement ? field.files?.[0] : undefined;
    if (!file?.size) return;
    if (file.size > policy.max_bytes) {
      onError(
        new Error(
          `Choose a PDF no larger than ${policy.max_bytes / 1048576} MB.`,
        ),
      );
      return;
    }
    await run(() => uploadManual(device.id, file, csrf, setProgress));
    form.reset();
  }
  return (
    <section className="manual-panel" aria-labelledby="manual-title">
      <h3 id="manual-title">User manual</h3>
      {device.manual ? (
        <ManualSummary
          manual={device.manual}
          pending={pending}
          showUpload={showUpload}
          onToggleUpload={() => setShowUpload(!showUpload)}
          run={run}
          csrf={csrf}
        />
      ) : (
        <div className="manual-empty">
          <FileText size={24} strokeWidth={1.7} aria-hidden="true" />
          <div>
            <p>No manual added yet.</p>
            <p className="field-help">
              Add a manual to get instructions and troubleshooting help for this
              device.
            </p>
          </div>
        </div>
      )}
      {device.replacement && (
        <ManualSummary
          manual={device.replacement}
          replacement
          pending={pending}
          showUpload={showUpload}
          onToggleUpload={() => setShowUpload(!showUpload)}
          run={run}
          csrf={csrf}
        />
      )}
      {(device.manual?.processing_status === "awaiting_processing" ||
        device.replacement) && (
        <p className="field-help">
          The PDF is saved. It will be searchable after processing finishes.
          {device.replacement &&
            " Your current manual stays available until the replacement is ready."}
        </p>
      )}
      {upload && (
        <div className="notice">
          <p>
            {upload.filename}:{" "}
            {upload.processing_status === "failed"
              ? "Upload failed"
              : statuses[upload.processing_status]}
          </p>
          {upload.processing_error && (
            <p role="alert">{upload.processing_error}</p>
          )}
          <div className="actions">
            {upload.processing_status === "uploading" && (
              <button
                className="secondary"
                disabled={pending}
                onClick={() => run(() => completeUpload(upload.id, csrf))}
              >
                Finish upload
              </button>
            )}
            <button
              className="secondary"
              disabled={pending}
              onClick={() => run(() => cancelUpload(upload.id, csrf))}
            >
              {upload.processing_status === "failed"
                ? "Dismiss failed upload"
                : "Cancel upload"}
            </button>
          </div>
        </div>
      )}
      {(!device.manual || showUpload) && (
        <form
          id="manual-upload-form"
          className="manual-upload-form"
          onSubmit={submit}
        >
          <label>
            {device.manual ? "Choose a replacement PDF" : "Choose a manual PDF"}
            <input
              name="manual"
              type="file"
              accept=".pdf,application/pdf"
              required
              disabled={
                pending || device.upload?.processing_status === "uploading"
              }
            />
          </label>
          <p className="field-help">
            Text-containing PDFs, up to {policy.max_bytes / 1048576} MB and{" "}
            {policy.max_pages} pages. Scanned and password-protected PDFs are
            not supported.
          </p>
          <button
            disabled={
              pending || device.upload?.processing_status === "uploading"
            }
          >
            {pending
              ? "Please wait…"
              : device.manual
                ? "Upload replacement"
                : "Upload manual"}
          </button>
        </form>
      )}
      {progress && <p role="status">{progress}</p>}
      {(device.manual || device.upload) && (
        <div className="manual-delete-area">
          {confirmDelete ? (
            <>
              <p>
                Delete the manual and any pending upload? This does not delete
                the device.
              </p>
              <div className="actions">
                <button
                  className="danger"
                  disabled={pending}
                  onClick={() =>
                    run(async () => {
                      await deleteManual(device.id, csrf);
                      setConfirmDelete(false);
                    })
                  }
                >
                  Confirm delete manual
                </button>
                <button
                  className="secondary"
                  disabled={pending}
                  onClick={() => setConfirmDelete(false)}
                >
                  Keep manual
                </button>
              </div>
            </>
          ) : (
            <button
              className="text-button danger-text"
              disabled={pending}
              onClick={() => setConfirmDelete(true)}
            >
              Delete manual
            </button>
          )}
        </div>
      )}
    </section>
  );
}
