import type { ConversationSummary } from "../../lib/types";

export function groupActivity(rows: ConversationSummary[], now = new Date()) {
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const yesterday = new Date(today);
  yesterday.setDate(yesterday.getDate() - 1);
  const groups = new Map<string, ConversationSummary[]>([
    ["Today", []],
    ["Yesterday", []],
    ["Earlier", []],
  ]);
  const sorted = [...rows].sort(
    (a, b) =>
      (Date.parse(b.updated_at) || 0) - (Date.parse(a.updated_at) || 0) ||
      a.id.localeCompare(b.id),
  );
  for (const row of sorted) {
    const updated = new Date(row.updated_at);
    const day = new Date(
      updated.getFullYear(),
      updated.getMonth(),
      updated.getDate(),
    ).getTime();
    const label =
      day >= today.getTime()
        ? "Today"
        : day === yesterday.getTime()
          ? "Yesterday"
          : "Earlier";
    groups.get(label)!.push(row);
  }
  return [...groups]
    .filter(([, conversations]) => conversations.length)
    .map(([label, conversations]) => ({ label, conversations }));
}
