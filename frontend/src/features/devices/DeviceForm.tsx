import { DEVICE_CATEGORIES } from "../../lib/deviceConstants";
import { useState } from "react";
import type { FormEvent } from "react";
import type { Device, DeviceFields, UploadPolicy } from "../../lib/types";

import { DeviceIconPicker } from "./DeviceIconPicker";
import type { DeviceIconId } from "./deviceIcons";

const categories = DEVICE_CATEGORIES;
export function DeviceForm({
  device,
  policy,
  onSave,
  onCancel,
}: {
  device?: Device;
  policy: UploadPolicy;
  onSave: (
    values: DeviceFields,
    ownership: string,
    file?: File,
  ) => Promise<void>;
  onCancel: () => void;
}) {
  const [category, setCategory] = useState(device?.category || categories[0]);
  const [icon, setIcon] = useState<DeviceIconId | null>(device?.icon || null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const values = new FormData(event.currentTarget);
    const field = event.currentTarget.elements.namedItem("manual");
    const file =
      field instanceof HTMLInputElement ? field.files?.[0] : undefined;
    if (file?.size && file.size > policy.max_bytes) {
      setError(`Choose a PDF no larger than ${policy.max_bytes / 1048576} MB.`);
      return;
    }
    setPending(true);
    try {
      await onSave(
        {
          name: String(values.get("name")),
          category,
          icon,
          manufacturer: String(values.get("manufacturer")),
          model_number: String(values.get("model_number") || "") || null,
          notes: String(values.get("notes") || "") || null,
        },
        String(values.get("ownership") || device?.ownership || "household"),
        file?.size ? file : undefined,
      );
    } catch (error) {
      setError(
        error instanceof Error ? error.message : "Could not save the device.",
      );
    } finally {
      setPending(false);
    }
  }
  return (
    <section className="device-form" aria-labelledby="device-form-title">
      <h2 id="device-form-title">{device ? "Edit device" : "Add a device"}</h2>
      <form onSubmit={submit}>
        <label>
          Device name
          <input
            name="name"
            defaultValue={device?.name}
            required
            maxLength={120}
          />
        </label>
        <label>
          <span id="device-category-label">Category</span>
          <select
            aria-labelledby="device-category-label"
            name="category"
            value={category}
            onChange={(event) => setCategory(event.target.value)}
          >
            {categories.map((category) => (
              <option key={category}>{category}</option>
            ))}
          </select>
        </label>
        <DeviceIconPicker
          icon={icon}
          category={category}
          pending={pending}
          onChange={setIcon}
        />
        <div className="device-form-row">
          <label>
            Manufacturer
            <input
              name="manufacturer"
              defaultValue={device?.manufacturer}
              required
              maxLength={120}
            />
          </label>
          <label>
            Model number (optional)
            <input
              name="model_number"
              defaultValue={device?.model_number || ""}
              maxLength={120}
            />
          </label>
        </div>
        {device ? (
          <p className="device-ownership-note">
            Ownership:{" "}
            {device.ownership === "household" ? "Shared household" : "Personal"}
            . Ownership cannot be changed.
          </p>
        ) : (
          <label>
            <span id="device-ownership-label">Ownership</span>
            <select
              aria-labelledby="device-ownership-label"
              name="ownership"
              defaultValue="household"
            >
              <option value="household">Shared household</option>
              <option value="personal">Personal — only you</option>
            </select>
          </label>
        )}
        <label>
          Notes (optional)
          <textarea
            name="notes"
            defaultValue={device?.notes || ""}
            maxLength={4000}
            rows={3}
          />
        </label>
        {!device && (
          <div className="device-form-manual">
            <label>
              User manual PDF (optional)
              <input
                name="manual"
                type="file"
                accept=".pdf,application/pdf"
                aria-describedby="new-manual-help"
              />
            </label>
            <p className="field-help" id="new-manual-help">
              Text-containing PDFs, up to {policy.max_bytes / 1048576} MB. You
              can add a manual later.
            </p>
          </div>
        )}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <div className="actions device-form-actions">
          <button type="submit" disabled={pending}>
            {pending ? "Saving…" : "Save device"}
          </button>
          <button
            type="button"
            className="secondary"
            disabled={pending}
            onClick={onCancel}
          >
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}
