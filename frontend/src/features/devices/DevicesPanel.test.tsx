import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as api from "../../lib/api";
import { DevicesPanel } from "./DevicesPanel";

vi.mock("../../lib/api", async (original) => ({
  ...(await original<typeof api>()),
  listDevices: vi.fn(),
  uploadPolicy: vi.fn(),
  getDevice: vi.fn(),
  createDevice: vi.fn(),
  editDevice: vi.fn(),
  deleteDevice: vi.fn(),
  uploadManual: vi.fn(),
  deleteManual: vi.fn(),
  retryProcessing: vi.fn(),
  downloadManual: vi.fn(),
}));
const session: api.Session = {
  user: {
    id: "u",
    name: "Alice",
    first_name: "Alice",
    last_name: "",
    email: "alice@example.com",
  },
  household: { id: "h", name: "My household", member_count: 1 },
  csrf_token: "csrf",
};
const device: api.Device = {
  id: "d",
  name: "Dishwasher",
  category: "Kitchen appliances",
  manufacturer: "Maker",
  model_number: null,
  notes: null,
  ownership: "household",
  manual: null,
  replacement: null,
  upload: null,
};
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.uploadPolicy).mockResolvedValue({
    max_bytes: 26214400,
    max_pages: 500,
  });
  vi.mocked(api.listDevices).mockResolvedValue([]);
  vi.mocked(api.getDevice).mockResolvedValue(device);
  vi.mocked(api.createDevice).mockResolvedValue(device);
  vi.mocked(api.editDevice).mockResolvedValue(device);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

