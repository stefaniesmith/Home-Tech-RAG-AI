import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { DeviceForm } from "./DeviceForm";
import { resolveDeviceIcon } from "./deviceIcons";
import type { Device } from "../../lib/api";

afterEach(cleanup);
const policy = { max_bytes: 26214400, max_pages: 500 };
function openPicker() {
  fireEvent.click(screen.getByRole("button", { name: /^Icon / }));
}
it("follows the category until an icon is explicitly selected and can return to automatic", async () => {
  const save = vi.fn().mockResolvedValue(undefined);
  render(<DeviceForm policy={policy} onSave={save} onCancel={vi.fn()} />);
  expect(
    screen.getByRole("button", { name: /Icon Microwave \(category default\)/ }),
  ).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Category"), {
    target: { value: "Laundry appliances" },
  });
  expect(
    screen.getByRole("button", {
      name: /Icon Washing machine \(category default\)/,
    }),
  ).toBeInTheDocument();
  openPicker();
  fireEvent.click(screen.getByRole("radio", { name: "Refrigerator" }));
  fireEvent.change(screen.getByLabelText("Category"), {
    target: { value: "Home electronics" },
  });
  expect(
    screen.getByRole("button", { name: "Icon Refrigerator" }),
  ).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Device name"), {
    target: { value: "Fridge" },
  });
  fireEvent.change(screen.getByLabelText("Manufacturer"), {
    target: { value: "Maker" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save device" }));
  await waitFor(() =>
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({ icon: "refrigerator" }),
      "household",
      undefined,
    ),
  );
  fireEvent.click(
    screen.getByRole("radio", { name: "Automatic (category default)" }),
  );
  expect(
    screen.getByRole("button", { name: /Icon TV \(category default\)/ }),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Save device" }));
  await waitFor(() =>
    expect(save).toHaveBeenLastCalledWith(
      expect.objectContaining({ icon: null }),
      "household",
      undefined,
    ),
  );
});
it("preserves a saved choice when editing and closes the picker with Escape", async () => {
  const save = vi.fn().mockResolvedValue(undefined);
  const device: Device = {
    id: "d",
    name: "TV",
    category: "Home electronics",
    manufacturer: "Maker",
    model_number: null,
    notes: null,
    ownership: "personal",
    manual: null,
    replacement: null,
    upload: null,
    icon: "router",
  };
  render(
    <DeviceForm
      device={device}
      policy={policy}
      onSave={save}
      onCancel={vi.fn()}
    />,
  );
  openPicker();
  expect(screen.getByRole("radio", { name: "Router" })).toBeChecked();
  fireEvent.keyDown(screen.getByRole("radio", { name: "Router" }), {
    key: "Escape",
  });
  expect(
    screen.queryByRole("group", { name: "Choose an icon" }),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Icon Router" })).toHaveFocus();
  fireEvent.click(screen.getByRole("button", { name: "Save device" }));
  await waitFor(() =>
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({ icon: "router" }),
      "personal",
      undefined,
    ),
  );
});
it("resolves legacy and unknown icons safely for every category", () => {
  for (const [category, expected] of [
    ["Kitchen appliances", "microwave"],
    ["Laundry appliances", "washing-machine"],
    ["Home electronics", "tv-minimal"],
    ["Heating and cooling", "air-vent"],
    ["Other", "plug"],
  ]) {
    expect(resolveDeviceIcon(null, category)).toBe(expected);
    expect(resolveDeviceIcon("unknown-future-icon", category)).toBe(expected);
  }
  expect(resolveDeviceIcon("toString", "Other")).toBe("plug");
});
