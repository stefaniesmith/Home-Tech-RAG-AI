import { useRef, useState } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Device } from "../../lib/api";
import { HomePanel } from "./HomePanel";

const manual = {
  id: "manual",
  filename: "tv.pdf",
  file_size: 1000,
  page_count: 5,
  processing_status: "ready" as const,
  processing_error: null,
  created_at: "2026-12-04T00:00:00Z",
};
const tv: Device = {
  id: "tv",
  name: "TV",
  manufacturer: "Samsung",
  model_number: "TV-1",
  category: "Home electronics",
  ownership: "household",
  notes: null,
  manual,
  replacement: {
    ...manual,
    id: "replacement",
    processing_status: "processing",
  },
  upload: null,
};
const microwave: Device = {
  ...tv,
  id: "microwave",
  name: "Microwave",
  category: "Kitchen appliances",
  ownership: "personal",
  manual: null,
  replacement: null,
};
afterEach(cleanup);
function Harness({
  devices = [tv, microwave],
  state = "ready",
  onStart = vi.fn(),
  onNavigate = vi.fn(),
}: {
  devices?: Device[];
  state?: "loading" | "ready" | "failed";
  onStart?: ReturnType<typeof vi.fn>;
  onNavigate?: ReturnType<typeof vi.fn>;
}) {
  const [question, setQuestion] = useState("");
  const [selected, setSelected] = useState("");
  const questionRef = useRef<HTMLTextAreaElement>(null);
  return (
    <HomePanel
      devices={devices}
      devicesState={state}
      question={question}
      selected={selected}
      busy={false}
      questionRef={questionRef}
      onQuestionChange={setQuestion}
      onSelectedChange={setSelected}
      onStart={onStart}
      onNavigate={onNavigate}
    />
  );
}
it("waits for submission and starts with the selected device and question", () => {
  const start = vi.fn();
  render(<Harness onStart={start} />);
  fireEvent.change(screen.getByLabelText("Your question"), {
    target: { value: "How do I enable child lock?" },
  });
  fireEvent.change(screen.getByLabelText("Device (optional)"), {
    target: { value: "tv" },
  });
  expect(start).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Ask a question" }));
  expect(start).toHaveBeenCalledExactlyOnceWith(
    "tv",
    "How do I enable child lock?",
  );
});
it("shows active manual readiness while a replacement processes and links to details", () => {
  const navigate = vi.fn();
  render(<Harness onNavigate={navigate} />);
  const shared = screen.getByRole("link", { name: /TV Samsung/ });
  expect(within(shared).getByText("Manual ready")).toBeInTheDocument();
  const personal = screen.getByRole("link", { name: /Microwave Personal/ });
  expect(within(personal).getByText("No manual added")).toBeInTheDocument();
  fireEvent.click(shared);
  expect(navigate).toHaveBeenCalledWith("/devices/tv");
});
it("offers first-device creation only after an empty list loads", () => {
  const navigate = vi.fn();
  const view = render(
    <Harness devices={[]} state="loading" onNavigate={navigate} />,
  );
  expect(screen.getByRole("status")).toHaveTextContent("Loading devices");
  expect(
    screen.queryByRole("link", { name: /Add a device/ }),
  ).not.toBeInTheDocument();
  view.rerender(<Harness devices={[]} state="ready" onNavigate={navigate} />);
  fireEvent.click(screen.getByRole("link", { name: /Add a device/ }));
  expect(navigate).toHaveBeenCalledWith("/devices/new");
});
