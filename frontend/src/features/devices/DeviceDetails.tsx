import type { Session, Device, UploadPolicy } from "../../lib/types";
import type { DeviceController } from "./useDevicesController";
import { DeviceIcon } from "./DeviceIcon";
import { ManualPanel } from "./ManualPanel";

/** Render details without owning request, routing, or deletion state. */
export function DeviceDetails({
  selected,
  policy,
  session,
  onAsk,
  controller,
}: {
  selected: Device;
  policy: UploadPolicy;
  session: Session;
  onAsk?: (id: string) => void;
  controller: DeviceController;
}) {
  const {
    busyMessage,
    confirmDelete,
    deleting,
    backToList,
    beginEdit,
    refresh,
    report,
    clearFeedback,
    remove,
    keepDevice,
    requestDelete,
  } = controller;
  return (
    <article className="device-details">
      <button className="text-button" onClick={backToList}>
        Back to devices
      </button>
      <header className="device-overview">
        <span className="home-device-icon device-overview-icon">
          <DeviceIcon icon={selected.icon} category={selected.category} />
        </span>
        <div className="device-overview-info">
          <h3>{selected.name}</h3>
          <p className="device-model">
            {[selected.manufacturer, selected.model_number]
              .filter(Boolean)
              .join(" · ")}
          </p>
          <p className="device-context">
            <span>{selected.category}</span>
            <span className="device-sharing">
              {selected.ownership === "household"
                ? "Shared household"
                : "Personal — only you"}
            </span>
          </p>
        </div>
      </header>
      <div className="device-detail-actions">
        {onAsk && (
          <button disabled={!!busyMessage} onClick={() => onAsk(selected.id)}>
            Ask about this device
          </button>
        )}
        <button
          className="text-button"
          disabled={!!busyMessage}
          onClick={beginEdit}
        >
          Edit device
        </button>
      </div>
      {selected.notes && (
        <section className="device-notes" aria-label="Device notes">
          <h4>Notes</h4>
          <p className="notes">{selected.notes}</p>
        </section>
      )}
      {!busyMessage && (
        <ManualPanel
          key={selected.id}
          device={selected}
          csrf={session.csrf_token}
          policy={policy}
          onChanged={refresh}
          onError={report}
          onStart={clearFeedback}
        />
      )}
      <div className="delete-area">
        {confirmDelete ? (
          <>
            <p>
              Delete {selected.name} and its manual? This removes it for
              everyone who can access it. Conversation history is preserved.
            </p>
            <div className="actions">
              <button className="danger" disabled={deleting} onClick={remove}>
                {deleting ? "Deleting…" : "Confirm delete device"}
              </button>
              <button
                className="secondary"
                disabled={deleting}
                onClick={keepDevice}
              >
                Keep device
              </button>
            </div>
          </>
        ) : (
          <button className="text-button danger-text" onClick={requestDelete}>
            Delete device
          </button>
        )}
      </div>
    </article>
  );
}