it("adds a household device without requiring a manual", async () => {
  render(<DevicesPanel session={session} onExpired={vi.fn()} />);
  await screen.findByText(/No devices yet/);
  fireEvent.click(screen.getByRole("button", { name: "Add device" }));
  expect(screen.getByLabelText("Ownership")).toHaveValue("household");
  fireEvent.change(screen.getByLabelText("Device name"), {
    target: { value: "Dishwasher" },
  });
  fireEvent.change(screen.getByLabelText("Manufacturer"), {
    target: { value: "Maker" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save device" }));
  expect(
    await screen.findByRole("heading", { name: "Dishwasher" }),
  ).toBeInTheDocument();
  expect(api.createDevice).toHaveBeenCalledWith(
    expect.objectContaining({ ownership: "household", name: "Dishwasher" }),
    "csrf",
  );
  expect(api.uploadManual).not.toHaveBeenCalled();
});

it("keeps a saved device if its optional manual fails", async () => {
  vi.mocked(api.uploadManual).mockRejectedValue(
    new Error("PDF has no extractable text."),
  );
  render(<DevicesPanel session={session} onExpired={vi.fn()} />);
  await screen.findByText(/No devices yet/);
  fireEvent.click(screen.getByRole("button", { name: "Add device" }));
  fireEvent.change(screen.getByLabelText("Device name"), {
    target: { value: "Dishwasher" },
  });
  fireEvent.change(screen.getByLabelText("Manufacturer"), {
    target: { value: "Maker" },
  });
  fireEvent.change(screen.getByLabelText("User manual PDF (optional)"), {
    target: {
      files: [new File(["pdf"], "manual.pdf", { type: "application/pdf" })],
    },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save device" }));
  expect(
    await screen.findByText(/Device saved. PDF has no extractable text./),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("heading", { name: "Dishwasher" }),
  ).toBeInTheDocument();
  expect(api.createDevice).toHaveBeenCalledTimes(1);
});

it("editing does not offer or submit an ownership transfer", async () => {
  vi.mocked(api.listDevices).mockResolvedValue([device]);
  render(<DevicesPanel session={session} onExpired={vi.fn()} />);
  fireEvent.click(
    await screen.findByRole("button", { name: /Dishwasher Maker/ }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Edit device" }));
  expect(
    screen.queryByRole("combobox", { name: "Ownership" }),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Save device" }));
  await waitFor(() => expect(api.editDevice).toHaveBeenCalled());
  expect(api.editDevice).toHaveBeenCalledWith(
    "d",
    expect.not.objectContaining({ ownership: expect.anything() }),
    "csrf",
  );
});

it("shows a failed replacement while retaining the existing manual", async () => {
  const withManual: api.Device = {
    ...device,
    manual: {
      id: "m",
      filename: "existing.pdf",
      file_size: 500,
      page_count: 1,
      processing_status: "awaiting_processing",
      processing_error: null,
      created_at: "2026-12-02T00:00:00Z",
    },
  };
  vi.mocked(api.listDevices).mockResolvedValue([withManual]);
  vi.mocked(api.getDevice).mockResolvedValue(withManual);
  vi.mocked(api.uploadManual).mockRejectedValue(
    new Error("The file is not a readable PDF."),
  );
  render(<DevicesPanel session={session} onExpired={vi.fn()} />);
  fireEvent.click(
    await screen.findByRole("button", { name: /Dishwasher Maker/ }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Replace manual" }),
  );
  const fileInput = await screen.findByLabelText("Choose a replacement PDF");
  fireEvent.change(fileInput, {
    target: {
      files: [new File(["bad"], "bad.pdf", { type: "application/pdf" })],
    },
  });
  // JSDOM does not update native file validity when files are assigned by an event.
  fireEvent.submit(fileInput.closest("form")!);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "not a readable PDF",
  );
  expect(
    screen.getByRole("heading", { name: "existing.pdf" }),
  ).toBeInTheDocument();
  vi.mocked(api.uploadManual).mockResolvedValueOnce(withManual.manual!);
  fireEvent.submit(fileInput.closest("form")!);
  await waitFor(() =>
    expect(screen.queryByRole("alert")).not.toBeInTheDocument(),
  );
});

it("requires confirmation before deleting a device", async () => {
  vi.mocked(api.listDevices)
    .mockResolvedValueOnce([device])
    .mockResolvedValue([]);
  render(<DevicesPanel session={session} onExpired={vi.fn()} />);
  fireEvent.click(
    await screen.findByRole("button", { name: /Dishwasher Maker/ }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Delete device" }));
  expect(api.deleteDevice).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "Confirm delete device" }),
  );
  await screen.findByText(/No devices yet/);
  expect(api.deleteDevice).toHaveBeenCalledWith("d", "csrf");
});

it("retries a failed ingestion without uploading the PDF again", async () => {
  const failed: api.Device = {
    ...device,
    manual: {
      id: "m",
      filename: "manual.pdf",
      file_size: 500,
      page_count: 1,
      processing_status: "failed",
      processing_error: "Processing failed. Please retry.",
      created_at: "2026-12-02T00:00:00Z",
    },
  };
  vi.mocked(api.listDevices).mockResolvedValue([failed]);
  vi.mocked(api.getDevice).mockResolvedValue(failed);
  render(<DevicesPanel session={session} onExpired={vi.fn()} />);
  fireEvent.click(
    await screen.findByRole("button", { name: /Dishwasher Maker/ }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry processing" }),
  );
  await waitFor(() =>
    expect(api.retryProcessing).toHaveBeenCalledWith("m", "csrf"),
  );
  expect(api.uploadManual).not.toHaveBeenCalled();
});

it("refreshes processing status and stops polling when the manual is ready", async () => {
  const processing: api.Device = {
    ...device,
    manual: {
      id: "m",
      filename: "manual.pdf",
      file_size: 500,
      page_count: 1,
      processing_status: "processing",
      processing_error: null,
      created_at: "2026-12-02T00:00:00Z",
    },
  };
  vi.mocked(api.listDevices).mockResolvedValue([processing]);
  vi.mocked(api.getDevice).mockResolvedValue(processing);
  vi.useFakeTimers({ shouldAdvanceTime: true });
  render(<DevicesPanel session={session} onExpired={vi.fn()} />);
  fireEvent.click(
    await screen.findByRole("button", { name: /Dishwasher Maker/ }),
  );
  await screen.findByText(/Processing manual/);
  const ready: api.Device = {
    ...processing,
    manual: { ...processing.manual!, processing_status: "ready" },
  };
  vi.mocked(api.listDevices).mockResolvedValue([ready]);
  vi.mocked(api.getDevice).mockResolvedValue(ready);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(3000);
  });
  expect(screen.getByText(/Ready/)).toBeInTheDocument();
  const count = vi.mocked(api.listDevices).mock.calls.length;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(9000);
  });
  expect(api.listDevices).toHaveBeenCalledTimes(count);
});

const readyDevice: api.Device = {
  ...device,
  icon: "refrigerator",
  model_number: "MODEL-1",
  manual: {
    id: "ready",
    filename: "device-manual.pdf",
    file_size: 1048576,
    page_count: 22,
    processing_status: "ready",
    processing_error: null,
    created_at: "2026-12-02T00:00:00Z",
  },
};
it("shows device identity and keeps Ask as the main device action", async () => {
  vi.mocked(api.listDevices).mockResolvedValue([readyDevice]);
  vi.mocked(api.getDevice).mockResolvedValue(readyDevice);
  const ask = vi.fn();
  render(<DevicesPanel session={session} onExpired={vi.fn()} onAsk={ask} />);
  fireEvent.click(
    await screen.findByRole("button", { name: /Dishwasher Maker/ }),
  );
  expect(
    await screen.findByRole("heading", { name: "Dishwasher" }),
  ).toBeInTheDocument();
  expect(screen.getByText("Maker · MODEL-1")).toBeInTheDocument();
  expect(
    document.querySelector(".device-overview .lucide-refrigerator"),
  ).toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Ask about this device" }),
  );
  expect(ask).toHaveBeenCalledWith("d");
  expect(screen.getByText("22 pages · 1.0 MB")).toBeInTheDocument();
});
it("reveals replacement controls on demand and retains download and manual-delete confirmation", async () => {
  vi.mocked(api.listDevices).mockResolvedValue([readyDevice]);
  vi.mocked(api.getDevice).mockResolvedValue(readyDevice);
  vi.mocked(api.downloadManual).mockResolvedValue(undefined);
  render(<DevicesPanel session={session} onExpired={vi.fn()} />);
  fireEvent.click(
    await screen.findByRole("button", { name: /Dishwasher Maker/ }),
  );
  const replace = await screen.findByRole("button", { name: "Replace manual" });
  expect(replace).toHaveAttribute("aria-expanded", "false");
  expect(
    screen.queryByLabelText("Choose a replacement PDF"),
  ).not.toBeInTheDocument();
  fireEvent.click(replace);
  expect(screen.getByLabelText("Choose a replacement PDF")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Cancel replacement" }));
  expect(
    screen.queryByLabelText("Choose a replacement PDF"),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Download manual" }));
  await waitFor(() =>
    expect(api.downloadManual).toHaveBeenCalledWith(readyDevice.manual),
  );
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Delete manual" })).toBeEnabled(),
  );
  fireEvent.click(screen.getByRole("button", { name: "Delete manual" }));
  expect(api.deleteManual).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Keep manual" }));
  expect(api.deleteManual).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Delete manual" }));
  fireEvent.click(
    screen.getByRole("button", { name: "Confirm delete manual" }),
  );
  await waitFor(() =>
    expect(api.deleteManual).toHaveBeenCalledWith("d", "csrf"),
  );
});
