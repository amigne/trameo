/**
 * Width of the sidebar (#325): dragged from its edge, or with the arrow keys on the edge;
 * a double click goes back to the default. The width is kept in the account, so it follows
 * the person on all their devices.
 */
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { type User, useUser } from "./session.tsx";
import { clampWidth, DEFAULT_WIDTH, MAX_WIDTH, MIN_WIDTH } from "./sidebar-size.ts";

const STEP = 16;
const SAVE_DELAY = 400;
let pending: number | undefined;

/** The width shown (live while dragging) and what to call to change and keep it. */
export function useSidebarWidth(): [
  number,
  (width: number) => void,
  (width: number) => void,
  (delta: number) => void,
] {
  const user = useUser();
  const queryClient = useQueryClient();
  const stored = user.preferences?.sidebar_width ?? DEFAULT_WIDTH;
  // The width shown until the account has it: the session's observers are told late, and
  // a second arrow press must start from the first one's width.
  const [live, setLive] = useState<number | null>(null);
  const latest = useRef(stored);
  latest.current = live ?? stored;
  useEffect(() => {
    setLive((current) => (current === stored ? null : current));
  }, [stored]);
  const save = (width: number) => {
    const next = clampWidth(width);
    latest.current = next;
    setLive(next);
    type SessionData = { user: User | null; setup_required: boolean };
    const previous = queryClient.getQueryData<SessionData>(["session"]);
    if (previous?.user) {
      queryClient.setQueryData<SessionData>(["session"], {
        ...previous,
        user: {
          ...previous.user,
          preferences: { ...previous.user.preferences, sidebar_width: next },
        },
      });
    }
    // Kept once the keys or the mouse are left alone: one request, not one per step.
    window.clearTimeout(pending);
    pending = window.setTimeout(() => {
      void api
        .PATCH("/api/v1/me", { body: { preferences: { sidebar_width: next } } })
        .then(({ error }) => {
          if (error) void queryClient.invalidateQueries({ queryKey: ["session"] });
        });
    }, SAVE_DELAY);
  };
  const step = (delta: number) => save(latest.current + delta);
  return [live ?? stored, (width) => setLive(clampWidth(width)), save, step];
}

/** The draggable edge of the sidebar. */
export function SidebarResizer({
  width,
  onResize,
  onCommit,
  onStep,
}: {
  width: number;
  onResize: (width: number) => void;
  onCommit: (width: number) => void;
  onStep: (delta: number) => void;
}) {
  const start = useRef<{ x: number; width: number } | null>(null);
  const latest = useRef(width);
  latest.current = width;
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    if (!dragging) return;
    const move = (event: PointerEvent) => {
      if (start.current) onResize(start.current.width + event.clientX - start.current.x);
    };
    const end = () => {
      start.current = null;
      setDragging(false);
      onCommit(latest.current);
    };
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    return () => {
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
    };
  }, [dragging, onResize, onCommit]);

  return (
    // biome-ignore lint/a11y/useSemanticElements: a vertical splitter is a focusable separator.
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={t("Width of the sidebar")}
      aria-valuemin={MIN_WIDTH}
      aria-valuemax={MAX_WIDTH}
      aria-valuenow={width}
      tabIndex={0}
      title={t("Drag to resize; double-click for the default width")}
      data-sidebar-resizer=""
      className="absolute inset-y-0 -right-1 z-10 w-2 cursor-col-resize outline-none hover:bg-accent/30 focus-visible:bg-accent/50"
      onPointerDown={(event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        start.current = { x: event.clientX, width };
        setDragging(true);
      }}
      onDoubleClick={() => onCommit(DEFAULT_WIDTH)}
      onKeyDown={(event) => {
        const delta = event.key === "ArrowLeft" ? -STEP : event.key === "ArrowRight" ? STEP : null;
        if (event.key === "Home") onCommit(MIN_WIDTH);
        else if (event.key === "End") onCommit(MAX_WIDTH);
        else if (delta !== null) onStep(delta);
        else return;
        event.preventDefault();
      }}
    />
  );
}
