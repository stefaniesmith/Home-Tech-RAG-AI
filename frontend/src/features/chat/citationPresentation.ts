import { unified } from "unified";
import remarkParse from "remark-parse";
import remarkGfm from "remark-gfm";
import type { Citation } from "../../lib/types";
import { citationLabels } from "./remarkCitations";

const parser = unified().use(remarkParse).use(remarkGfm);
export function orderCitations(
  content: string,
  citations: Citation[],
): Citation[] {
  if (!citations.length) return [];
  const labels = citationLabels(
    parser.parse(content),
    citations.map((source) => source.label),
  );
  const byLabel = new Map(citations.map((source) => [source.label, source]));
  // Retain metadata-only references after those actually encountered in prose.
  return [...new Set([...labels, ...byLabel.keys()])].map((label) =>
    byLabel.get(label)!,
  );
}
export function groupCitations(citations: Citation[]) {
  const groups = new Map<string, Citation[]>();
  for (const citation of citations) {
    const group = groups.get(citation.document_id) || [];
    group.push(citation);
    groups.set(citation.document_id, group);
  }
  return [...groups.values()];
}
