/**
 * Search results of the palette (ADR 0021): titles found in the local tree (instant, offline)
 * merged with the full-text hits of the server, then the pages found by meaning (ADR 0033).
 */
import { collator } from "@trameo/i18n";
import type { PageRecord, TreeSnapshot } from "@trameo/workspace";
import { pageLabel } from "./labels.ts";

interface ServerHit {
  id: string;
  title: string;
  icon: string | null;
  kind: string;
  snippet: string;
}

export interface SearchResult {
  id: string;
  title: string;
  icon: string | null;
  kind: string;
  /** Parents, from the top: "Projets / 2026". */
  path: string;
  /** Text around the matched words, as plain and highlighted pieces. */
  snippet: Array<{ text: string; mark: boolean }>;
  /** Found by meaning (ADR 0033), not by its words. */
  byMeaning?: boolean;
}

export function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

function words(query: string): string[] {
  return fold(query).match(/[\p{L}\p{N}]+/gu) ?? [];
}

/** Titles of the local tree holding every word of the query; trash and templates left out. */
export function localMatches(tree: TreeSnapshot, query: string, limit = 20): PageRecord[] {
  const wanted = words(query);
  if (wanted.length === 0) return [];
  const scored: Array<[number, string, PageRecord]> = [];
  for (const record of tree.pages.values()) {
    if (record.isTemplate || tree.isInTrash(record.id)) continue;
    const title = fold(pageLabel(record.title));
    const phrase = wanted.join(" ");
    // The title, then the other names of the page (#4), ranked just after it.
    let best: number | null = null;
    for (const [i, name] of [title, ...record.aliases.map(fold)].entries()) {
      if (!wanted.every((w) => name.includes(w))) continue;
      const rank = (name === phrase ? 0 : name.startsWith(phrase) ? 2 : 4) + (i > 0 ? 1 : 0);
      if (best === null || rank < best) best = rank;
    }
    if (best !== null) scored.push([best, title, record]);
  }
  scored.sort((a, b) => a[0] - b[0] || a[1].length - b[1].length || collator().compare(a[1], b[1]));
  return scored.slice(0, limit).map(([, , record]) => record);
}

/**
 * A page or a database (#135) offered by the `[[` search: by its title, or by one of its
 * aliases (#4).
 */
interface LinkMatch {
  readonly record: PageRecord;
  readonly alias: string | null;
}

/**
 * Steps from the page `from` to each page of the tree (#180): up to the closest common
 * ancestor, then down. Children and the parent are 1 step away, siblings 2, and so on;
 * the workspace's top level counts as the common ancestor of every page.
 */
function closeness(tree: TreeSnapshot, from: string | null): (id: string) => [number, number] {
  if (!from || !tree.get(from)) return () => [0, 0];
  const up = new Map<string | null, number>();
  let node: string | null = from;
  for (let steps = 0; steps < 50; steps++) {
    up.set(node, steps);
    if (node === null) break;
    node = tree.get(node)?.parent ?? null;
  }
  return (id) => {
    // The page being edited: after the others, rarely the one looked for.
    if (id === from) return [Number.MAX_SAFE_INTEGER, 0];
    let current: string | null = id;
    for (let down = 0; down < 50; down++) {
      const steps = up.get(current);
      if (steps !== undefined) return [steps + down, steps];
      if (current === null) break;
      current = tree.get(current)?.parent ?? null;
    }
    return [Number.MAX_SAFE_INTEGER - 1, 0];
  };
}

const NONE: ReadonlySet<string> = new Set();

/**
 * Pages and databases (#135) for the `[[` search, best first. A page found by an alias comes under that alias
 * and, unless its title matches as well, again under its title right after: the link can
 * show either name. An exact name beats a name that starts with the query, which beats one
 * that holds it; among equal matches, the pages closest to `from` in the tree come first
 * (#180).
 */
