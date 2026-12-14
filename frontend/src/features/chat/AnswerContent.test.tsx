import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AnswerContent } from "./AnswerContent";

afterEach(cleanup);
it("renders semantic headings, steps, emphasis, nested lists, code and tables", () => {
  const { container } = render(
    <AnswerContent
      content={
        "## Enable child lock\n\nFollow **these steps** [S1].\n\n1. Open `Settings`.\n2. Choose **Safety**.\n   - Enter your PIN.\n\n| Setting | Result |\n| --- | --- |\n| Lock | Enabled |\n\n> Keep the PIN safe.\n\n```text\nMenu > Safety\n```"
      }
    />,
  );
  expect(
    screen.getByRole("heading", { name: "Enable child lock", level: 3 }),
  ).toBeInTheDocument();
  expect(container.querySelector("ol > li ul")).toBeInTheDocument();
  expect(container.querySelector("strong")).toHaveTextContent("these steps");
  expect(container.querySelector("code")).toHaveTextContent("Settings");
  expect(screen.getByRole("table")).toHaveTextContent("Enabled");
  expect(container.querySelector("blockquote")).toHaveTextContent(
    "Keep the PIN safe.",
  );
  expect(container.querySelector("pre code")).toHaveTextContent(
    "Menu > Safety",
  );
  expect(screen.getByText(/Follow/)).toHaveTextContent("[S1]");
});
it("ignores raw HTML and remote images and only makes HTTP(S) links clickable", () => {
  const { container } = render(
    <AnswerContent
      content={
        '<script>alert(1)</script>\n\n<img src="https://example.com/track" onerror="alert(1)">\n\n![Tracker](https://example.com/image.png)\n\n[Unsafe](javascript:alert%281%29) [Local file](file:///etc/passwd) [Relative](/api/auth/logout) [Manual](https://example.com/manual)'
      }
    />,
  );
  expect(container.querySelector("script, img, iframe")).toBeNull();
  expect(
    screen.queryByRole("link", { name: "Unsafe" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("link", { name: "Local file" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("link", { name: "Relative" }),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Manual" })).toHaveAttribute(
    "rel",
    "noopener noreferrer",
  );
  expect(screen.getByRole("link", { name: "Manual" })).toHaveAttribute(
    "target",
    "_blank",
  );
});
it("handles incomplete Markdown and reformats it as the draft grows", () => {
  const view = render(<AnswerContent content={"## Steps\n\n1. Open **Set"} />);
  expect(screen.getByRole("heading", { name: "Steps" })).toBeInTheDocument();
  view.rerender(
    <AnswerContent
      content={"## Steps\n\n1. Open **Settings**.\n2. Choose Safety."}
    />,
  );
  expect(view.container.querySelector("strong")).toHaveTextContent("Settings");
  expect(view.container.querySelectorAll("ol > li")).toHaveLength(2);
});

const citation = {
  label: "S1",
  chunk_id: "chunk",
  document_id: "doc",
  device_id: "device",
  device_name: "TV",
  filename: "tv.pdf",
  page_number: 7,
  available: true,
};
it("makes only supported prose citations interactive, leaving code and unknown markers literal", () => {
  const click = vi.fn();
  const { container } = render(
    <AnswerContent
      content={
        "Wear gloves.[S1] Then continue [S1][S9].\n\n`[S1]`\n\n```text\n[S1]\n```\n\n[Example [S1]](https://example.com)"
      }
      citations={[citation]}
      onCitationClick={click}
      sourceId={() => "source-one"}
    />,
  );
  const buttons = screen.getAllByRole("button", {
    name: "Source 1: TV, Page 7",
  });
  expect(buttons).toHaveLength(2);
  expect(buttons[0]).toHaveTextContent("1");
  expect(buttons[0]).toHaveAttribute("aria-controls", "source-one");
  fireEvent.click(buttons[0]);
  expect(click).toHaveBeenCalledWith("S1");
  expect(container.querySelector("code")).toHaveTextContent("[S1]");
  expect(container.querySelector("pre")).toHaveTextContent("[S1]");
  expect(
    screen.getByRole("link", { name: "Example [S1]" }),
  ).toBeInTheDocument();
  expect(screen.getByText(/Then continue/)).toHaveTextContent("[S9]");
});
it("keeps streaming markers literal until final source metadata is supplied", () => {
  const view = render(<AnswerContent content="Use gloves.[S1]" />);
  expect(screen.getByText("Use gloves.[S1]")).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  view.rerender(
    <AnswerContent
      content="Use gloves.[S1]"
      citations={[citation]}
      onCitationClick={vi.fn()}
    />,
  );
  expect(screen.getByRole("button", { name: /Source 1:/ })).toBeInTheDocument();
});

it("keeps adjacent references in one group and displays first-appearance numbers", () => {
  const { container } = render(
    <AnswerContent
      content="Use gloves.[S3] [S1][S2]. Repeat [S3]."
      citations={[
        citation,
        { ...citation, label: "S2" },
        { ...citation, label: "S3" },
      ]}
      onCitationClick={vi.fn()}
    />,
  );
  const groups = container.querySelectorAll(".citation-group");
  expect(groups).toHaveLength(2);
  expect(
    [...groups[0].querySelectorAll("button")].map(
      (button) => button.textContent,
    ),
  ).toEqual(["1", "2", "3"]);
  expect(groups[1]).toHaveTextContent("1");
});
