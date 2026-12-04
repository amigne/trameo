/**
 * Search results of the palette (ADR 0021): titles found in the local tree (instant, offline)
 * merged with the full-text hits of the server.
 */
import type { PageRecord, TreeSnapshot } from "@trameo/workspace";
import { pageLabel } from "./labels.ts";

export interface ServerHit {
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
    if (!wanted.every((w) => title.includes(w))) continue;
    const phrase = wanted.join(" ");
    const rank = title === phrase ? 0 : title.startsWith(phrase) ? 1 : 2;
    scored.push([rank, title, record]);
  }
  scored.sort((a, b) => a[0] - b[0] || a[1].length - b[1].length || a[1].localeCompare(b[1], "fr"));
  return scored.slice(0, limit).map(([, , record]) => record);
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
