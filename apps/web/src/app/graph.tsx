/**
 * Knowledge graph (#105, ADR 0056): the pages of the workspace and the links between
 * them, or the neighbourhood of one page to a chosen depth. Pages come from the local
 * tree; links come from the server and the last ones received are kept on the device.
 */

import { useQuery } from "@tanstack/react-query";
import type { components } from "@trameo/api-client";
import { Button } from "@trameo/ui";
import type { PageRecord } from "@trameo/workspace";
import {
  forceCenter,
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
  type Simulation,
  type SimulationLinkDatum,
  type SimulationNodeDatum,
} from "d3-force";
import { Minus, Plus, Waypoints } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api.ts";
import { useDocumentTitle } from "./document-title.ts";
import { type EdgeKind, filterGraph, type GraphEdge, graphPages } from "./graph-model.ts";
import { Header } from "./Header.tsx";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { graphPath, navigate, navigateToPage } from "./navigation.ts";
import { errorMessage } from "./session.tsx";
import { useWorkspace } from "./workspace.tsx";

type Graph = components["schemas"]["WorkspaceGraphOut"];

const CACHE_PREFIX = "trameo.graph.";
const SETTINGS_KEY = "trameo.graph.settings";
const DEPTHS = [1, 2, 3] as const;

interface Settings {
  relations: boolean;
  isolated: boolean;
  depth: number;
}

function readSettings(): Settings {
  const fallback: Settings = { relations: true, isolated: false, depth: 2 };
  try {
    const raw = JSON.parse(localStorage.getItem(SETTINGS_KEY) ?? "{}") as Partial<Settings>;
    return {
      relations: typeof raw.relations === "boolean" ? raw.relations : fallback.relations,
      isolated: typeof raw.isolated === "boolean" ? raw.isolated : fallback.isolated,
      depth: DEPTHS.includes(raw.depth as 1) ? (raw.depth as number) : fallback.depth,
    };
  } catch {
    return fallback;
  }
}

function saveSettings(settings: Settings): void {
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
  } catch {
    // Not kept: the defaults come back next time.
  }
}

function cachedEdges(workspaceId: string): GraphEdge[] | undefined {
  try {
    const raw = localStorage.getItem(CACHE_PREFIX + workspaceId);
    return raw ? (JSON.parse(raw) as GraphEdge[]) : undefined;
  } catch {
    return undefined;
  }
}

/** The links of the workspace: from the server, else the last ones kept on the device. */
function useGraphEdges(workspaceId: string | null) {
  return useQuery({
    queryKey: ["graph", workspaceId],
    enabled: workspaceId !== null,
    staleTime: 0,
    placeholderData: () => (workspaceId ? cachedEdges(workspaceId) : undefined),
    queryFn: async (): Promise<GraphEdge[]> => {
      const id = workspaceId ?? "";
      const { data, error } = await api.GET("/api/v1/workspaces/{workspace_id}/graph", {
        params: { path: { workspace_id: id } },
      });
      if (error || !data) {
        const known = cachedEdges(id);
        if (known) return known;
        throw new Error(errorMessage(error));
      }
      const edges = (data as Graph).edges.map((edge) => ({
        source: edge.source,
        target: edge.target,
        kind: edge.kind as EdgeKind,
      }));
      try {
        localStorage.setItem(CACHE_PREFIX + id, JSON.stringify(edges));
      } catch {
        // Storage full: the graph needs the network next time.
      }
      return edges;
    },
  });
}

interface Node extends SimulationNodeDatum {
  id: string;
  title: string;
  degree: number;
}

type Link = SimulationLinkDatum<Node>;

interface View {
  x: number;
  y: number;
  k: number;
}

function cssColor(name: string, fallback: string): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

