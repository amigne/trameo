/**
 * Mermaid diagrams (#502): a code block whose language is `mermaid` shows its diagram, its
 * source, or both. The diagram is drawn on the device, offline included.
 *
 * - The library is loaded the first time a page shows a diagram.
 * - Mermaid runs at its `strict` security level, and the drawing is shown as an image
 *   (`<img>` of an SVG): no script, HTML or link of the source can run.
 * - A source that cannot be drawn shows Mermaid's message, with its line; the last diagram
 *   drawn stays shown.
 */
import { useEffect, useId, useRef, useState, useSyncExternalStore } from "react";
import { t } from "./i18n.ts";

export const MERMAID = "mermaid";

/** What a Mermaid block shows. */
export type DiagramView = "code" | "diagram" | "both";

export const DIAGRAM_VIEWS: readonly DiagramView[] = ["code", "diagram", "both"];

/** The view of a block: its own, or both for a Mermaid block without one. */
export function viewOf(language: unknown, view: unknown): DiagramView | null {
  if (language !== MERMAID) return null;
  return DIAGRAM_VIEWS.includes(view as DiagramView) ? (view as DiagramView) : "both";
}

/** Source of a new Mermaid block, inserted from the slash menu. */
export const SAMPLE_DIAGRAM = "flowchart LR\n  A[Idea] --> B[Draft]\n  B --> C[Page]";

export type Drawing =
  | {
      readonly kind: "diagram";
      readonly svg: string;
      readonly width: number;
      readonly height: number;
    }
  | { readonly kind: "error"; readonly message: string; readonly line: number | null };

type Mermaid = typeof import("mermaid").default;

let loading: Promise<Mermaid> | null = null;

function library(): Promise<Mermaid> {
  loading ??= import("mermaid").then(({ default: mermaid }) => {
    mermaid.initialize({
      securityLevel: "strict",
      // A diagram directive (`%%{init}%%`) cannot override these, so a source cannot set
      // its own styles — in particular `themeCSS`, raw CSS applied to the page while the
      // diagram is measured (#684). The first five are Mermaid's own defaults.
      secure: [
        "secure",
        "securityLevel",
        "startOnLoad",
        "maxTextSize",
        "maxEdges",
        "themeCSS",
        "themeVariables",
        "fontFamily",
        "altFontFamily",
        "htmlLabels",
      ],
    });
    return mermaid;
  });
  return loading;
}

let count = 0;

/** Draws a source in the light or dark theme. */
export async function drawDiagram(source: string, dark: boolean): Promise<Drawing> {
  if (source.trim() === "")
    return { kind: "error", message: t("The diagram is empty."), line: null };
  const mermaid = await library();
  count += 1;
  try {
    const result = await mermaid.render(`trameo-mermaid-${count}`, source, {
      config: { theme: dark ? "dark" : "default", securityLevel: "strict" },
    });
    return { kind: "diagram", svg: result.svg, width: result.width, height: result.height };
  } catch (error) {
    const typed = error as { shortMessage?: unknown; message?: unknown; line?: unknown };
    const message =
      typeof typed.shortMessage === "string"
        ? typed.shortMessage
        : typeof typed.message === "string"
          ? typed.message
          : String(error);
    const line = typeof typed.line === "number" && typed.line > 0 ? typed.line : null;
    return { kind: "error", message, line };
  }
}

/** The image of a drawing: an SVG in an `<img>` runs nothing. */
export function imageOf(svg: string): string {
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

// --- Theme --------------------------------------------------------------------

function isDark(): boolean {
  const forced = document.documentElement.dataset.theme;
  if (forced === "dark") return true;
  if (forced === "light") return false;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
}

function subscribeTheme(listener: () => void): () => void {
  const observer = new MutationObserver(listener);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  const media = window.matchMedia?.("(prefers-color-scheme: dark)");
  media?.addEventListener("change", listener);
  return () => {
    observer.disconnect();
    media?.removeEventListener("change", listener);
  };
}

/** Whether Trameo is shown dark: its own theme, or the system's. */
export function useDarkTheme(): boolean {
  return useSyncExternalStore(subscribeTheme, isDark, () => false);
}

// --- Preview ------------------------------------------------------------------

/** How long the source must stay still before it is drawn again. */
const SETTLE = 250;

export function MermaidPreview({ source }: { source: string }) {
  const dark = useDarkTheme();
  const [diagram, setDiagram] = useState<Extract<Drawing, { kind: "diagram" }> | null>(null);
  const [error, setError] = useState<Extract<Drawing, { kind: "error" }> | null>(null);
  const [loaded, setLoaded] = useState(false);
  const errorId = useId();
  const latest = useRef(0);

  useEffect(() => {
    const run = ++latest.current;
    const timer = window.setTimeout(() => {
      void drawDiagram(source, dark).then((drawing) => {
        if (run !== latest.current) return;
        setLoaded(true);
        if (drawing.kind === "diagram") {
          setDiagram(drawing);
          setError(null);
        } else {
          setError(drawing);
        }
      });
    }, SETTLE);
    return () => window.clearTimeout(timer);
  }, [source, dark]);

  return (
    <div className="trameo-mermaid" contentEditable={false} aria-busy={!loaded || undefined}>
      {diagram ? (
        <img
          className="trameo-mermaid-image"
          src={imageOf(diagram.svg)}
          width={diagram.width}
          height={diagram.height}
          alt={t("Mermaid diagram")}
          aria-describedby={error ? errorId : undefined}
          draggable={false}
        />
      ) : (
        !error && <span className="trameo-mermaid-wait">{t("Drawing the diagram…")}</span>
      )}
      {error && (
        <p id={errorId} className="trameo-mermaid-error" role="status">
          {error.line !== null
            ? t("Line {{line}}: {{message}}", { line: error.line, message: error.message })
            : error.message}
        </p>
      )}
    </div>
  );
}
