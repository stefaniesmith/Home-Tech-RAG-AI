import { expect, it } from "vitest";
import type { Citation } from "../../lib/api";
import { groupCitations, orderCitations } from "./citationPresentation";
const source = (label: string, document_id = "tv"): Citation => ({
  label,
  document_id,
  chunk_id: label,
  device_id: "d",
  device_name: "TV",
  filename: "manual.pdf",
  page_number: 1,
  available: true,
});
it("orders known citations by first appearance without changing their identifiers or repeating sources", () => {
  const sources = [source("S1"), source("S2"), source("S3")];
  expect(
    orderCitations(
      "First [S3][S1], later [S2] and again [S3], unknown [S9].",
      sources,
    ).map((s) => s.label),
  ).toEqual(["S3", "S1", "S2"]);
  expect(sources.map((s) => s.label)).toEqual(["S1", "S2", "S3"]);
});
it("ignores code and links for numbering and retains metadata-only sources last", () => {
  expect(
    orderCitations(
      "`[S1]`\n\n[See [S1]](https://example.com)\n\n```text\n[S1]\n```\n\nActual prose [S2].",
      [source("S1"), source("S2")],
    ).map((s) => s.label),
  ).toEqual(["S2", "S1"]);
});
it("groups by document identity rather than filename and preserves reference order", () => {
  const first = source("S3"),
    second = source("S1", "other-document"),
    third = source("S2");
  expect(groupCitations([first, second, third])).toEqual([
    [first, third],
    [second],
  ]);
});