function GraphCanvas({
  nodes,
  edges,
  centre,
}: {
  nodes: readonly PageRecord[];
  edges: readonly GraphEdge[];
  centre: string | null;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const view = useRef<View>({ x: 0, y: 0, k: 1 });
  const draw = useRef<() => void>(() => {});
  const zoomBy = useRef<(factor: number) => void>(() => {});

  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const context = element.getContext("2d");
    if (!context) return;
    const degree = new Map<string, number>();
    for (const edge of edges) {
      degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1);
      degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1);
    }
    const data: Node[] = nodes.map((page) => ({
      id: page.id,
      title: pageLabel(page.title),
      degree: degree.get(page.id) ?? 0,
    }));
    const byId = new Map(data.map((node) => [node.id, node]));
    const links: Link[] = edges.map((edge) => ({ source: edge.source, target: edge.target }));
    const radius = (node: Node) => 4 + Math.min(10, Math.sqrt(node.degree) * 2);
    const simulation: Simulation<Node, Link> = forceSimulation(data)
      .force(
        "link",
        forceLink<Node, Link>(links)
          .id((node) => node.id)
          .distance(60),
      )
      .force("charge", forceManyBody().strength(-160))
      .force("center", forceCenter(0, 0))
      // A slight pull to the middle keeps the groups that are not linked together close.
      .force("x", forceX<Node>(0).strength(0.08))
      .force("y", forceY<Node>(0).strength(0.08))
      .force(
        "collide",
        forceCollide<Node>().radius((node) => radius(node) + 4),
      );
    const centreNode = centre ? byId.get(centre) : undefined;
    if (centreNode) {
      centreNode.fx = 0;
      centreNode.fy = 0;
    }

    let hovered: Node | null = null;
    let width = 0;
    let height = 0;
    const colors = {
      line: cssColor("--tr-border-strong", "#bbb"),
      node: cssColor("--tr-text-muted", "#777"),
      accent: cssColor("--tr-accent", "#4f46e5"),
      text: cssColor("--tr-text", "#222"),
      background: cssColor("--tr-bg", "#fff"),
    };

    const neighbours = (node: Node) => {
      const near = new Set([node.id]);
      for (const link of links) {
        const source = (link.source as Node).id;
        const target = (link.target as Node).id;
        if (source === node.id) near.add(target);
        if (target === node.id) near.add(source);
      }
      return near;
    };

    const paint = () => {
      const { x, y, k } = view.current;
      const ratio = window.devicePixelRatio || 1;
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      context.clearRect(0, 0, width, height);
      context.translate(width / 2 + x, height / 2 + y);
      context.scale(k, k);
      const near = hovered ? neighbours(hovered) : null;
      context.lineWidth = 1 / k;
      for (const link of links) {
        const source = link.source as Node;
        const target = link.target as Node;
        const lit = near?.has(source.id) && near.has(target.id);
        context.strokeStyle = lit ? colors.accent : colors.line;
        context.globalAlpha = near && !lit ? 0.25 : 1;
        context.beginPath();
        context.moveTo(source.x ?? 0, source.y ?? 0);
        context.lineTo(target.x ?? 0, target.y ?? 0);
        context.stroke();
      }
      context.font = `${12 / k}px Inter Variable, system-ui, sans-serif`;
      context.textAlign = "center";
      context.textBaseline = "top";
      for (const node of data) {
        const dim = near !== null && !near.has(node.id);
        context.globalAlpha = dim ? 0.25 : 1;
        context.fillStyle = node.id === centre || node === hovered ? colors.accent : colors.node;
        context.beginPath();
        context.arc(node.x ?? 0, node.y ?? 0, radius(node), 0, Math.PI * 2);
        context.fill();
        if (k > 0.7 || node === hovered || node.id === centre || node.degree >= 4) {
          context.lineWidth = 3 / k;
          context.strokeStyle = colors.background;
          const ty = (node.y ?? 0) + radius(node) + 3 / k;
          context.strokeText(node.title, node.x ?? 0, ty);
          context.fillStyle = colors.text;
          context.fillText(node.title, node.x ?? 0, ty);
        }
      }
      context.globalAlpha = 1;
    };
    draw.current = paint;

    const resize = () => {
      const box = element.getBoundingClientRect();
      const ratio = window.devicePixelRatio || 1;
      width = box.width;
      height = box.height;
      element.width = Math.round(width * ratio);
      element.height = Math.round(height * ratio);
      paint();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(element);
    resize();
    simulation.on("tick", paint);

    const toWorld = (event: PointerEvent | WheelEvent) => {
      const box = element.getBoundingClientRect();
      const { x, y, k } = view.current;
      return {
        x: (event.clientX - box.left - width / 2 - x) / k,
        y: (event.clientY - box.top - height / 2 - y) / k,
      };
    };
    const nodeAt = (event: PointerEvent) => {
      const point = toWorld(event);
      let found: Node | null = null;
      for (const node of data) {
        const dx = (node.x ?? 0) - point.x;
        const dy = (node.y ?? 0) - point.y;
        if (dx * dx + dy * dy <= (radius(node) + 3) ** 2) found = node;
      }
      return found;
    };

    zoomBy.current = (factor) => {
      const v = view.current;
      const k = Math.min(4, Math.max(0.15, v.k * factor));
      view.current = { x: (v.x * k) / v.k, y: (v.y * k) / v.k, k };
      paint();
    };

    let drag: { node: Node | null; startX: number; startY: number; moved: boolean } | null = null;
    const down = (event: PointerEvent) => {
      element.setPointerCapture(event.pointerId);
      drag = { node: nodeAt(event), startX: event.clientX, startY: event.clientY, moved: false };
    };
    const move = (event: PointerEvent) => {
      if (!drag) {
        const over = nodeAt(event);
        if (over !== hovered) {
          hovered = over;
          element.style.cursor = over ? "pointer" : "grab";
          paint();
        }
        return;
      }
      const dx = event.clientX - drag.startX;
      const dy = event.clientY - drag.startY;
      if (!drag.moved && dx * dx + dy * dy < 16) return;
      drag.moved = true;
      if (drag.node) {
        const point = toWorld(event);
        drag.node.fx = point.x;
        drag.node.fy = point.y;
        simulation.alphaTarget(0.3).restart();
      } else {
        view.current = {
          ...view.current,
          x: view.current.x + event.movementX,
          y: view.current.y + event.movementY,
        };
        paint();
      }
    };
    const up = () => {
      if (drag?.node && !drag.moved) navigateToPage(drag.node.id);
      if (drag?.node && drag.moved && drag.node.id !== centre) {
        drag.node.fx = null;
        drag.node.fy = null;
      }
      simulation.alphaTarget(0);
      drag = null;
    };
    const wheel = (event: WheelEvent) => {
      event.preventDefault();
      const point = toWorld(event);
      const v = view.current;
      const k = Math.min(4, Math.max(0.15, v.k * Math.exp(-event.deltaY * 0.0015)));
      // Keep the point under the pointer in place.
      view.current = { x: v.x + point.x * (v.k - k), y: v.y + point.y * (v.k - k), k };
      paint();
    };
    element.addEventListener("pointerdown", down);
    element.addEventListener("pointermove", move);
    element.addEventListener("pointerup", up);
    element.addEventListener("pointercancel", up);
    element.addEventListener("wheel", wheel, { passive: false });
    return () => {
      simulation.stop();
      observer.disconnect();
      element.removeEventListener("pointerdown", down);
      element.removeEventListener("pointermove", move);
      element.removeEventListener("pointerup", up);
      element.removeEventListener("pointercancel", up);
      element.removeEventListener("wheel", wheel);
    };
  }, [nodes, edges, centre]);

  return (
    <div className="relative min-h-0 flex-1">
      <canvas
        ref={canvas}
        aria-hidden
        className="absolute inset-0 size-full touch-none"
        style={{ cursor: "grab" }}
      />
      <div className="absolute right-3 bottom-3 flex flex-col gap-1 rounded-md border border-border bg-bg p-0.5 shadow-sm">
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("Zoom in")}
          title={t("Zoom in")}
          onClick={() => zoomBy.current(1.25)}
        >
          <Plus className="size-4" />
        </Button>
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("Zoom out")}
          title={t("Zoom out")}
          onClick={() => zoomBy.current(0.8)}
        >
          <Minus className="size-4" />
        </Button>
      </div>
    </div>
  );
}