export function linkMatches(
  tree: TreeSnapshot,
  query: string,
  limit = 12,
  from: string | null = null,
  /** Rows their database does not offer (#1010). */
  leftOut: ReadonlySet<string> = NONE,
): LinkMatch[] {
  const q = fold(query);
  const rankOf = (name: string) =>
    q === "" ? 1 : name === q ? 0 : name.startsWith(q) ? 1 : name.includes(q) ? 2 : -1;
  const distance = closeness(tree, from);
  const groups: Array<{
    rank: number;
    distance: [number, number];
    name: string;
    matches: LinkMatch[];
  }> = [];
  for (const record of tree.pages.values()) {
    if (
      (record.kind !== "page" && record.kind !== "database") ||
      record.isTemplate ||
      leftOut.has(record.id) ||
      tree.isInTrash(record.id)
    )
      continue;
    const title = fold(pageLabel(record.title));
    const titleRank = rankOf(title);
    const aliases =
      q === ""
        ? []
        : record.aliases
            .map((alias) => ({ alias, name: fold(alias), rank: rankOf(fold(alias)) }))
            .filter((a) => a.rank >= 0)
            .sort((a, b) => a.rank - b.rank || collator().compare(a.name, b.name));
    const titleEntry = { record, alias: null };
    const aliasEntries = aliases.map(({ alias }) => ({ record, alias }));
    const [firstAlias] = aliases;
    const away = distance(record.id);
    if (titleRank >= 0 && (!firstAlias || titleRank <= firstAlias.rank)) {
      groups.push({
        rank: titleRank,
        distance: away,
        name: title,
        matches: [titleEntry, ...aliasEntries],
      });
    } else if (firstAlias) {
      groups.push({
        rank: firstAlias.rank,
        distance: away,
        name: firstAlias.name,
        matches: [...aliasEntries, titleEntry],
      });
    }
  }
  groups.sort(
    (a, b) =>
      a.rank - b.rank ||
      a.distance[0] - b.distance[0] ||
      a.distance[1] - b.distance[1] ||
      collator().compare(a.name, b.name),
  );
  return groups.flatMap((g) => g.matches).slice(0, limit);
}

/** Parents of an item, from the top. */
export function pathOf(tree: TreeSnapshot, id: string): string {
  const names: string[] = [];
  let parent = tree.get(id)?.parent ?? null;
  for (let guard = 0; parent !== null && guard < 50; guard++) {
    const record = tree.get(parent);
    if (!record) break;
    names.unshift(pageLabel(record.title));
    parent = record.parent;
  }
  return names.join(" / ");
}

/** Pieces of a snippet whose matches are between `start` and `end`. */
export function splitMarks(
  snippet: string,
  start: string,
  end: string,
): Array<{ text: string; mark: boolean }> {
  const pieces: Array<{ text: string; mark: boolean }> = [];
  let rest = snippet.replace(/\s+/g, " ").trim();
  while (rest) {
    const open = rest.indexOf(start);
    if (open < 0) {
      pieces.push({ text: rest, mark: false });
      break;
    }
    if (open > 0) pieces.push({ text: rest.slice(0, open), mark: false });
    const close = rest.indexOf(end, open + start.length);
    const stop = close < 0 ? rest.length : close;
    pieces.push({ text: rest.slice(open + start.length, stop), mark: true });
    rest = close < 0 ? "" : rest.slice(close + end.length);
  }
  return pieces.filter((piece) => piece.text !== "");
}

/**
 * Server hits first (best first), with the local title and path when the tree knows the
 * item (fresher), then local title matches the server did not return (not indexed yet,
 * offline). Items in the local trash or templates are left out.
 */
export function mergeResults(
  tree: TreeSnapshot,
  query: string,
  server: readonly ServerHit[] | null,
  marks: { start: string; end: string },
  limit = 20,
): SearchResult[] {
  const out: SearchResult[] = [];
  const seen = new Set<string>();
  for (const hit of server ?? []) {
    const record = tree.get(hit.id);
    if (record && (record.isTemplate || tree.isInTrash(hit.id))) continue;
    seen.add(hit.id);
    out.push({
      id: hit.id,
      title: pageLabel(record?.title ?? hit.title),
      icon: record ? record.icon : hit.icon,
      kind: record?.kind ?? hit.kind,
      path: record ? pathOf(tree, hit.id) : "",
      snippet: splitMarks(hit.snippet, marks.start, marks.end),
    });
  }
  for (const record of localMatches(tree, query, limit)) {
    if (seen.has(record.id)) continue;
    out.push({
      id: record.id,
      title: pageLabel(record.title),
      icon: record.icon,
      kind: record.kind,
      path: pathOf(tree, record.id),
      snippet: [],
    });
  }
  return out.slice(0, limit);
}

/**
 * Pages found by meaning, after the results already listed: those pages are left out, and
 * so are pages in the local trash and templates.
 */
export function meaningResults(
  tree: TreeSnapshot,
  hits: readonly ServerHit[] | null,
  listed: readonly SearchResult[],
  limit = 8,
): SearchResult[] {
  const seen = new Set(listed.map((r) => r.id));
  const out: SearchResult[] = [];
  for (const hit of hits ?? []) {
    const record = tree.get(hit.id);
    if (seen.has(hit.id) || (record && (record.isTemplate || tree.isInTrash(hit.id)))) continue;
    seen.add(hit.id);
    out.push({
      id: hit.id,
      title: pageLabel(record?.title ?? hit.title),
      icon: record ? record.icon : hit.icon,
      kind: record?.kind ?? hit.kind,
      path: record ? pathOf(tree, hit.id) : "",
      snippet: hit.snippet ? [{ text: hit.snippet, mark: false }] : [],
      byMeaning: true,
    });
    if (out.length >= limit) break;
  }
  return out;
}
