// Work on Markdown text nodes so code and links keep their literal contents.
interface MarkdownNode {
  type: string;
  value?: string;
  url?: string;
  children?: MarkdownNode[];
}
function proseChildren(node: MarkdownNode) {
  return node.children &&
    !["link", "linkReference", "code", "inlineCode", "html"].includes(node.type)
    ? node.children
    : undefined;
}
export function citationLabels(tree: MarkdownNode, labels: string[]) {
  const known = new Set(labels);
  const ordered = new Set<string>();
  function walk(node: MarkdownNode) {
    for (const child of proseChildren(node) || []) {
      if (child.type === "text") {
        for (const match of (child.value || "").matchAll(/\[(S[1-9]\d*)\]/g)) {
          if (known.has(match[1])) ordered.add(match[1]);
        }
      } else walk(child);
    }
  }
  walk(tree);
  return [...ordered];
}
export function remarkCitations({ labels }: { labels: string[] }) {
  const safeLabels = labels.filter((label) => /^S[1-9]\d*$/.test(label));
  if (!safeLabels.length) return;
  const marker = `\\[(?:${safeLabels.join("|")})\\]`;
  const groups = new RegExp(`${marker}(?:[ \\t]*${marker})*`, "g");
  return (tree: MarkdownNode) => {
    function walk(node: MarkdownNode) {
      const children = proseChildren(node);
      if (!children) return;
      node.children = children.flatMap((child): MarkdownNode[] => {
        if (child.type !== "text" || !child.value) {
          walk(child);
          return [child];
        }
        const parts: MarkdownNode[] = [];
        let offset = 0;
        for (const match of child.value.matchAll(groups)) {
          const labels = [...match[0].matchAll(/\[(S[1-9]\d*)\]/g)].map(
            (item) => item[1],
          );
          if (match.index > offset)
            parts.push({
              type: "text",
              value: child.value.slice(offset, match.index),
            });
          parts.push({
            type: "link",
            url: `#citations-${labels.join("-")}`,
            children: [{ type: "text", value: labels.join(", ") }],
          });
          offset = match.index + match[0].length;
        }
        if (!offset) return [child];
        if (offset < child.value.length)
          parts.push({ type: "text", value: child.value.slice(offset) });
        return parts;
      });
    }
    walk(tree);
  };
}
