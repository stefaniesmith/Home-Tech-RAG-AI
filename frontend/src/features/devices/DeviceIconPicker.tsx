import { useState } from "react";
import type { DeviceIconId } from "../../lib/types";
import { DEVICE_ICON_IDS } from "../../lib/deviceConstants";
import { deviceIcons, resolveDeviceIcon } from "./deviceIcons";
import { DeviceIcon } from "./DeviceIcon";

/** Keep automatic category defaults separate from an explicitly selected icon. */
export function DeviceIconPicker({
  icon,
  category,
  pending,
  onChange,
}: {
  icon: DeviceIconId | null;
  category: string;
  pending: boolean;
  onChange: (icon: DeviceIconId | null) => void;
}) {
  const [iconsOpen, setIconsOpen] = useState(false);
  const selectedIcon = resolveDeviceIcon(icon, category);
  return (
    <div className="device-icon-picker">
      <span id="device-icon-label">Icon</span>
      <button
        type="button"
        className="secondary device-icon-trigger"
        aria-labelledby="device-icon-label device-icon-choice"
        aria-expanded={iconsOpen}
        aria-controls="device-icon-options"
        disabled={pending}
        onClick={() => setIconsOpen(!iconsOpen)}
      >
        <span className="home-device-icon">
          <DeviceIcon icon={icon} category={category} />
        </span>
        <span id="device-icon-choice">
          {deviceIcons[selectedIcon].label}
          {!icon && " (category default)"}
        </span>
        <span aria-hidden="true">{iconsOpen ? "−" : "+"}</span>
      </button>
      {iconsOpen && (
        <fieldset
          id="device-icon-options"
          className="device-icon-options"
          disabled={pending}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              setIconsOpen(false);
              document
                .querySelector<HTMLButtonElement>(".device-icon-trigger")
                ?.focus();
            }
          }}
        >
          <legend>Choose an icon</legend>
          <label className="device-icon-auto">
            <input
              type="radio"
              name="device-icon"
              checked={icon === null}
              onChange={() => onChange(null)}
            />
            Automatic (category default)
          </label>
          <div className="device-icon-grid">
            {DEVICE_ICON_IDS.map((id) => (
              <label
                key={id}
                className={`device-icon-option${icon === id ? " selected" : ""}`}
              >
                <input
                  type="radio"
                  name="device-icon"
                  checked={icon === id}
                  onChange={() => onChange(id)}
                />
                <DeviceIcon icon={id} />
                <span>{deviceIcons[id].label}</span>
              </label>
            ))}
          </div>
        </fieldset>
      )}
    </div>
  );
}
