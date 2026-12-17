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
): { nodes: PageRecord[]; edges: GraphEdge[] } {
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
  return { nodes: kept, edges: shown };
}
