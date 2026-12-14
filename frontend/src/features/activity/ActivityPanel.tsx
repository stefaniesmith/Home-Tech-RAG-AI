import { ChevronRight, MessageSquare } from "lucide-react";
import type { ConversationSummary, Device } from "../../lib/types";
import { DeviceIcon } from "../devices/DeviceIcon";
import { groupActivity } from "./activityDates";

export function ActivityPanel({
  conversations,
  devices,
  loading,
  error,
  onRetry,
  onNew,
  onNavigate,
}: {
  conversations: ConversationSummary[];
  devices: Device[];
  loading: boolean;
  error: string;
  onRetry: () => void;
  onNew: () => void;
  onNavigate: (path: string) => void;
}) {
  const devicesById = new Map(devices.map((device) => [device.id, device]));
  const groups = groupActivity(conversations);
  return (
    <section className="activity-panel" aria-labelledby="activity-title">
      <div className="activity-heading">
        <div>
          <h2 id="activity-title">Your conversations</h2>
          <p>Pick up where you left off.</p>
        </div>
        {!!conversations.length && (
          <button onClick={onNew}>New conversation</button>
        )}
      </div>
      {loading && (
        <p className="activity-feedback" role="status">
          Loading conversations…
        </p>
      )}
      {error && (
        <div className="activity-feedback" role="alert">
          <p>{error}</p>
          <button className="text-button" onClick={onRetry} disabled={loading}>
            Try again
          </button>
        </div>
      )}
      {!conversations.length && !loading && !error && (
        <div className="activity-empty">
          <span className="home-device-icon">
            <MessageSquare size={24} strokeWidth={1.7} aria-hidden="true" />
          </span>
          <h3>No conversations yet</h3>
          <p>
            Ask a question about your devices. Your conversations will appear
            here.
          </p>
          <button onClick={onNew}>New conversation</button>
        </div>
      )}
      {groups.map(({ label, conversations: rows }) => (
        <section className="activity-group" key={label} aria-label={label}>
          <h3>{label}</h3>
          <ul>
            {rows.map((row) => {
              const device = row.device_id
                ? devicesById.get(row.device_id)
                : undefined;
              const date = new Date(row.updated_at);
              const validDate = Number.isFinite(date.getTime());
              const dateLabel = !validDate
                ? "Date unavailable"
                : label === "Today"
                  ? date.toLocaleTimeString(undefined, {
                      hour: "numeric",
                      minute: "2-digit",
                    })
                  : date.toLocaleDateString(undefined, {
                      month: "short",
                      day: "numeric",
                      ...(date.getFullYear() !== new Date().getFullYear()
                        ? { year: "numeric" }
                        : {}),
                    });
              return (
                <li key={row.id}>
                  <a
                    className="activity-conversation"
                    href={`/conversations/${row.id}`}
                    onClick={(event) => {
                      if (
                        event.metaKey ||
                        event.ctrlKey ||
                        event.shiftKey ||
                        event.altKey
                      )
                        return;
                      event.preventDefault();
                      onNavigate(`/conversations/${row.id}`);
                    }}
                  >
                    <span className="home-device-icon">
                      {device ? (
                        <DeviceIcon
                          icon={device.icon}
                          category={device.category}
                        />
                      ) : (
                        <MessageSquare
                          size={20}
                          strokeWidth={1.7}
                          aria-hidden="true"
                        />
                      )}
                    </span>
                    <span className="activity-row-main">
                      <span className="activity-row-title">
                        {row.title || "New conversation"}
                      </span>
                      <span className="activity-row-context">
                        {device?.name ||
                          (row.device_id
                            ? "Device conversation"
                            : "General conversation")}
                      </span>
                    </span>
                    <time
                      dateTime={validDate ? row.updated_at : undefined}
                      title={validDate ? date.toLocaleString() : undefined}
                    >
                      {dateLabel}
                    </time>
                    <ChevronRight
                      className="activity-chevron"
                      size={16}
                      strokeWidth={1.7}
                      aria-hidden="true"
                    />
                  </a>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </section>
  );
}
