/** What the knowledge graph shows (#105): pages, links and filters, without drawing. */

import type { PageRecord, TreeSnapshot } from "@trameo/workspace";

export type EdgeKind = "content" | "relation";

export interface GraphEdge {
  source: string;
  target: string;
  kind: EdgeKind;
}

/** Pages drawn: pages and databases outside the trash, templates and scratchpad. */
export function graphPages(tree: TreeSnapshot): PageRecord[] {
  const notes = new Set(tree.scratchpad.map((note) => note.id));
  return [...tree.pages.values()].filter(
    (page) =>
      (page.kind === "page" || page.kind === "database") &&
      !page.isTemplate &&
      !notes.has(page.id) &&
      !tree.isInTrash(page.id),
  );
}

/** Pages drawn at most (#459), the most linked; same bound on the server. */
export const MAX_GRAPH_NODES = 2000;

export interface GraphFilter {
  relations: boolean;
  isolated: boolean;
  folder: string | null;
  tag: string | null;
  centre: string | null;
  depth: number;
}

/** The nodes and edges shown, once the filters are applied. */
export function filterGraph(
  tree: TreeSnapshot,
  pages: readonly PageRecord[],
  edges: readonly GraphEdge[],
  filter: GraphFilter,
  tagIds: (page: PageRecord) => readonly string[] = (page) => page.tags,
  max: number = MAX_GRAPH_NODES,
): { nodes: PageRecord[]; edges: GraphEdge[]; truncated: boolean } {
  let kept = pages.filter(
    (page) =>
      (filter.folder === null || tree.isWithin(page.id, filter.folder)) &&
      (filter.tag === null || tagIds(page).includes(filter.tag)),
  );
  if (filter.centre && !kept.some((page) => page.id === filter.centre)) {
    const centre = pages.find((page) => page.id === filter.centre);
    if (centre) kept = [...kept, centre];
  }
  let ids = new Set(kept.map((page) => page.id));
  const seen = new Set<string>();
  let shown = edges.filter((edge) => {
    if (!filter.relations && edge.kind === "relation") return false;
    if (edge.source === edge.target || !ids.has(edge.source) || !ids.has(edge.target)) {
      return false;
    }
    // One line per pair of pages, whatever the direction and the kind.
    const key =
      edge.source < edge.target ? `${edge.source} ${edge.target}` : `${edge.target} ${edge.source}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  if (filter.centre && ids.has(filter.centre)) {
    const near = new Set([filter.centre]);
    let frontier = [filter.centre];
    for (let level = 0; level < filter.depth && frontier.length; level++) {
      const next: string[] = [];
      for (const edge of shown) {
        for (const [from, to] of [
          [edge.source, edge.target],
          [edge.target, edge.source],
        ] as const) {
          if (frontier.includes(from) && !near.has(to)) {
            near.add(to);
            next.push(to);
          }
        }
      }
      frontier = next;
    }
    ids = near;
    kept = kept.filter((page) => near.has(page.id));
    shown = shown.filter((edge) => near.has(edge.source) && near.has(edge.target));
  } else if (!filter.isolated) {
    const linked = new Set(shown.flatMap((edge) => [edge.source, edge.target]));
    kept = kept.filter((page) => linked.has(page.id));
  }
  if (kept.length <= max) return { nodes: kept, edges: shown, truncated: false };
  // The most linked pages (the centre first), in their order otherwise.
  const degree = new Map<string, number>();
  for (const edge of shown) {
    degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1);
    degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1);
  }
  const rank = (page: PageRecord) =>
    page.id === filter.centre ? Number.POSITIVE_INFINITY : (degree.get(page.id) ?? 0);
  const order = new Map(kept.map((page, index) => [page.id, index]));
  const top = new Set(
    [...kept]
      .sort((a, b) => rank(b) - rank(a) || (order.get(a.id) ?? 0) - (order.get(b.id) ?? 0))
      .slice(0, max)
      .map((page) => page.id),
  );
  return {
    nodes: kept.filter((page) => top.has(page.id)),
    edges: shown.filter((edge) => top.has(edge.source) && top.has(edge.target)),
    truncated: true,
  };
}