const selectClass =
  "h-7 max-w-48 rounded-md border border-border bg-bg px-1.5 text-[12px] text-fg focus-visible:outline-2 focus-visible:outline-[var(--tr-accent)]";

export function GraphView({
  centre,
  onExpand,
}: {
  centre: string | null;
  onExpand?: (() => void) | undefined;
}) {
  const { info, tree, tags, settled } = useWorkspace();
  const edges = useGraphEdges(info?.id ?? null);
  const [settings, setSettings] = useState(readSettings);
  const [folder, setFolder] = useState<string | null>(null);
  const [tag, setTag] = useState<string | null>(null);
  useDocumentTitle(t("Graph"));

  const change = (patch: Partial<Settings>) => {
    const next = { ...settings, ...patch };
    setSettings(next);
    saveSettings(next);
  };

  const pages = useMemo(() => graphPages(tree), [tree]);
  const folders = useMemo(
    () =>
      [...tree.pages.values()]
        .filter((page) => page.kind === "folder" && !tree.isInTrash(page.id) && !page.isTemplate)
        .map((page) => ({
          id: page.id,
          label: [...tree.ancestors(page.id).map((a) => pageLabel(a.title)), pageLabel(page.title)]
            .filter(Boolean)
            .join(" › "),
        }))
        .sort((a, b) => a.label.localeCompare(b.label)),
    [tree],
  );
  const centreRecord = centre ? tree.get(centre) : undefined;
  const shown = useMemo(
    () =>
      filterGraph(tree, pages, edges.data ?? [], { ...settings, folder, tag, centre }, (page) =>
        tags.resolve(page.tags).map((record) => record.id),
      ),
    [tree, tags, pages, edges.data, settings, folder, tag, centre],
  );

  return (
    <>
      <Header onExpand={onExpand} crumbs={[{ id: "graph", label: t("Graph") }]} synced={settled} />
      <main className="flex min-h-0 flex-1 flex-col">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border px-4 py-2 text-[12px] text-fg-muted">
          <span className="flex items-center gap-1.5 font-medium text-fg">
            <Waypoints className="size-4 text-fg-muted" aria-hidden />
            {centreRecord
              ? t("Around “{{title}}”", { title: pageLabel(centreRecord.title) })
              : t("Whole workspace")}
          </span>
          {centreRecord && (
            <>
              <label className="flex items-center gap-1.5">
                {t("Depth")}
                <select
                  className={selectClass}
                  value={settings.depth}
                  onChange={(event) => change({ depth: Number(event.target.value) })}
                >
                  {DEPTHS.map((depth) => (
                    <option key={depth} value={depth}>
                      {depth}
                    </option>
                  ))}
                </select>
              </label>
              <Button variant="ghost" size="sm" onClick={() => navigate(graphPath(null))}>
                {t("Show the whole workspace")}
              </Button>
            </>
          )}
          <label className="flex items-center gap-1.5">
            {t("Folder")}
            <select
              className={selectClass}
              value={folder ?? ""}
              onChange={(event) => setFolder(event.target.value || null)}
            >
              <option value="">{t("All folders")}</option>
              {folders.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1.5">
            {t("Tag")}
            <select
              className={selectClass}
              value={tag ?? ""}
              onChange={(event) => setTag(event.target.value || null)}
            >
              <option value="">{t("All tags")}</option>
              {tags.tags.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={settings.relations}
              onChange={(event) => change({ relations: event.target.checked })}
            />
            {t("Include relation columns")}
          </label>
          {!centreRecord && (
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={settings.isolated}
                onChange={(event) => change({ isolated: event.target.checked })}
              />
              {t("Show pages without links")}
            </label>
          )}
          <span className="ml-auto tabular-nums">
            {shown.truncated
              ? t("The {{count}} most linked pages", { count: shown.nodes.length })
              : t("{{count}} pages", { count: shown.nodes.length })}
          </span>
        </div>
        {edges.isError && !edges.data ? (
          <p role="alert" className="p-4 text-[13px] text-danger">
            {edges.error.message}
          </p>
        ) : edges.isPending && !edges.data ? (
          <p className="p-4 text-[13px] text-fg-faint">{t("Loading…")}</p>
        ) : shown.nodes.length === 0 ? (
          <p className="p-4 text-[13px] text-fg-faint">{t("No linked pages to show.")}</p>
        ) : (
          <GraphCanvas
            nodes={shown.nodes}
            edges={shown.edges}
            centre={centreRecord ? centre : null}
          />
        )}
        {/* The pages of the graph, for keyboards and screen readers. */}
        <ul className="sr-only" aria-label={t("Pages of the graph")}>
          {shown.nodes.map((page) => (
            <li key={page.id}>
              <button type="button" onClick={() => navigateToPage(page.id)}>
                {pageLabel(page.title)}
              </button>
            </li>
          ))}
        </ul>
      </main>
    </>
  );
}
