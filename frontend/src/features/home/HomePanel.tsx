import { useLayoutEffect } from "react";
import type { RefObject } from "react";
import type { Device } from "../../lib/types";
import { DeviceIcon } from "../devices/DeviceIcon";

function manualStatus(device: Device) {
  const status = device.manual?.processing_status;
  if (status === "ready") return { label: "Manual ready", tone: "ready" };
  if (status === "processing")
    return { label: "Processing manual", tone: "pending" };
  if (status === "awaiting_processing")
    return { label: "Awaiting processing", tone: "pending" };
  if (status === "failed")
    return { label: "Processing failed", tone: "failed" };
  if (device.upload?.processing_status === "uploading")
    return { label: "Upload in progress", tone: "pending" };
  if (device.upload?.processing_status === "failed")
    return { label: "Upload failed", tone: "failed" };
  return { label: "No manual added", tone: "empty" };
}

export function HomePanel({
  devices,
  devicesState,
  question,
  selected,
  busy,
  questionRef,
  onQuestionChange,
  onSelectedChange,
  onStart,
  onNavigate,
}: {
  devices: Device[];
  devicesState: "loading" | "ready" | "failed";
  question: string;
  selected: string;
  busy: boolean;
  questionRef: RefObject<HTMLTextAreaElement | null>;
  onQuestionChange: (value: string) => void;
  onSelectedChange: (value: string) => void;
  onStart: (deviceId?: string, question?: string) => void;
  onNavigate: (path: string) => void;
}) {
  useLayoutEffect(() => {
    const field = questionRef.current;
    if (!field) return;
    const resize = () => {
      field.style.height = "auto";
      field.style.height = `${Math.min(field.scrollHeight, 144)}px`;
      field.style.overflowY = field.scrollHeight > 144 ? "auto" : "hidden";
    };
    resize();
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, [question, questionRef]);

  function follow(event: React.MouseEvent<HTMLAnchorElement>, path: string) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
      return;
    event.preventDefault();
    onNavigate(path);
  }
  return (
    <div className="home-panel">
      <section className="home-start" aria-labelledby="home-question-title">
        <h2 id="home-question-title">What can I help you with?</h2>
        <p>Get answers and troubleshooting help from your device manuals.</p>
        <form
          className="home-question-form"
          aria-busy={busy}
          onSubmit={(event) => {
            event.preventDefault();
            if (!busy && question.trim())
              onStart(selected || undefined, question.trim());
          }}
        >
          <div className="home-question-entry">
            <label className="visually-hidden" htmlFor="home-question">
              Your question
            </label>
            <textarea
              id="home-question"
              ref={questionRef}
              value={question}
              onChange={(event) => onQuestionChange(event.target.value)}
              rows={1}
              maxLength={8000}
              required
              disabled={busy}
              placeholder="Ask about your device…"
            />
            <button
              type="submit"
              disabled={busy || !question.trim()}
              aria-label={busy ? "Opening…" : "Ask a question"}
              title="Ask a question"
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
          </div>
          <div className="home-device-picker">
            <label htmlFor="question-device">Device (optional)</label>
            <select
              id="question-device"
              value={selected}
              onChange={(event) => onSelectedChange(event.target.value)}
              disabled={busy}
            >
              <option value="">Any device</option>
              {devices.map((device) => (
                <option key={device.id} value={device.id}>
                  {device.name}
                </option>
              ))}
            </select>
          </div>
        </form>
      </section>
      <section className="home-devices" aria-labelledby="home-devices-title">
        <div className="section-heading">
          <h2 id="home-devices-title">Your devices</h2>
          <a href="/devices" onClick={(event) => follow(event, "/devices")}>
            View all devices <span aria-hidden="true">→</span>
          </a>
        </div>
        {devicesState === "loading" ? (
          <p className="home-devices-note" role="status">
            Loading devices…
          </p>
        ) : devicesState === "failed" ? (
          <p className="home-devices-note">
            Your devices could not be loaded.{" "}
            <a href="/devices" onClick={(event) => follow(event, "/devices")}>
              Open Devices
            </a>{" "}
            to try again.
          </p>
        ) : devices.length ? (
          <ul className="home-device-grid">
            {devices.slice(0, 4).map((device) => {
              const status = manualStatus(device);
              return (
                <li key={device.id}>
                  <a
                    className="home-device-card"
                    href={`/devices/${device.id}`}
                    onClick={(event) => follow(event, `/devices/${device.id}`)}
                  >
                    <span className="home-device-icon">
                      <DeviceIcon
                        icon={device.icon}
                        category={device.category}
                      />
                    </span>
                    <div className="home-device-details">
                      <div className="home-device-name">
                        <h3>{device.name}</h3>
                        {device.ownership === "personal" && (
                          <span>Personal</span>
                        )}
                      </div>
                      <p className="home-device-model">
                        {[device.manufacturer, device.model_number]
                          .filter(Boolean)
                          .join(" · ")}
                      </p>
                      <p className={`home-manual-state ${status.tone}`}>
                        {status.label}
                      </p>
                    </div>
                    <svg
                      className="home-device-chevron"
                      width="16"
                      height="16"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.7"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <path d="m9 5 7 7-7 7" />
                    </svg>
                  </a>
                </li>
              );
            })}
          </ul>
        ) : (
          <div className="home-devices-empty">
            <span className="home-device-icon">
              <DeviceIcon />
            </span>
            <div>
              <h3>Add your first device</h3>
              <p>Add a device and its manual to get started.</p>
              <a
                href="/devices/new"
                onClick={(event) => follow(event, "/devices/new")}
              >
                Add a device <span aria-hidden="true">→</span>
              </a>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
