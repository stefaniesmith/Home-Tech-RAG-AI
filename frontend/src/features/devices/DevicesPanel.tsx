import type { Session } from "../../lib/types";
import { DeviceForm } from "./DeviceForm";
import { DeviceIcon } from "./DeviceIcon";
import { DeviceDetails } from "./DeviceDetails";
import { useDevicesController } from "./useDevicesController";

export function DevicesPanel({
  session,
  onExpired,
  onAsk,
  route,
  onNavigate,
}: {
  session: Session;
  onExpired: () => void;
  onAsk?: (deviceId: string) => void;
  route?: string;
  onNavigate?: (path: string) => void;
}) {
  const controller = useDevicesController({
    session,
    onExpired,
    route,
    onNavigate,
  });
  const {
    devices,
    policy,
    selected,
    view,
    loading,
    error,
    notice,
    busyMessage,
    open,
    save,
    beginAdd,
    retryLoad,
    cancelForm,
  } = controller;
  return (
    <section className="devices-section" aria-labelledby="devices-title">
      <div
        className={`section-heading${view !== "list" ? " visually-hidden" : ""}`}
      >
        <h2 id="devices-title">Your devices</h2>
        {view === "list" && (
          <button disabled={!policy || loading} onClick={beginAdd}>
            Add device
          </button>
        )}
      </div>
      {error && (
        <p className="error" role="alert">
          {error}{" "}
          <button className="text-button" onClick={retryLoad}>
            Try again
          </button>
        </p>
      )}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      {busyMessage && <p role="status">{busyMessage}</p>}
      {loading ? (
        <p role="status">Loading devices…</p>
      ) : (
        policy && (
          <>
            {view === "list" &&
              (devices.length ? (
                <ul className="device-grid">
                  {devices.map((device) => (
                    <li key={device.id}>
                      <button
                        className="device-card"
                        onClick={() => open(device.id)}
                      >
                        <span className="device-list-title">
                          <span className="home-device-icon">
                            <DeviceIcon
                              icon={device.icon}
                              category={device.category}
                            />
                          </span>
                          <span className="device-name">{device.name}</span>
                        </span>
                        <span>
                          {device.manufacturer}
                          {device.model_number
                            ? ` · ${device.model_number}`
                            : ""}
                        </span>
                        <span className="ownership-label">
                          {device.ownership === "household"
                            ? "Shared household"
                            : "Personal — only you"}
                        </span>
                        <span className="field-help">
                          {device.manual
                            ? device.manual.processing_status === "ready"
                              ? "Manual ready"
                              : device.manual.processing_status === "failed"
                                ? "Manual processing failed"
                                : device.manual.processing_status ===
                                    "processing"
                                  ? "Processing manual"
                                  : "Manual awaiting processing"
                            : "No manual"}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p>
                  No devices yet. Add a household or personal device, with or
                  without a manual.
                </p>
              ))}
            {(view === "new" || (view === "edit" && selected)) && (
              <DeviceForm
                key={view + selected?.id}
                device={view === "edit" && selected ? selected : undefined}
                policy={policy}
                onSave={save}
                onCancel={cancelForm}
              />
            )}
            {view === "details" && selected && (
              <DeviceDetails
                selected={selected}
                policy={policy}
                session={session}
                onAsk={onAsk}
                controller={controller}
              />
            )}
          </>
        )
      )}
    </section>
  );
}
